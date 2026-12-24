"""Resource admission and opt-in idle management for registered runtimes."""

import asyncio
import logging
import time
from datetime import datetime, timezone

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from app.database.connection import SessionLocal
from app.database.models.resource_snapshot import ModelActivity, RuntimePolicy, RuntimeWindow
from app.intelligence.model_registry import model_registry
from app.intelligence.model_resource_policy import LocalModelResourcePolicy
from app.schemas.model import ModelRecord

logger = logging.getLogger(__name__)


class RuntimeLimits(BaseModel):
    model_config = {"extra": "forbid", "strict": True}

    requests_per_minute: int = Field(default=0, ge=0, le=10000)
    concurrency: int = Field(default=1, ge=1, le=8)
    wait_seconds: int = Field(default=30, ge=1, le=300)
    idle_seconds: int = Field(default=0, ge=0, le=86400)
    dedicated_models: list[str] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def validate_idle(self):
        if self.idle_seconds and self.idle_seconds < 60:
            raise ValueError("Idle time must be at least one minute.")
        if bool(self.dedicated_models) != bool(self.idle_seconds):
            raise ValueError("Idle management requires an explicit list of dedicated models and a timeout.")
        if len(set(self.dedicated_models)) != len(self.dedicated_models):
            raise ValueError("Model IDs must be distinct.")
        return self


