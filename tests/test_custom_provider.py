import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.models as models_api
import app.providers.custom as custom_provider_module
from app.intelligence.model_registry import ModelRegistry
from app.providers.custom import CustomProvider
from app.providers.provider_manager import ProviderManager


class FakeResponse:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body

    def raise_for_status(self):
        return None


class FakeAsyncClient:
    def __init__(self, response, calls):
        self.response = response
        self.calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def test_custom_provider_executes_registered_openai_compatible_endpoint(
    monkeypatch,
):
    record = {
        "model_id": "custom:server-model",
        "name": "Friendly display name",
        "provider": "custom",
        "api_endpoint": "http://localhost:9000/v1",
    }
    monkeypatch.setattr(
        custom_provider_module.model_repository,
        "list_all",
        lambda provider, limit: [record],
    )
    monkeypatch.setattr(
        custom_provider_module.model_repository,
        "get",
        lambda model_id: record if model_id == record["model_id"] else None,
    )
    monkeypatch.setenv("CUSTOM_PROVIDER_API_KEY", "custom-test-key")

    calls = []

    def make_client(**kwargs):
        return FakeAsyncClient(
            FakeResponse({
                "id": "custom-result-1",
                "model": "server-model",
                "choices": [{
                    "message": {"role": "assistant", "content": "Custom reply"},
                    "finish_reason": "stop",
                }],
                "usage": {
                    "prompt_tokens": 9,
                    "completion_tokens": 3,
                    "total_tokens": 12,
                },
            }),
            calls,
        )

    monkeypatch.setattr(
        "app.providers.custom.httpx.AsyncClient",
        make_client,
    )
    provider = CustomProvider()
    manager = ProviderManager()
    manager.register(provider)

    result = asyncio.run(manager.generate(
        provider_name="custom",
        model="custom:server-model",
        prompt="Say hello",
        instructions="Be concise",
        max_output_tokens=64,
        options={"temperature": 0.3},
        record_history=False,
        paid_execution_authorized=True,
    ))

    assert result.success is True
    assert result.response == "Custom reply"
    assert result.model_id == "server-model"
    assert result.finish_reason == "stop"
    assert result.usage.prompt_tokens == 9
    assert result.usage.completion_tokens == 3
    assert result.usage.total_tokens == 12
    assert calls[0][0] == "http://localhost:9000/v1/chat/completions"
    assert calls[0][1]["headers"]["Authorization"] == (
        "Bearer custom-test-key"
    )
    assert calls[0][1]["json"] == {
        "temperature": 0.3,
        "model": "server-model",
        "messages": [
            {"role": "system", "content": "Be concise"},
            {"role": "user", "content": "Say hello"},
        ],
        "stream": False,
        "max_tokens": 64,
    }


class FakeModelRepository:
    def __init__(self):
        self.models = {}

    def get(self, model_id):
        model = self.models.get(model_id)
        return model.model_dump(mode="json") if model else None

    def save_many(self, models):
        for model in models:
            self.models[model.model_id] = model
        return {"inserted": len(models), "updated": 0}


def create_models_client():
    app = FastAPI()
    app.include_router(models_api.router)
    return TestClient(app)


def test_custom_model_registration_is_key_gated_and_persisted(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-nads-key")
    repository = FakeModelRepository()
    registry = ModelRegistry()
    monkeypatch.setattr(models_api, "model_repository", repository)
    monkeypatch.setattr(models_api, "model_registry", registry)
    client = create_models_client()
    body = {
        "model_id": "server-model",
        "name": "Server model",
        "api_endpoint": "http://localhost:9000/v1",
    }

    unauthorized = client.post("/api/v1/models/custom", json=body)
    assert unauthorized.status_code == 401

    response = client.post(
        "/api/v1/models/custom",
        headers={"Authorization": "Bearer test-nads-key"},
        json=body,
    )

    assert response.status_code == 200
    assert response.json()["model_id"] == "custom:server-model"
    assert response.json()["api_endpoint"] == "http://localhost:9000/v1"
    assert repository.get("custom:server-model") is not None
    assert registry.get("custom:server-model") is not None


def test_custom_model_registration_preserves_open_capability_and_io_labels(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-nads-key")
    repository = FakeModelRepository()
    registry = ModelRegistry()
    monkeypatch.setattr(models_api, "model_repository", repository)
    monkeypatch.setattr(models_api, "model_registry", registry)

    response = create_models_client().post(
        "/api/v1/models/custom",
        headers={"Authorization": "Bearer test-nads-key"},
        json={
            "model_id": "private-forecast-r17",
            "name": "Private Forecast R17",
            "api_endpoint": "http://localhost:9000/v1",
            "capabilities": {
                "trajectory_forecasting": True,
                "robotics_navigation": True,
            },
            "input_formats": ["text", "spatial_tensor/v2"],
            "output_formats": ["trajectory/v1", "structured-data"],
            "input_contracts": [
                {
                    "format": "spatial_tensor/v2",
                    "media_type": "application/vnd.lab.spatial+json",
                    "version": "2",
                    "supports_artifact_reference": True,
                }
            ],
        },
    )

    assert response.status_code == 200
    model = registry.get("custom:private-forecast-r17")
    assert model.capabilities.model_dump()["trajectory_forecasting"] is True
    assert model.capability_evidence["robotics_navigation"] == "declared"
    assert model.metadata.input_formats == ["text", "spatial_tensor/v2"]
    assert model.metadata.output_formats == ["trajectory/v1", "structured-data"]
    assert model.metadata.input_contracts[0].version == "2"
    assert model.metadata.input_contracts[0].supports_artifact_reference is True


def test_custom_model_registration_rejects_remote_http_and_query_tokens(
    monkeypatch,
):
    monkeypatch.setenv("NADS_API_KEY", "test-nads-key")
    client = create_models_client()
    headers = {"Authorization": "Bearer test-nads-key"}

    for endpoint in (
        "http://remote.example.test/v1",
        "https://remote.example.test/v1?token=not-allowed",
        "https://user:password@remote.example.test/v1",
    ):
        response = client.post(
            "/api/v1/models/custom",
            headers=headers,
            json={
                "model_id": "server-model",
                "name": "Server model",
                "api_endpoint": endpoint,
            },
        )
        assert response.status_code == 422
