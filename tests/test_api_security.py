import hashlib

from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.routing import APIRoute

from app.api.access import router as access_router
from app.api.agents import router as agents_router
from app.api.allocator import router as allocator_router
import app.api.allocator as allocator_api
from app.api.alerts import router as alerts_router
import app.api.alerts as alerts_api
from app.api.benchmarks import router as benchmarks_router
from app.api.change_history import router as change_history_router
import app.api.change_history as change_history_api
from app.api.discovery import router as discovery_router
from app.api.evaluation import router as evaluation_router
from app.api.execution_history import router as execution_router
from app.api.history import router as history_router
from app.api.intelligence import router as intelligence_router
from app.api.models import router as models_router
from app.api.providers import router as providers_router
from app.api.scheduler import router as scheduler_router
from app.api.workspaces import router as workspaces_router
import app.api.execution_history as execution_api
from app.schemas.execution import ExecutionResult
from app.security.api_key import require_operator


def create_client():
    app = FastAPI()
    for router in (
        allocator_router,
        access_router,
        alerts_router,
        benchmarks_router,
        change_history_router,
        discovery_router,
        evaluation_router,
        execution_router,
        history_router,
        intelligence_router,
        models_router,
        providers_router,
        scheduler_router,
        workspaces_router,
    ):
        app.include_router(router)
    return TestClient(app)


def test_all_versioned_api_groups_require_a_configured_key(monkeypatch):
    monkeypatch.delenv("NADS_API_KEY", raising=False)
    monkeypatch.delenv("NADS_OPERATOR_API_KEY", raising=False)
    monkeypatch.delenv("NADS_READONLY_API_KEY", raising=False)
    client = create_client()

    responses = [
        client.get("/api/v1/providers/"),
        client.get("/api/v1/benchmarks/"),
        client.get("/api/v1/workspaces/"),
        client.get("/api/v1/models/"),
        client.get("/api/v1/evaluation/models"),
        client.get("/api/v1/history/"),
        client.get("/api/v1/change-history/"),
        client.get("/api/v1/scheduler/status"),
        client.post("/api/v1/discovery/sync"),
        client.post("/api/v1/allocator/allocate", json={}),
        client.post(
            "/api/v1/intelligence/understand",
            json={"task": "Summarize a project"},
        ),
        client.get("/api/v1/executions/statistics"),
        client.patch("/api/v1/alerts/1/status?status=read"),
    ]

    assert all(response.status_code == 503 for response in responses)
    assert all("NADS_API_KEY" in response.json()["detail"] for response in responses)


