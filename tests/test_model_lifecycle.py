from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.models as models_api
from app.providers.provider_manager import ProviderExecutionNotAuthorized, ProviderManager
from app.schemas.model import ModelCapabilities, ModelMetadata, ModelRecord, ModelStatus
from app.schemas.content import IOFormatContract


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
        def record_observation(self, model_id, snapshot):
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
        def record_observation(self, model_id, snapshot):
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
        def record_observation(self, model_id, snapshot):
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
import time

