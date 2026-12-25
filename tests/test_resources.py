from app.services import resource_monitor as module
from app.services.resource_monitor import ResourceMonitor
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.connection import Base
from app.database.resource_history_repository import ResourceHistoryRepository


class Jobs:
    def active_payloads(self):
        return [{"status": "queued"}, {"status": "running"}]


class Sessions:
    def list_active(self):
        return [{"tasks": [{"status": "queued"}, {"status": "completed"}]}]

    def list_recent(self):
        return [{"tasks": [{"result": {"usage": {"calls": 2, "prompt_tokens": 80,
                                                    "completion_tokens": 40, "total_tokens": 120}}}]}]


def test_resource_snapshot_reports_local_state_without_secrets(monkeypatch):
    class Memory:
        total = 16_000
        available = 8_000
        percent = 50.0

    monkeypatch.setattr(module.psutil, "virtual_memory", lambda: Memory())
    monkeypatch.setattr(module.psutil, "cpu_percent", lambda interval: 12.5)
    monkeypatch.setattr(ResourceMonitor, "_gpu", staticmethod(lambda: {"available": False, "reason": "nvidia-smi_unavailable"}))
    monkeypatch.setattr(ResourceMonitor, "_ollama", staticmethod(lambda: {"available": True, "models": [{"name": "local-model"}]}))
    snapshot = ResourceMonitor(Jobs(), Sessions()).snapshot()
    assert snapshot["host"]["cpu_percent"] == 12.5
    assert snapshot["agents"] == {"active_jobs": 2, "queued_jobs": 1, "running_jobs": 1,
                                  "local_inference": []}
    assert snapshot["development"] == {
        "active_sessions": 1,
        "queued_tasks": 1,
        "usage_recent_sessions": {"prompt_tokens": 80, "completion_tokens": 40,
                                   "total_tokens": 120, "model_calls": 2, "session_count": 1,
                                   "ollama_api_cost_usd": 0.0,
                                   "cost_scope": "Ollama API usage; local compute electricity is excluded."},
    }
    assert snapshot["ollama"]["models"][0]["name"] == "local-model"
    assert "api_key" not in str(snapshot).lower()


def test_resource_snapshot_distinguishes_nads_working_calls_without_guessing_idle_models(monkeypatch):
    class Memory:
        total = 16_000
        available = 8_000
        percent = 50.0

    class ProviderCalls:
        def model_runtime_states(self):
            return [{"provider": "private-runtime", "model_id": "custom-trained-r99",
                     "state": "working", "active_calls": 1,
                     "observed_by": "nads_provider_manager"}]

    monkeypatch.setattr(module.psutil, "virtual_memory", lambda: Memory())
    monkeypatch.setattr(module.psutil, "cpu_percent", lambda interval: 1.0)
    monkeypatch.setattr(ResourceMonitor, "_gpu", staticmethod(lambda: {"available": False}))
    monkeypatch.setattr(ResourceMonitor, "_ollama", staticmethod(lambda: {"available": True, "models": [
        {"name": "custom-trained-r99", "size_vram": 4},
        {"name": "other-app-model", "size_vram": 8},
    ]}))

    snapshot = ResourceMonitor(Jobs(), Sessions(), provider_manager=ProviderCalls()).snapshot()
    assert snapshot["model_calls"] == [{
        "provider": "private-runtime", "model_id": "custom-trained-r99", "state": "working",
        "active_calls": 1, "observed_by": "nads_provider_manager",
    }]
    assert [model["name"] for model in snapshot["ollama"]["models"]] == [
        "custom-trained-r99", "other-app-model",
    ]
    assert all("idle" not in model for model in snapshot["ollama"]["models"])


