from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.models as models_api
from app.providers.provider_manager import ProviderManager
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
import time

