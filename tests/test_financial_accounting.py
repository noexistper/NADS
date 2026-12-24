from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finance.cost_accounting import calculate_execution_cost
from app.schemas.model import ModelCapabilities, ModelRecord, ModelStatus
import app.api.models as models_api


def test_cost_accounting_distinguishes_reported_estimated_and_unknown():
    estimated = calculate_execution_cost(
        provider="custom-gateway", execution_scope="external",
        usage={"prompt_tokens": 1_000_000, "completion_tokens": 500_000},
        pricing_model={
            "cost_per_million_input_tokens": 2.0,
            "cost_per_million_output_tokens": 4.0,
        },
    )
    reported = calculate_execution_cost(
        provider="custom-gateway", execution_scope="external",
        usage={"prompt_tokens": 2, "completion_tokens": 3},
        pricing_model=None, raw_result={"provider_metadata": {"cost_usd": 0.0007}},
    )
    unknown = calculate_execution_cost(
        provider="custom-gateway", execution_scope="external",
        usage={"prompt_tokens": None, "completion_tokens": None}, pricing_model=None,
    )
    local = calculate_execution_cost(
        provider="private-runtime", execution_scope="local",
        usage={"prompt_tokens": None, "completion_tokens": None}, pricing_model=None,
    )

    assert estimated["amount"] == 4.0
    assert estimated["basis"] == "pricing_estimate"
    assert reported["amount"] == 0.0007
    assert reported["basis"] == "provider_reported"
    assert unknown["amount"] is None
    assert unknown["basis"] == "unknown"
    assert local["amount"] == 0.0
    assert local["basis"] == "known_local_api_fee"


def test_operator_can_configure_model_rates_without_provider_execution(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "financial-admin-key")
    model = ModelRecord(
        model_id="custom:finance-test", name="Finance Test", provider="custom",
        provider_type="custom", status=ModelStatus.DISCOVERED,
        capabilities=ModelCapabilities(),
    )
    saved = []

    class FakeRepository:
        def get(self, model_id):
            return model.model_dump(mode="json") if model_id == model.model_id else None

        def save_many(self, models):
            saved.extend(models)

    monkeypatch.setattr(models_api, "model_repository", FakeRepository())
    monkeypatch.setattr(models_api, "model_registry", type("Registry", (), {"register": lambda self, item: item})())
    app = FastAPI()
    app.include_router(models_api.router)
    response = TestClient(app).put(
        f"/api/v1/models/{model.model_id}/pricing",
        headers={"Authorization": "Bearer financial-admin-key"},
        json={
            "currency": "USD",
            "input_cost_per_million_tokens": 0.25,
            "output_cost_per_million_tokens": 1.5,
        },
    )

    assert response.status_code == 200
    assert response.json()["source"] == "operator_configured"
    assert saved[0].cost_per_million_input_tokens == 0.25
    assert saved[0].cost_per_million_output_tokens == 1.5

