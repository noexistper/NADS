from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.execution_history as executions_api
import app.api.providers as providers_api
from app.providers.base import BaseProvider
from app.providers.provider_manager import ProviderManager


class DispatchAdapter(BaseProvider):
    provider_name = "synthetic-dispatch"
    execution_scope = "external"
    supports_streaming = True
    supports_cancellation = True
    supports_usage_reporting = True
    supports_pricing_reporting = True
    supports_rate_limit_reporting = True
    supports_model_unloading = True

    async def is_available(self):
        return True

    async def discover_models(self):
        return []

    async def generate(self, model, prompt, **kwargs):
        return {"response": "not streamed"}

    async def stream_generate(self, model, prompt, **kwargs):
        yield {"type": "delta", "text": "streamed "}
        yield {"type": "delta", "text": "response"}
        yield {
            "type": "completed",
            "usage": {"input_tokens": 2, "output_tokens": 2},
            "finish_reason": "stop",
        }

    async def cancel_execution(self, execution_id):
        return True

    async def get_usage_report(self):
        return {"input_tokens": 3, "output_tokens": 4, "api_key": "secret-value"}

    async def get_pricing_report(self):
        return {"currency": "USD", "source": "synthetic"}

    async def get_rate_limit_report(self):
        return {"remaining_requests": 11, "reset_after_seconds": 45}

    async def unload_model(self, model):
        return {"state": "unloaded", "model": model}


def test_stream_and_provider_report_routes_are_operator_protected_and_normalized(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "dispatch-admin-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "dispatch-reader-key")
    manager = ProviderManager()
    manager.register(DispatchAdapter())
    monkeypatch.setattr(manager, "_record_execution", lambda *args, **kwargs: None)
    monkeypatch.setattr(executions_api, "provider_manager", manager)
    monkeypatch.setattr(providers_api, "provider_manager", manager)
    audit_events = []
    monkeypatch.setattr(
        providers_api, "model_change_repository",
        type("AuditStub", (), {"save_many": lambda self, events: audit_events.extend(events)})(),
    )
    app = FastAPI()
    app.include_router(executions_api.router)
    app.include_router(providers_api.router)
    client = TestClient(app)

    reader = {"Authorization": "Bearer dispatch-reader-key"}
    operator = {"Authorization": "Bearer dispatch-admin-key"}
    stream_request = {
        "provider": "synthetic-dispatch", "model": "unknown-private-r9",
        "prompt": "Say one short phrase.", "record_history": False,
    }
    assert client.post("/api/v1/executions/stream", headers=reader,
                       json=stream_request).status_code == 403
    assert client.post("/api/v1/executions/stream", headers=operator,
                       json=stream_request).status_code == 403
    stream_request["paid_execution_authorized"] = True
    response = client.post("/api/v1/executions/stream", headers=operator, json=stream_request)
    assert response.status_code == 200
    assert '"type":"delta","text":"streamed "' in response.text
    assert '"type":"completed"' in response.text
    assert '"response":"streamed response"' in response.text

    assert client.get("/api/v1/providers/synthetic-dispatch/reports/usage",
                      headers=reader).status_code == 403
    report = client.get("/api/v1/providers/synthetic-dispatch/reports/usage",
                        headers=operator)
    assert report.status_code == 200
    assert report.json()["report"]["api_key"] == "[redacted]"
    pricing = client.get("/api/v1/providers/synthetic-dispatch/reports/pricing",
                         headers=operator)
    assert pricing.json()["report"]["source"] == "synthetic"
    status = client.get("/api/v1/providers/status", headers=operator)
    assert status.status_code == 200
    assert status.json()["providers"][0]["execution_scope"] == "external"
    limits = client.get("/api/v1/providers/synthetic-dispatch/reports/rate_limits",
                        headers=operator)
    assert limits.status_code == 200
    assert limits.json()["report"]["remaining_requests"] == 11

    assert client.post("/api/v1/providers/synthetic-dispatch/models/unload", headers=reader,
                       json={"model_id": "private-r9"}).status_code == 403
    assert client.post("/api/v1/providers/synthetic-dispatch/models/unload", headers=operator,
                       json={"model_id": "private-r9"}).json()["result"] == {
                           "state": "unloaded", "model": "private-r9",
                       }
    assert audit_events[0]["change_type"] == "model_unloaded"


def test_provider_rate_admission_uses_http_429_and_does_not_dispatch(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "dispatch-admin-key")
    manager = ProviderManager()
    adapter = DispatchAdapter()
    calls = []

    async def exhausted_report():
        return {"remaining_requests": 0}

    async def forbidden_generate(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("provider generation must not be reached")

    adapter.get_rate_limit_report = exhausted_report
    adapter.generate = forbidden_generate
    manager.register(adapter)
    monkeypatch.setattr(executions_api, "provider_manager", manager)
    app = FastAPI()
    app.include_router(executions_api.router)
    client = TestClient(app)

    response = client.post(
        "/api/v1/executions/generate",
        headers={"Authorization": "Bearer dispatch-admin-key"},
        json={
            "provider": "synthetic-dispatch", "model": "unknown-private-r9",
            "prompt": "test", "paid_execution_authorized": True,
            "record_history": False,
        },
    )
    assert response.status_code == 429
    assert "exhausted" in response.json()["detail"].lower()
    assert calls == []
