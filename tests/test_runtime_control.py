import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import resources
from app.database.connection import Base
from app.intelligence.model_registry import ModelRegistry
from app.providers.base import BaseProvider
from app.providers.local_inference_lease import LocalInferenceLease
from app.providers.provider_manager import ProviderManager
from app.schemas.model import ModelRecord
from app.services.runtime_control import RuntimeControl, RuntimeLimits


class Runtime(BaseProvider):
    execution_scope = "local"
    provider_name = "lab-engine"
    supports_model_unloading = supports_resource_reporting = True

    def __init__(self):
        self.calls = []
        self.busy = False

    async def discover_models(self):
        return []

    async def is_available(self):
        return True

    async def get_resource_report(self):
        return {"models": [{"name": "signal-x", "size_vram": 500000000,
                            "size": 500000000, "busy": self.busy}]}

    async def unload_model(self, model):
        self.calls.append("unload")
        return {"state": "unloaded"}

    async def generate(self, model, prompt, **kwargs):
        self.calls.append("generate")
        return {"response": "ok"}


@pytest.fixture
def setup(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'controls.db'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    manager = ProviderManager()
    provider = Runtime()
    manager.register(provider)
    now = [datetime.now(timezone.utc)]
    active = []
    registry = ModelRegistry()
    model = ModelRecord(model_id="lab-engine:signal-x", provider="lab-engine", name="signal-x", provider_type="custom")
    registry.register(model)
    state = {"ram_available_mb": 4096, "cpu_percent": 10, "gpus": [{"free_mb": 900}]}

    def restart():
        manager.runtime_control = RuntimeControl(
            manager, SimpleNamespace(active_payloads=lambda: active), sessions, registry,
            lambda: dict(state), lambda: now[0],
        )
        return manager.runtime_control

    yield SimpleNamespace(control=restart(), restart=restart, active=active, now=now, model=model.model_id,
                          provider=provider, manager=manager, state=state)
    engine.dispose()


def test_operator_approved_dedicated_idle_unload_and_restart(setup, monkeypatch):
    s = setup
    monkeypatch.setenv("NADS_API_KEY", "admin-test")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "reader-test")
    monkeypatch.setattr(resources, "runtime_control", s.control)
    app = FastAPI()
    app.include_router(resources.router)
    url = "/api/v1/resources/runtime/lab-engine"
    body = dict(dedicated_models=[s.model], idle_seconds=60)
    with TestClient(app, headers={"Authorization": "Bearer admin-test"}) as client:
        assert client.put(url, json=body, headers={"Authorization": "Bearer reader-test"}).status_code == 403
        assert client.put(url, json=dict(body, concurrency=2)).status_code == 422
        assert client.put(url, json=body).status_code == 200
        assert client.get("/api/v1/resources/runtime").json()["local_limit"] == 1
    async def run():
        s.now[0] += timedelta(seconds=61)
        assert await s.control.sweep() == []  # no observed NADS call
        result = await s.manager.generate("lab-engine", s.model, "hello", record_history=False)
        assert result.success, result.error
        assert s.control.assessments["lab-engine"]["loaded"]
        s.now[0] += timedelta(seconds=50)
        assert await s.control.sweep() == []
        assert (await s.manager.generate("lab-engine", s.model, "again", record_history=False)).success
        s.now[0] += timedelta(seconds=20)
        assert await s.control.sweep() == []
        controller = s.restart()
        s.now[0] += timedelta(seconds=41)
        s.active.append({"status": "queued"})
        assert await controller.sweep() == []
        s.active.clear()
        s.provider.busy = True
        assert await controller.sweep() == []
        s.provider.busy = False
        lease = LocalInferenceLease.try_acquire()
        try:
            with pytest.raises(ValueError, match="active execution"):
                await controller.sweep()
        finally:
            lease.release()
        assert (await controller.sweep())[0]["model_id"] == s.model
        assert await controller.sweep() == []
        assert s.provider.calls == ["generate", "generate", "unload"]
    asyncio.run(run())


def test_pressure_queues_and_cancellation_releases_capacity(setup):
    s = setup
    async def run():
        s.state["ram_available_mb"] = 100
        call = asyncio.create_task(s.manager.generate("lab-engine", s.model, "pressure", record_history=False))
        for _ in range(100):
            if s.control.assessments:
                break
            await asyncio.sleep(.01)
        assert s.manager.model_runtime_states()[0]["state"] == "queued"
        assert not s.provider.calls
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        assert s.manager.model_runtime_states() == []
        s.state["ram_available_mb"] = 4096
        assert (await s.manager.generate("lab-engine", s.model, "retry", record_history=False)).success
        assert s.provider.calls == ["generate"]
    asyncio.run(run())


def test_external_admission_adapts_without_inference(setup):
    s = setup
    s.provider.execution_scope = "external"
    limits = RuntimeLimits(concurrency=3)
    async def run():
        for cpu, expected in [(5, 3), (85, 1), (99, 0)]:
            s.state["cpu_percent"] = cpu
            decision = await s.restart().assess(s.provider, s.model, limits, 2000)
            assert decision["capacity"] == expected
        assert not s.provider.calls
    asyncio.run(run())


def test_rolling_request_quota_survives_restart_and_expires(setup):
    assert setup.control.claim_request("private", 1)
    assert not setup.restart().claim_request("private", 1)
    assert setup.control.claim_request("other", 1)
    setup.now[0] += timedelta(seconds=60)
    assert setup.restart().claim_request("private", 1)
