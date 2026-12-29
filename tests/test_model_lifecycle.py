import hashlib
import importlib
from datetime import datetime, timezone
from pathlib import Path
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

import app.api.models as models_api
from app.providers.provider_manager import ProviderExecutionNotAuthorized, ProviderManager
from app.providers.base import BaseProvider
from app.schemas.model import ModelCapabilities, ModelMetadata, ModelRecord, ModelStatus
from app.schemas.content import IOFormatContract

provider_manager_module = importlib.import_module("app.providers.provider_manager")


class RevocableLifecycleAdapter(BaseProvider):
    provider_name = "private-lifecycle-protocol-r44"
    provider_protocol = "lifecycle-extension-v2"
    execution_scope = "local"

    def __init__(self):
        self.availability_calls = 0

    async def is_available(self):
        self.availability_calls += 1
        return True

    async def discover_models(self):
        return []

    async def generate(self, model, prompt, **kwargs):
        return {"response": prompt}


def test_lifecycle_snapshot_separates_cached_provider_state_without_probing(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "lifecycle-test-key")
    model = ModelRecord(
        model_id="private-runtime:unknown-foundation-r17",
        name="Unknown Foundation R17",
        provider="private-runtime",
        provider_type="private-inference-network",
        status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(terrain_forecasting=True),
        capability_evidence={"terrain_forecasting": "verified"},
    )

    class FakeRepository:
        def get(self, model_id):
            return model.model_dump(mode="json") if model_id == model.model_id else None

    class FakeLifecycleRepository:
        def record_observation(self, model_id, snapshot, principal_id=None):
            return {"event_id": 1, "changed": True}

    class FakeProvider:
        provider_name = "private-runtime"

        def authentication_status(self):
            return "configured"

        def availability_scope(self):
            return "provider_endpoint_probe"

        def adapter_contract(self):
            return {"contract_version": "1", "protocol": "private-inference", "operations": [
                "generation", "image_input", "trajectory_forecast_v2",
            ], "operation_capability_requirements": {
                "generation": None, "image_input": "vision",
                "trajectory_forecast_v2": "terrain_forecasting",
            }}

        async def is_available(self):
            raise AssertionError("Lifecycle reads must not trigger network probes.")

    manager = ProviderManager()
    manager.register(FakeProvider())
    manager._availability["private-runtime"] = (time.monotonic(), True)
    manager._availability_observed_at["private-runtime"] = "2026-12-24T12:00:00+00:00"
    monkeypatch.setattr(models_api, "model_repository", FakeRepository())
    monkeypatch.setattr(models_api, "model_lifecycle_repository", FakeLifecycleRepository())
    monkeypatch.setattr(models_api, "provider_manager", manager)

    app = FastAPI()
    app.include_router(models_api.router)
    response = TestClient(app).get(
        f"/api/v1/models/{model.model_id}/lifecycle",
        headers={"Authorization": "Bearer lifecycle-test-key"},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["discovery"]["state"] == "registered"
    assert result["authentication"]["state"] == "configured"
    assert result["connectivity"]["state"] == "available"
    assert result["capability_evaluation"]["terrain_forecasting"]["status"] == "verified"
    assert result["execution_readiness"]["state"] == "ready_to_attempt"
    assert result["execution_readiness"]["inference_tested"] is False
    assert result["execution_readiness"]["operations"]["image_input"]["state"] == "model_capability_unavailable"
    assert result["execution_readiness"]["operations"]["trajectory_forecast_v2"]["state"] == "model_capability_confirmed"
    supported = TestClient(app).get(
        f"/api/v1/models/{model.model_id}/lifecycle",
        params={"operation": "trajectory_forecast_v2"},
        headers={"Authorization": "Bearer lifecycle-test-key"},
    ).json()["execution_readiness"]
    assert supported["state"] == "ready_to_attempt"
    assert supported["requested_operation"]["required_capability"] == "terrain_forecasting"
    unsupported_capability = TestClient(app).get(
        f"/api/v1/models/{model.model_id}/lifecycle",
        params={"operation": "image_input"},
        headers={"Authorization": "Bearer lifecycle-test-key"},
    ).json()["execution_readiness"]
    assert unsupported_capability["state"] == "model_capability_unavailable"
    missing_operation = TestClient(app).get(
        f"/api/v1/models/{model.model_id}/lifecycle",
        params={"operation": "video_reconstruction_v9"},
        headers={"Authorization": "Bearer lifecycle-test-key"},
    ).json()["execution_readiness"]
    assert missing_operation["state"] == "provider_operation_unsupported"
    assert result["execution_readiness"]["last_recorded_execution"]["state"] in {
        "no_recorded_execution", "unknown",
    }
    assert result["history"] == {"event_id": 1, "changed": True}


def test_explicit_model_health_check_probes_and_records_owner_scoped_snapshot(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "lifecycle-health-admin")
    monkeypatch.setenv("NADS_OPERATOR_API_KEY", "lifecycle-health-operator")
    model = ModelRecord(
        model_id="private-runtime:health-target-v9", name="Health Target",
        provider="private-runtime", provider_type="private-protocol", status=ModelStatus.AVAILABLE,
    )
    owner = "credential_" + hashlib.sha256(b"lifecycle-health-operator").hexdigest()
    observations = []

    class FakeRepository:
        def get(self, model_id):
            return model.model_dump(mode="json") if model_id == model.model_id else None

    class FakeLifecycleRepository:
        def record_observation(self, model_id, snapshot, principal_id=None):
            observations.append((model_id, principal_id, snapshot["connectivity"]))
            return {"event_id": len(observations), "changed": True}

    class HealthAdapter(RevocableLifecycleAdapter):
        provider_name = "private-runtime"
        provider_protocol = "private-protocol"
        execution_scope = "external"

        def authentication_status(self):
            return "configured"

        def availability_scope(self):
            return "provider_endpoint_probe"

        def adapter_contract(self):
            return {"contract_version": "1", "protocol": self.provider_protocol, "operations": ["generation"]}

    manager = ProviderManager()
    adapter = HealthAdapter()
    manager.register(adapter)
    monkeypatch.setattr(models_api, "model_repository", FakeRepository())
    monkeypatch.setattr(models_api, "model_lifecycle_repository", FakeLifecycleRepository())
    monkeypatch.setattr(models_api, "provider_manager", manager)
    app = FastAPI()
    app.include_router(models_api.router)

    with TestClient(app) as client:
        passive = client.get(
            f"/api/v1/models/{model.model_id}/lifecycle",
            headers={"Authorization": "Bearer lifecycle-health-operator"},
        )
        assert passive.status_code == 200
        assert passive.json()["connectivity"]["state"] == "unknown"
        assert adapter.availability_calls == 0

        checked = client.post(
            f"/api/v1/models/{model.model_id}/lifecycle/health-check",
            headers={"Authorization": "Bearer lifecycle-health-operator"},
        )
    assert checked.status_code == 200
    payload = checked.json()
    assert payload["health_check"]["available"] is True
    assert payload["health_check"]["connectivity"]["observed_at"]
    assert payload["lifecycle"]["connectivity"]["state"] == "available"
    assert adapter.availability_calls == 1
    assert observations[-1][0] == model.model_id
    assert observations[-1][1] == owner


def test_lifecycle_reports_missing_adapter_as_not_execution_ready(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "lifecycle-test-key")
    model = ModelRecord(
        model_id="unknown-provider:future-model",
        name="Future Model",
        provider="unknown-provider",
        provider_type="future-runtime",
        status=ModelStatus.AVAILABLE,
    )

    class FakeRepository:
        def get(self, _model_id):
            return model.model_dump(mode="json")

    class FakeLifecycleRepository:
        def record_observation(self, model_id, snapshot, principal_id=None):
            return {"event_id": 1, "changed": True}

    manager = ProviderManager()
    monkeypatch.setattr(models_api, "model_repository", FakeRepository())
    monkeypatch.setattr(models_api, "model_lifecycle_repository", FakeLifecycleRepository())
    monkeypatch.setattr(models_api, "provider_manager", manager)

    app = FastAPI()
    app.include_router(models_api.router)
    response = TestClient(app).get(
        f"/api/v1/models/{model.model_id}/lifecycle",
        headers={"Authorization": "Bearer lifecycle-test-key"},
    )

    assert response.status_code == 200
    assert response.json()["execution_readiness"]["state"] == "adapter_missing"
    assert response.json()["authentication"]["state"] == "adapter_missing"


@pytest.mark.parametrize(
    "adapter_present,authentication,scope,connectivity,operation,expected",
    [
        (False, "unknown", "unknown", None, None, "adapter_missing"),
        (True, "required", "provider_endpoint_probe", True, None, "authentication_required"),
        (True, "configured", "provider_endpoint_probe", None, None, "connectivity_unknown"),
        (True, "configured", "provider_endpoint_probe", False, None, "provider_unavailable"),
        (True, "unknown", "provider_endpoint_probe", True, None, "authentication_unknown"),
        (True, "configured", "configuration_only", True, None, "connectivity_unverified"),
        (True, "configured", "provider_endpoint_probe", True, None, "ready_to_attempt"),
        (True, "configured", "provider_endpoint_probe", True, "not_registered_v23", "provider_operation_unsupported"),
    ],
)
def test_lifecycle_readiness_matrix_is_independent_and_non_invasive(
    monkeypatch, adapter_present, authentication, scope, connectivity, operation, expected,
):
    monkeypatch.setenv("NADS_API_KEY", "lifecycle-matrix-key")
    model = ModelRecord(
        model_id="unseen-runtime:private-model-v23", name="Private Model",
        provider="unseen-runtime", provider_type="wire-v23", status=ModelStatus.AVAILABLE,
    )

    class FakeRepository:
        def get(self, _model_id):
            return model.model_dump(mode="json")

    class FakeLifecycleRepository:
        def record_observation(self, model_id, snapshot, principal_id=None):
            return {"event_id": 9, "changed": True}

    probes = []

    class FakeProvider:
        provider_name = "unseen-runtime"
        execution_scope = "local"

        def authentication_status(self):
            return authentication

        def availability_scope(self):
            return scope

        def adapter_contract(self):
            return {
                "contract_version": "1", "protocol": "private-wire-v23",
                "operations": ["generation"],
                "operation_capability_requirements": {"generation": None},
            }

        async def is_available(self):
            probes.append(True)
            return True

    manager = ProviderManager()
    if adapter_present:
        manager.register(FakeProvider())
    if connectivity is not None:
        manager._availability["unseen-runtime"] = (time.monotonic(), connectivity)
    monkeypatch.setattr(models_api, "model_repository", FakeRepository())
    monkeypatch.setattr(models_api, "model_lifecycle_repository", FakeLifecycleRepository())
    monkeypatch.setattr(models_api, "provider_manager", manager)
    app = FastAPI()
    app.include_router(models_api.router)
    params = {"operation": operation} if operation else None
    response = TestClient(app).get(
        f"/api/v1/models/{model.model_id}/lifecycle", params=params,
        headers={"Authorization": "Bearer lifecycle-matrix-key"},
    )
    assert response.status_code == 200
    assert response.json()["execution_readiness"]["state"] == expected
    assert probes == []


def test_model_io_compatibility_route_reports_unknown_and_incompatible(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "lifecycle-test-key")
    model = ModelRecord(
        model_id="private:model-r17",
        name="Private Model R17",
        provider="private-runtime",
        provider_type="future-runtime",
        metadata=ModelMetadata(
            input_contracts=[IOFormatContract(format="spatial_tensor/v2")],
        ),
    )

    class FakeRepository:
        def get(self, _model_id):
            return model.model_dump(mode="json")

    monkeypatch.setattr(models_api, "model_repository", FakeRepository())
    app = FastAPI()
    app.include_router(models_api.router)
    client = TestClient(app)
    headers = {"Authorization": "Bearer lifecycle-test-key"}
    compatible = client.get(
        f"/api/v1/models/{model.model_id}/io-compatibility",
        params={"input_format": "spatial_tensor/v2"},
        headers=headers,
    )
    incompatible = client.get(
        f"/api/v1/models/{model.model_id}/io-compatibility",
        params={"input_format": "application/pdf"},
        headers=headers,
    )

    assert compatible.status_code == 200
    assert compatible.json()["state"] == "compatible"
    assert incompatible.status_code == 200
    assert incompatible.json()["state"] == "incompatible"


def test_lifecycle_reports_only_the_callers_recorded_model_execution(tmp_path, monkeypatch):
    import time
    import hashlib
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database import connection
    from app.database.connection import Base
    from app.database.execution_history_repository import ExecutionHistoryRepository

    monkeypatch.setenv("NADS_API_KEY", "lifecycle-history-admin")
    monkeypatch.setenv("NADS_OPERATOR_API_KEY", "lifecycle-history-operator")
    engine = create_engine(f"sqlite:///{tmp_path / 'lifecycle.sqlite'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(connection, "SessionLocal", sessions)
    model = ModelRecord(
        model_id="private-runtime:vision-model", name="Vision Model", provider="private-runtime",
        provider_type="private-runtime", status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(vision=False),
    )

    class FakeRepository:
        def get(self, model_id):
            return model.model_dump(mode="json") if model_id == model.model_id else None

    class FakeLifecycleRepository:
        def record_observation(self, model_id, snapshot, principal_id=None):
            return {"event_id": 1, "changed": True}

    class Provider:
        provider_name = "private-runtime"
        execution_scope = "local"

        def authentication_status(self): return "not_required"
        def availability_scope(self): return "provider_endpoint_probe"
        def adapter_contract(self):
                return {"contract_version": "1", "protocol": "local-test",
                        "operations": ["generation", "image_input"],
                        "operation_capability_requirements": {
                            "generation": None, "image_input": "vision",
                        }}

    with sessions() as db:
        ExecutionHistoryRepository(db).create(
            provider="private-runtime", model_id=model.model_id, success=True,
            prompt="private request that must not appear in the lifecycle response", response="private result",
            prompt_tokens=18, completion_tokens=4, execution_time_ms=90,
            principal_id="credential_" + hashlib.sha256(b"lifecycle-history-operator").hexdigest(),
        )
    manager = ProviderManager()
    manager.register(Provider())
    manager._availability["private-runtime"] = (time.monotonic(), True)
    manager._availability_observed_at["private-runtime"] = "2026-12-25T12:00:00+00:00"
    monkeypatch.setattr(models_api, "model_repository", FakeRepository())
    monkeypatch.setattr(models_api, "model_lifecycle_repository", FakeLifecycleRepository())
    monkeypatch.setattr(models_api, "provider_manager", manager)
    app = FastAPI()
    app.include_router(models_api.router)
    with TestClient(app) as client:
        admin = client.get(f"/api/v1/models/{model.model_id}/lifecycle", headers={
            "Authorization": "Bearer lifecycle-history-admin",
        }).json()
        operator = client.get(f"/api/v1/models/{model.model_id}/lifecycle", headers={
            "Authorization": "Bearer lifecycle-history-operator",
        }).json()
        def deny_project(provider, model_id, project_id):
            raise ProviderExecutionNotAuthorized("Project policy is paused.")
        manager.authorize_scope = deny_project
        blocked = client.get(
            f"/api/v1/models/{model.model_id}/lifecycle?project_id=project_private",
            headers={"Authorization": "Bearer lifecycle-history-operator"},
        ).json()
    engine.dispose()

    assert admin["execution_readiness"]["inference_tested"] is True
    assert admin["execution_readiness"]["last_recorded_execution"]["prompt_tokens"] == 18
    assert operator["execution_readiness"]["inference_tested"] is True
    assert operator["execution_readiness"]["last_recorded_execution"]["state"] == "recorded"
    assert blocked["execution_readiness"]["state"] == "project_policy_blocked"
    assert blocked["execution_readiness"]["project_policy"]["allowed"] is False
    assert "private request" not in str(admin) and "private result" not in str(admin)
    assert admin["execution_readiness"]["operations"]["image_input"]["state"] == "model_capability_unavailable"


def test_lifecycle_history_is_credential_scoped_and_deduplicated(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.connection import Base
    from app.database.model_lifecycle_repository import ModelLifecycleRepository

    monkeypatch.setenv("NADS_API_KEY", "lifecycle-owner-admin")
    monkeypatch.setenv("NADS_OPERATOR_API_KEY", "lifecycle-owner-operator")
    engine = create_engine(f"sqlite:///{(tmp_path / 'lifecycle-owner.db').as_posix()}")
    Base.metadata.create_all(engine)
    repository = ModelLifecycleRepository(sessionmaker(bind=engine, autoflush=False, autocommit=False))
    repository._initialized = True
    model = ModelRecord(
        model_id="private-runtime:owner-scoped-model-r93", name="Owner Scoped Model",
        provider="missing-owner-runtime", provider_type="unknown-runtime", status=ModelStatus.AVAILABLE,
    )

    class ModelRepository:
        def get(self, model_id):
            return model.model_dump(mode="json") if model_id == model.model_id else None

    monkeypatch.setattr(models_api, "model_repository", ModelRepository())
    monkeypatch.setattr(models_api, "model_lifecycle_repository", repository)
    monkeypatch.setattr(models_api, "provider_manager", ProviderManager())
    app = FastAPI()
    app.include_router(models_api.router)
    try:
        with TestClient(app) as client:
            admin_headers = {"Authorization": "Bearer lifecycle-owner-admin"}
            operator_headers = {"Authorization": "Bearer lifecycle-owner-operator"}
            first = client.get(f"/api/v1/models/{model.model_id}/lifecycle", headers=admin_headers).json()
            repeated = client.get(f"/api/v1/models/{model.model_id}/lifecycle", headers=admin_headers).json()
            other_owner = client.get(f"/api/v1/models/{model.model_id}/lifecycle", headers=operator_headers).json()
            admin_history = client.get(
                f"/api/v1/models/{model.model_id}/lifecycle/history", headers=admin_headers,
            ).json()
            operator_history = client.get(
                f"/api/v1/models/{model.model_id}/lifecycle/history", headers=operator_headers,
            ).json()
        assert first["history"]["changed"] is True
        assert repeated["history"]["changed"] is False
        assert other_owner["history"]["changed"] is True
        assert admin_history["count"] == 2
        assert operator_history["count"] == 1
        with engine.connect() as db:
            owners = db.exec_driver_sql(
                "SELECT DISTINCT principal_id FROM model_lifecycle_events WHERE model_id = ?",
                (model.model_id,),
            ).scalars().all()
        assert len(owners) == 2
    finally:
        engine.dispose()


def test_lifecycle_marks_revoked_extension_blocked_without_probing(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "lifecycle-trust-admin")
    source_path = Path(__file__).resolve()
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    manifest = {"state": "trusted", "kind": "provider", "package_sha256": digest,
                "provider_name": RevocableLifecycleAdapter.provider_name,
                "protocol": RevocableLifecycleAdapter.provider_protocol,
                "operations": ["generation"],
                "metadata": {"entrypoint": "RevocableLifecycleAdapter", "execution_scope": "local"}}

    class ExtensionRepository:
        def get(self, extension_id):
            return dict(manifest)

        def for_provider(self, provider_name):
            return [dict(manifest)] if provider_name == manifest["provider_name"] else []

    monkeypatch.setattr(provider_manager_module, "trusted_extension_repository", ExtensionRepository())
    sandbox_module = importlib.import_module("app.providers.extension_sandbox")

    class CountingSandbox:
        calls = 0

        async def invoke(self, **kwargs):
            self.calls += 1
            return True

    sandbox = CountingSandbox()
    monkeypatch.setattr(sandbox_module, "TrustedExtensionSandbox", lambda: sandbox)
    manager = ProviderManager()
    active = manager.register_trusted_extension("lifecycle-private-extension", str(source_path))
    provider = manager.get_provider(active["provider"])
    assert provider is not None and provider._nads_isolated_extension is True
    manager._availability[provider.provider_name] = (time.monotonic(), True)
    manifest["state"] = "revoked"
    model = ModelRecord(
        model_id="private-lifecycle-protocol-r44:unknown-model",
        name="Unknown Model", provider=provider.provider_name,
        provider_type="private-runtime", status=ModelStatus.AVAILABLE,
    )

    class ModelRepository:
        def get(self, model_id):
            return model.model_dump(mode="json") if model_id == model.model_id else None

    class LifecycleRepository:
        def record_observation(self, model_id, snapshot, principal_id=None):
            return {"event_id": 1, "changed": True}

    monkeypatch.setattr(models_api, "model_repository", ModelRepository())
    monkeypatch.setattr(models_api, "model_lifecycle_repository", LifecycleRepository())
    monkeypatch.setattr(models_api, "provider_manager", manager)
    app = FastAPI()
    app.include_router(models_api.router)
    response = TestClient(app).get(
        f"/api/v1/models/{model.model_id}/lifecycle",
        headers={"Authorization": "Bearer lifecycle-trust-admin"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["provider_trust"]["state"] == "blocked"
    assert payload["execution_readiness"]["state"] == "trusted_extension_blocked"
    assert payload["connectivity"]["state"] == "available"  # stale health remains a separate dimension
    assert sandbox.calls == 0


def test_lifecycle_reports_current_local_resource_block_without_provider_probe(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "lifecycle-resource-admin")
    model = ModelRecord(
        model_id="private-runtime:resource-model-r17", name="Resource Model",
        provider="private-runtime", provider_type="local-runtime", status=ModelStatus.AVAILABLE,
    )

    class ModelRepository:
        def get(self, model_id):
            return model.model_dump(mode="json") if model_id == model.model_id else None

    class LifecycleRepository:
        def record_observation(self, model_id, snapshot, principal_id=None):
            return {"event_id": 1, "changed": True}

    class Provider:
        provider_name = "private-runtime"
        execution_scope = "local"
        availability_calls = 0

        def authentication_status(self): return "not_required"
        def availability_scope(self): return "provider_endpoint_probe"
        def adapter_contract(self):
            return {"contract_version": "1", "protocol": "private-local", "operations": ["generation"],
                    "operation_capability_requirements": {"generation": None}}
        async def is_available(self):
            self.availability_calls += 1
            raise AssertionError("Lifecycle must use cached connectivity only.")

    cached_assessment = {
        "model_id": model.model_id, "eligible": False,
        "reasons": ["insufficient VRAM"], "observed_at": datetime.now(timezone.utc).isoformat(),
    }

    class RuntimeControl:
        def status(self):
            return {"assessments": {"private-runtime": dict(cached_assessment)}}

        async def assess(self, provider, model_id, policy, context):
            raise AssertionError("Passive lifecycle reads must use cached resource evidence.")

    manager = ProviderManager()
    provider = Provider()
    manager.register(provider)
    manager._availability[provider.provider_name] = (time.monotonic(), True)
    manager.runtime_control = RuntimeControl()
    monkeypatch.setattr(models_api, "model_repository", ModelRepository())
    monkeypatch.setattr(models_api, "model_lifecycle_repository", LifecycleRepository())
    monkeypatch.setattr(models_api, "provider_manager", manager)
    app = FastAPI()
    app.include_router(models_api.router)
    response = TestClient(app).get(
        f"/api/v1/models/{model.model_id}/lifecycle",
        headers={"Authorization": "Bearer lifecycle-resource-admin"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["execution_readiness"]["state"] == "resource_blocked"
    assert payload["execution_readiness"]["resources"]["reasons"] == ["insufficient VRAM"]
    assert provider.availability_calls == 0
    assert payload["runtime_availability"]["state"] == "unknown"
    assert payload["runtime_availability"]["inventory_status"] == "available"
    cached_assessment["observed_at"] = "2025-01-01T00:00:00+00:00"
    stale = TestClient(app).get(
        f"/api/v1/models/{model.model_id}/lifecycle",
        headers={"Authorization": "Bearer lifecycle-resource-admin"},
    ).json()
    assert stale["execution_readiness"]["state"] == "resource_state_unknown"
    assert stale["execution_readiness"]["resources"]["state"] == "unknown"


def test_lifecycle_runtime_activity_is_independent_of_inventory_status(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "lifecycle-runtime-dimension")
    model = ModelRecord(
        model_id="private-runtime:busy-model-r3", name="Busy Model",
        provider="private-runtime", provider_type="local-runtime", status=ModelStatus.AVAILABLE,
    )

    class ModelRepository:
        def get(self, model_id):
            return model.model_dump(mode="json") if model_id == model.model_id else None

    class LifecycleRepository:
        def record_observation(self, model_id, snapshot, principal_id=None):
            return {"event_id": 1, "changed": True}

    class Provider:
        provider_name = "private-runtime"
        execution_scope = "local"

        def authentication_status(self): return "not_required"
        def availability_scope(self): return "configuration_only"
        def adapter_contract(self):
            return {"contract_version": "1", "protocol": "private-local", "operations": ["generation"]}

    manager = ProviderManager()
    manager.register(Provider())
    manager._active_model_calls[("private-runtime", "busy-model-r3")] = 1
    monkeypatch.setattr(models_api, "model_repository", ModelRepository())
    monkeypatch.setattr(models_api, "model_lifecycle_repository", LifecycleRepository())
    monkeypatch.setattr(models_api, "provider_manager", manager)
    app = FastAPI()
    app.include_router(models_api.router)
    response = TestClient(app).get(
        f"/api/v1/models/{model.model_id}/lifecycle",
        headers={"Authorization": "Bearer lifecycle-runtime-dimension"},
    )
    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["discovery"]["inventory_status"] == "available"
    assert snapshot["runtime_availability"]["state"] == "working"
    assert snapshot["runtime_availability"]["inventory_status"] == "available"
    manager._active_model_calls.clear()

    class StaleRuntimeStatus:
        def status(self):
            return {"activity": [{
                "provider": "private-runtime", "model": "busy-model-r3", "state": "idle",
                "observed_at": "2025-01-01T00:00:00+00:00",
            }], "assessments": {}}

    manager.runtime_control = StaleRuntimeStatus()
    stale = TestClient(app).get(
        f"/api/v1/models/{model.model_id}/lifecycle",
        headers={"Authorization": "Bearer lifecycle-runtime-dimension"},
    ).json()
    assert stale["runtime_availability"]["state"] == "unknown"
    assert stale["runtime_availability"]["last_observed_state"] == "idle"
import time

