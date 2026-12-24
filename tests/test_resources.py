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