class RuntimeControl:
    def __init__(self, manager, jobs, sessions=SessionLocal, registry=model_registry, sampler=None, clock=None):
        self.manager = manager
        self.jobs = jobs
        self.sessions = sessions
        self.registry = registry
        self.sampler = sampler or (lambda: LocalModelResourcePolicy.sample(include_residents=False))
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.assessments = {}
        self.unload_disabled = False
        self._cache = None
        self._sample_lock = asyncio.Lock()

    def policy(self, name):
        with self.sessions() as db:
            row = db.get(RuntimePolicy, name)
            return RuntimeLimits.model_validate(row.settings) if row else RuntimeLimits()

    def configure(self, name, settings, actor):
        adapter = self.manager.get_provider(name)
        if not adapter:
            raise ValueError("Provider is not registered.")
        local = adapter.execution_scope == "local"
        if local and settings.concurrency != 1:
            raise ValueError("Local inference is limited to one.")
        if settings.idle_seconds:
            contract = adapter.adapter_contract()
            if not local or not contract.get("resource_reporting") or not contract.get("model_unloading"):
                raise ValueError("Dedicated unloading requires a local runtime with residency and unload support.")
            for mid in settings.dedicated_models:
                record = self.registry.get(mid)
                if not record or record.provider.casefold() != name:
                    raise ValueError("Dedicated models must be registered to this provider.")
        with self.sessions.begin() as db:
            db.merge(RuntimePolicy(provider=name, settings=settings.model_dump(), updated_by=actor,
                                   updated_at=self.clock().isoformat()))
        return settings.model_dump()

    async def sample(self):
        async with self._sample_lock:
            if not self._cache or time.monotonic() - self._cache[0] > 1:
                self._cache = (time.monotonic(), await asyncio.to_thread(self.sampler))
            return dict(self._cache[1])

    async def assess(self, provider, mid, settings, context):
        state = await self.sample()
        name = provider.provider_name.casefold()
        if provider.execution_scope == "local":
            model = self.registry.get(mid) or self.registry.get(name + ":" + mid)
            if model is None or model.provider.casefold() != name:
                model = ModelRecord(model_id=mid, name=mid, provider=name, provider_type="local")
            if provider.adapter_contract().get("resource_reporting"):
                report = await asyncio.wait_for(self.manager.provider_report(name, "resources"), 5)
                state["loaded_models"] = report["report"].get("models", [])
            verdict = LocalModelResourcePolicy().evaluate(model, context, state)
            return {**verdict, "capacity": int(verdict["eligible"])}
        ram = state["ram_available_mb"]
        cpu = state["cpu_percent"]
        slots = 0 if ram < 1024 or cpu >= 95 else 1 if ram < 2048 or cpu >= 80 else settings.concurrency
        return {"capacity": slots, "eligible": bool(slots), "reasons": [] if slots else ["Host under pressure."]}

    def claim_request(self, name, limit):
        if not limit:
            return True
        now = self.clock().timestamp()
        with self.sessions.begin() as db:
            if db.get_bind().dialect.name == "sqlite":
                db.connection().exec_driver_sql("BEGIN IMMEDIATE")
            row = db.get(RuntimeWindow, name)
            active = [stamp for stamp in row.timestamps if stamp > now - 60] if row else []
            if len(active) >= limit:
                return False
            db.merge(RuntimeWindow(provider=name, timestamps=[*active, now]))
            return True

    async def wait(self, provider, model, cancel_event, context):
        name = provider.provider_name.casefold()
        start = time.monotonic()
        settings = self.policy(name)
        deadline = start + settings.wait_seconds
        while True:
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Resource admission timed out. No inference started.")
            settings = self.policy(name)
            verdict = await asyncio.wait_for(self.assess(provider, model, settings, context), remaining)
            self.assessments[name] = dict(verdict, model_id=model, observed_at=self.clock().isoformat())
            states = self.manager.model_runtime_states()
            busy = sum(row["active_calls"] for row in states if row["provider"] == name)
            if busy < verdict["capacity"]:
                if self.claim_request(name, settings.requests_per_minute):
                    return
                self.assessments[name].update(capacity=0, eligible=False, reasons=["Request quota reached."])
            await asyncio.sleep(min(1, remaining))

    def note_finished(self, key, state="idle"):
        with self.sessions.begin() as db:
            db.merge(ModelActivity(provider=key[0], model=key[1], state=state,
                                   finished_at=self.clock().isoformat()))

    def status(self):
        with self.sessions() as db:
            activities = db.scalars(select(ModelActivity).order_by(ModelActivity.finished_at.desc()).limit(256))
            return {"policies": {row.provider: row.settings for row in db.scalars(select(RuntimePolicy))},
                    "assessments": dict(self.assessments), "local_limit": 1,
                    "activity": [{"provider": row.provider, "model": row.model, "state": row.state,
                                  "observed_at": row.finished_at} for row in activities]}

    def idle(self, key, model_id):
        with self.sessions() as db:
            policy = db.get(RuntimePolicy, key[0])
            activity = db.get(ModelActivity, key)
            if not policy or not activity or activity.state != "idle":
                return False
            limits = RuntimeLimits.model_validate(policy.settings)
            if model_id not in limits.dedicated_models or not limits.idle_seconds:
                return False
            since = max(datetime.fromisoformat(activity.finished_at), datetime.fromisoformat(policy.updated_at))
            return (self.clock() - since).total_seconds() >= limits.idle_seconds

    async def sweep(self):
        if self.unload_disabled or self.manager.model_runtime_states() or self.jobs.active_payloads():
            return []
        with self.sessions() as db:
            targets = [(row.provider, mid) for row in db.scalars(select(RuntimePolicy))
                       for mid in row.settings.get("dedicated_models", [])]
        actions = []
        for name, mid in targets:
            key = self.manager._model_call_key(name, mid)
            model = self.registry.get(mid)
            adapter = self.manager.get_provider(name)
            if (not model or model.provider.casefold() != name or not adapter
                    or adapter.execution_scope != "local" or not self.idle(key, mid)):
                continue
            report = await asyncio.wait_for(self.manager.provider_report(name, "resources"), 5)
            matches = [item for item in report["report"].get("models", [])
                       if isinstance(item, dict) and any(
                           isinstance(item.get(field), str) and self.manager._model_call_key(name, item[field]) == key
                           for field in ("name", "model"))]
            if len(matches) != 1:
                if not matches:
                    self.note_finished(key, "not_resident")
                continue
            if matches[0].get("active_calls", 0) != 0 or matches[0].get("busy"):
                continue
            result = await self.manager.unload_model(name, mid, idle_only=True)
            if result["result"].get("state") == "unloaded":
                actions.append({"provider": name, "model_id": mid, "change_type": "model_unloaded",
                                "previous_value": "idle", "new_value": "unloaded",
                                "description": "Dedicated model reached its approved idle timeout."})
        return actions

    async def maintain(self, monitor, audit):
        while True:
            await asyncio.sleep(60)
            try:
                await asyncio.to_thread(monitor.snapshot)
                actions = await self.sweep()
                if actions:
                    audit.save_many(actions)
            except Exception:
                logger.warning("Runtime maintenance unavailable. Idle management will retry on the next sample.")