def test_resource_snapshot_includes_bounded_platform_usage_and_cost_evidence(monkeypatch):
    class Memory:
        total = 16_000
        available = 8_000
        percent = 50.0

    monkeypatch.setattr(module.psutil, "virtual_memory", lambda: Memory())
    monkeypatch.setattr(module.psutil, "cpu_percent", lambda interval: 1.0)
    monkeypatch.setattr(ResourceMonitor, "_gpu", staticmethod(lambda: {"available": False}))
    monkeypatch.setattr(ResourceMonitor, "_ollama", staticmethod(lambda: {"available": False, "models": []}))
    accounting = {
        "recorded_rows": 500, "total_matching_rows": 650, "truncated": True, "limit": 500,
        "token_usage": {"input_tokens": 1100, "output_tokens": 900, "total_tokens": 2000,
                        "recorded_executions": 500, "unknown_executions": 0,
                        "input_token_unknown": 0, "output_token_unknown": 0,
                        "total_token_unknown": 0},
        "totals": {"provider_reported": 0.25, "pricing_estimate": 0.1,
                   "known_local_api_fee": 0.0},
        "counts": {"provider_reported": 1, "pricing_estimate": 2,
                   "known_local_api_fee": 0, "unknown": 497},
    }

    snapshot = ResourceMonitor(Jobs(), Sessions(), usage_summary=lambda: accounting).snapshot()
    assert snapshot["provider_usage"] == {
        "state": "recorded", "recorded_rows": 500, "total_matching_rows": 650,
        "truncated": True, "limit": 500, "token_usage": accounting["token_usage"],
        "costs_usd": accounting["totals"], "cost_records": accounting["counts"],
        "scope": "All owner-attributed provider execution and content-free metering records in the bounded window.",
    }
    assert "prompt" not in str(snapshot["provider_usage"]).lower()