def test_provider_catalog_is_available_with_valid_key(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-nads-key")
    monkeypatch.delenv("NADS_OPERATOR_API_KEY", raising=False)
    monkeypatch.delenv("NADS_READONLY_API_KEY", raising=False)

    response = create_client().get(
        "/api/v1/providers/",
        headers={"Authorization": "Bearer test-nads-key"},
    )

    assert response.status_code == 200
    assert response.json()["provider_count"] == 6


def test_allocator_api_passes_open_benchmark_category_to_shared_ranker(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-nads-key")
    captured = {}

    class Allocator:
        def allocate(self, **kwargs):
            captured.update(kwargs)
            return {"status": "allocated", "selected_model": {
                "model_id": "private-runtime:prediction-r17",
                "ranking_evidence": {"benchmark": {
                    "category": kwargs["benchmark_category"],
                    "average_score_percent": 84.0,
                }},
            }}

    monkeypatch.setattr(allocator_api, "model_allocator", Allocator())
    response = create_client().post(
        "/api/v1/allocator/allocate",
        headers={"Authorization": "Bearer test-nads-key"},
        json={"required_capabilities": ["robotics_navigation"],
              "benchmark_category": "robotics-navigation-v3"},
    )

    assert response.status_code == 200
    assert captured["required_capabilities"] == ["robotics_navigation"]
    assert captured["benchmark_category"] == "robotics-navigation-v3"
    assert response.json()["selected_model"]["ranking_evidence"]["benchmark"]["average_score_percent"] == 84.0


def test_allocator_api_rejects_blank_benchmark_category(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-nads-key")
    response = create_client().post(
        "/api/v1/allocator/allocate",
        headers={"Authorization": "Bearer test-nads-key"},
        json={"benchmark_category": "   "},
    )
    assert response.status_code == 422


def test_read_only_key_can_inspect_but_cannot_execute_or_sync(monkeypatch):
    monkeypatch.delenv("NADS_API_KEY", raising=False)
    monkeypatch.delenv("NADS_OPERATOR_API_KEY", raising=False)
    monkeypatch.setenv("NADS_READONLY_API_KEY", "viewer-key")
    provider_calls = []

    async def fake_generate(**kwargs):
        provider_calls.append(kwargs)
        return ExecutionResult(
            provider="ollama",
            model_id="test-model",
            response="done",
        )

    monkeypatch.setattr(execution_api.provider_manager, "generate", fake_generate)
    client = create_client()
    headers = {"Authorization": "Bearer viewer-key"}

    session = client.get("/api/v1/access/session", headers=headers)
    catalog = client.get("/api/v1/providers/", headers=headers)
    generation = client.post(
        "/api/v1/executions/generate",
        headers=headers,
        json={
            "provider": "ollama",
            "model": "test-model",
            "prompt": "Say hello",
        },
    )
    discovery_sync = client.post("/api/v1/discovery/sync", headers=headers)

    assert session.status_code == 200
    assert session.json() == {
        "role": "read_only",
        "principal_id": "credential_" + hashlib.sha256(b"viewer-key").hexdigest(),
        "can_read": True,
        "can_operate": False,
    }
    assert catalog.status_code == 200
    assert generation.status_code == 403
    assert discovery_sync.status_code == 403
    assert provider_calls == []


def test_operator_key_can_run_protected_operations(monkeypatch):
    monkeypatch.delenv("NADS_API_KEY", raising=False)
    monkeypatch.setenv("NADS_OPERATOR_API_KEY", "operator-key")
    monkeypatch.delenv("NADS_READONLY_API_KEY", raising=False)
    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            provider="ollama",
            model_id="test-model",
            response="done",
        )

    monkeypatch.setattr(execution_api.provider_manager, "generate", fake_generate)
    headers = {"Authorization": "Bearer operator-key"}
    client = create_client()

    session = client.get("/api/v1/access/session", headers=headers)
    response = client.post(
        "/api/v1/executions/generate",
        headers=headers,
        json={
            "provider": "ollama",
            "model": "test-model",
            "prompt": "Say hello",
        },
    )

    assert session.status_code == 200
    assert session.json()["role"] == "operator"
    assert session.json()["can_operate"] is True
    assert response.status_code == 200
    assert len(calls) == 1


def test_mutating_or_provider_execution_routes_require_operator_scope():
    read_only_post_routes = {
        "/api/v1/allocator/allocate",
        "/api/v1/executions/compare",
        "/api/v1/intelligence/understand",
    }
    routers = (
        agents_router,
        allocator_router,
        alerts_router,
        benchmarks_router,
        change_history_router,
        discovery_router,
        execution_router,
        history_router,
        intelligence_router,
        models_router,
        providers_router,
        scheduler_router,
        workspaces_router,
    )
    unchecked = []

    for router in routers:
        for route in router.routes:
            if not isinstance(route, APIRoute):
                continue
            methods = route.methods or set()
            if not methods.intersection({"POST", "PUT", "PATCH", "DELETE"}):
                continue
            if route.path in read_only_post_routes:
                continue
            dependencies = route.dependant.dependencies
            if not any(dependency.call is require_operator for dependency in dependencies):
                unchecked.append((route.path, sorted(methods)))

    assert unchecked == []


def test_alert_and_change_history_apis_forward_pagination(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "pagination-test-key")
    calls = []

    class FakeAlertRepository:
        def list_all(self, **kwargs):
            calls.append(("alerts", kwargs))
            return []

    class FakeChangeRepository:
        def list_all(self, **kwargs):
            calls.append(("changes", kwargs))
            return []

    monkeypatch.setattr(alerts_api, "model_alert_repository", FakeAlertRepository())
    monkeypatch.setattr(
        change_history_api,
        "model_change_repository",
        FakeChangeRepository(),
    )
    client = create_client()
    headers = {"Authorization": "Bearer pagination-test-key"}

    alerts = client.get("/api/v1/alerts/?limit=7&offset=14", headers=headers)
    changes = client.get(
        "/api/v1/change-history/?limit=9&offset=18",
        headers=headers,
    )

    assert alerts.status_code == 200
    assert changes.status_code == 200
    assert calls[0][0] == "alerts"
    assert calls[0][1]["limit"] == 7
    assert calls[0][1]["offset"] == 14
    assert calls[1][0] == "changes"
    assert calls[1][1]["limit"] == 9
    assert calls[1][1]["offset"] == 18