def test_operator_resource_api_reads_persisted_content_free_usage(tmp_path, monkeypatch):
    import app.api.resources as resources
    from app.database.connection import Base
    from app.database.models.execution_history import ExecutionHistory
    from app.database.usage_metering_repository import UsageMeteringRepository
    from app.schemas.execution import ExecutionUsage

    monkeypatch.setenv("NADS_API_KEY", "resource-usage-operator")
    engine = create_engine(f"sqlite:///{(tmp_path / 'resource-usage.db').as_posix()}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(resources, "SessionLocal", sessions)
    with sessions() as db:
        UsageMeteringRepository(db).create(
            provider="synthetic-resource-provider", model_id="private-model-r41",
            operation="generation", principal_id="credential_operator", project_id="resource-project",
            success=True, usage=ExecutionUsage(prompt_tokens=17, completion_tokens=11, total_tokens=28),
            execution_time_ms=63.0, cost={"basis": "pricing_estimate", "amount": 0.003},
        )
        assert db.query(ExecutionHistory).count() == 0

    monkeypatch.setattr(ResourceMonitor, "_gpu", staticmethod(lambda: {"available": False}))
    monkeypatch.setattr(ResourceMonitor, "_ollama", staticmethod(lambda: {"available": False, "models": []}))
    monkeypatch.setattr(
        resources, "resource_monitor",
        ResourceMonitor(Jobs(), Sessions(), usage_summary=resources._provider_usage_summary),
    )
    app = FastAPI()
    app.include_router(resources.router)
    try:
        response = TestClient(app).get(
            "/api/v1/resources", headers={"Authorization": "Bearer resource-usage-operator"},
        )
        assert response.status_code == 200
        usage = response.json()["provider_usage"]
        assert usage["state"] == "recorded"
        assert usage["token_usage"]["input_tokens"] == 17
        assert usage["token_usage"]["output_tokens"] == 11
        assert usage["token_usage"]["total_tokens"] == 28
        assert usage["costs_usd"]["pricing_estimate"] == 0.003
        assert usage["recorded_rows"] == usage["total_matching_rows"] == 1
        assert "private-model-r41" not in str(response.json())
        assert "prompt" not in str(usage).lower()
    finally:
        engine.dispose()


def test_resource_limit_values_are_bounded(monkeypatch):
    monkeypatch.setenv("NADS_AGENT_WORKER_CONCURRENCY", "999")
    monkeypatch.setenv("NADS_OLLAMA_MAX_CONCURRENT", "invalid")
    monkeypatch.setenv("NADS_WORKSPACE_MAX_CONCURRENT", "0")
    snapshot = ResourceMonitor(Jobs(), Sessions()).snapshot()
    assert snapshot["limits"] == {
        "agent_worker_concurrency": 1,
        "ollama_concurrency": 1,
        "workspace_concurrency": 1,
        "model_admission": {"minimum_free_ram_mb": 1024, "maximum_cpu_percent": 95.0,
                            "gpu_reserve_mb": 512},
    }


def test_resource_snapshots_are_persisted_and_returned_newest_first(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'resource-history.db'}")
    Base.metadata.create_all(engine)
    history = ResourceHistoryRepository(sessionmaker(bind=engine))
    history.add({"sampled_at": "2026-12-23T10:00:00+00:00", "host": {"cpu_percent": 12}})
    history.add({"sampled_at": "2026-12-23T10:01:00+00:00", "host": {"cpu_percent": 15}})
    history.add({"sampled_at": "2026-12-23T10:01:20+00:00", "host": {"cpu_percent": 16}})
    assert [row["host"]["cpu_percent"] for row in history.list_recent(1)] == [15]
    assert [row["host"]["cpu_percent"] for row in history.list_recent(10)] == [15, 12]


def test_persisted_resource_sample_reconciles_provider_calls_and_job_queue(tmp_path, monkeypatch):
    class ProviderManager:
        def model_runtime_states(self):
            return [{"provider": "private-runtime-r91", "model_id": "custom-model-x7",
                     "state": "working", "active_calls": 1, "queued_calls": 0,
                     "observed_by": "nads_provider_manager"}]

    class ActiveJobs:
        def active_payloads(self):
            return [
                {"job_id": "job-running", "status": "running",
                 "request": {"provider": "private-runtime-r91", "model": "custom-model-x7"}},
                {"job_id": "job-queued", "status": "queued", "request": {"provider": "other"}},
            ]

    class ActiveSessions:
        def list_active(self):
            return []

        def list_recent(self):
            return []

    class Memory:
        total = 16_000
        available = 8_000
        percent = 50.0

    monkeypatch.setattr(module.psutil, "virtual_memory", lambda: Memory())
    monkeypatch.setattr(module.psutil, "cpu_percent", lambda interval: 12.5)
    monkeypatch.setattr(ResourceMonitor, "_gpu", staticmethod(lambda: {"available": False}))
    monkeypatch.setattr(ResourceMonitor, "_ollama", staticmethod(lambda: {"available": False, "models": []}))
    engine = create_engine(f"sqlite:///{(tmp_path / 'resource-reconciliation.db').as_posix()}")
    Base.metadata.create_all(engine)
    history = ResourceHistoryRepository(sessionmaker(bind=engine))
    try:
        monitor = ResourceMonitor(ActiveJobs(), ActiveSessions(), history=history,
                                  provider_manager=ProviderManager())
        sampled = monitor.snapshot()
        restored = history.list_recent(1)[0]
        assert restored["model_calls"] == sampled["model_calls"]
        assert restored["agents"] == sampled["agents"]
        assert restored["model_calls"][0]["state"] == "working"
        assert restored["agents"]["active_jobs"] == 2
        assert restored["agents"]["queued_jobs"] == 1
        assert restored["agents"]["running_jobs"] == 1
    finally:
        engine.dispose()


def test_resource_api_requires_operator(monkeypatch):
    from app.api import resources

    monkeypatch.setenv("NADS_API_KEY", "test-admin-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "test-read-key")
    monkeypatch.setattr(resources.resource_monitor, "snapshot", lambda: {"host": {"cpu_percent": 0}})
    app = FastAPI()
    app.include_router(resources.router)
    with TestClient(app) as client:
        denied = client.get("/api/v1/resources", headers={"Authorization": "Bearer test-read-key"})
        allowed = client.get("/api/v1/resources", headers={"Authorization": "Bearer test-admin-key"})
    assert denied.status_code == 403
    assert allowed.status_code == 200
    assert allowed.json() == {"host": {"cpu_percent": 0}}
