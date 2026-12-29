import asyncio
from importlib import import_module
import pytest

provider_manager_module = import_module("app.providers.provider_manager")
from app.providers.provider_manager import ProviderManager, ProviderRateLimitExceeded
from app.providers.base import BaseProvider
from app.intelligence.model_registry import model_registry
from app.schemas.execution import ExecutionResult
from app.schemas.model import ModelCapabilities, ModelRecord, ModelStatus
from app.security.api_key import principal_scope
from app.database.connection import Base
from app.database.execution_history_repository import ExecutionHistoryRepository
from app.database.models.execution_history import ExecutionHistory
from app.database.models.execution_metering import ExecutionMetering
from app.schemas.execution import ExecutionUsage
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


REAL_MINIMAL_USAGE_RECORDER = ProviderManager._record_minimal_usage


class MockProvider:
    def __init__(self, provider_name, result):
        self.provider_name = provider_name
        self.result = result
        self.execution_scope = "local" if provider_name == "ollama" else "external"

    async def is_available(self):
        return True

    async def discover_models(self):
        return []

    async def generate(self, model, prompt, **kwargs):
        return self.result


def test_provider_registry_requires_explicit_collision_replacement():
    manager = ProviderManager()
    first = MockProvider("private-shared-wire", {"response": "first"})
    second = MockProvider("PRIVATE-SHARED-WIRE", {"response": "second"})

    manager.register(first)
    manager.register(first)
    assert manager.get_provider("private-shared-wire") is first
    with pytest.raises(ValueError, match="replace=True"):
        manager.register(second)
    assert manager.get_provider("private-shared-wire") is first

    manager.register(second, replace=True)
    assert manager.get_provider("private-shared-wire") is second


def run_generation(manager, provider_name, model, authorized=None):
    if authorized is None:
        authorized = provider_name != "ollama"
    return asyncio.run(
        manager.generate(
            provider_name=provider_name,
            model=model,
            prompt="Say hello",
            paid_execution_authorized=authorized,
        )
    )


def test_ollama_response_is_normalized_and_history_is_recorded(monkeypatch):
    manager = ProviderManager()
    manager.register(
        MockProvider(
            "ollama",
            {
                "model": "qwen3.5:9b",
                "response": "Hello from Ollama",
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 8,
                "eval_count": 3,
                "total_duration": 1200000,
                "load_duration": 100000,
                "prompt_eval_duration": 200000,
                "eval_duration": 900000,
            },
        )
    )
    recorded = []
    monkeypatch.setattr(
        manager,
        "_record_execution",
        lambda result, prompt: recorded.append((result, prompt)),
    )

    result = run_generation(manager, "ollama", "qwen3.5:9b")

    assert result.success is True
    assert result.response == "Hello from Ollama"
    assert result.model_id == "qwen3.5:9b"
    assert result.usage.prompt_tokens == 8
    assert result.usage.completion_tokens == 3
    assert result.usage.total_tokens == 11
    assert result.finish_reason == "stop"
    assert result.execution_time_ms is not None
    assert result.execution_time_ms >= 0
    assert result.metadata["total_duration_ns"] == 1200000
    assert result.metadata["load_duration_ns"] == 100000
    assert recorded == [(result, "Say hello")]


def test_provider_manager_registers_and_executes_unlisted_adapter_identity():
    manager = ProviderManager()
    manager.register(
        MockProvider(
            "private-lab-protocol",
            {"model": "foundation-r17", "response": "synthetic result"},
        )
    )

    result = run_generation(manager, "private-lab-protocol", "foundation-r17")

    assert manager.get_provider("private-lab-protocol") is not None
    assert result.success is True
    assert result.provider == "private-lab-protocol"
    assert result.model_id == "foundation-r17"
    assert result.response == "synthetic result"


def test_local_provider_calls_are_single_flight_and_queued_state_is_observable():
    manager = ProviderManager()

    class SlowLocalProvider(MockProvider):
        def __init__(self):
            super().__init__("ollama", {"response": "ok"})
            self.entered = asyncio.Event()
            self.release = asyncio.Event()
            self.active = 0
            self.maximum_active = 0

        async def generate(self, model, prompt, **kwargs):
            self.active += 1
            self.maximum_active = max(self.maximum_active, self.active)
            if prompt == "first":
                self.entered.set()
                await self.release.wait()
            else:
                await asyncio.sleep(0)
            self.active -= 1
            return {"response": prompt}

    provider = SlowLocalProvider()
    manager.register(provider)

    async def exercise():
        first = asyncio.create_task(manager.generate(
            "ollama", "unknown-local-model", "first", record_history=False,
        ))
        await provider.entered.wait()
        second = asyncio.create_task(manager.generate(
            "ollama", "unknown-local-model", "second", record_history=False,
        ))
        await asyncio.sleep(0)
        state = manager.model_runtime_states()[0]
        assert state["active_calls"] == 1
        assert state["queued_calls"] == 1
        assert state["state"] == "working"
        provider.release.set()
        results = await asyncio.gather(first, second)
        return results

    results = asyncio.run(exercise())
    assert all(result.success for result in results)
    assert provider.maximum_active == 1
    assert manager.model_runtime_states() == []


def test_cancelling_queued_local_stream_releases_admission_slot():
    manager = ProviderManager()

    class LocalStreamProvider(BaseProvider):
        provider_name = "ollama"
        execution_scope = "local"
        supports_streaming = True

        def __init__(self):
            self.entered = asyncio.Event()
            self.release = asyncio.Event()

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            self.entered.set()
            await self.release.wait()
            return {"response": "done"}

        async def stream_generate(self, model, prompt, **kwargs):
            yield {"type": "delta", "text": "stream"}
            yield {"type": "completed", "usage": {}}

    provider = LocalStreamProvider()
    manager.register(provider)

    async def exercise():
        first = asyncio.create_task(manager.generate(
            "ollama", "local-model", "first", record_history=False,
        ))
        await provider.entered.wait()
        stream = manager.stream_generate(
            "ollama", "local-model", "second", record_history=False,
        )
        started = await anext(stream)
        pending = asyncio.create_task(anext(stream))
        await asyncio.sleep(0)
        assert manager.model_runtime_states()[0]["queued_calls"] == 1
        await manager.cancel_stream(started["execution_id"])
        with pytest.raises(asyncio.CancelledError):
            await pending
        provider.release.set()
        await first
        follow_up = await manager.generate(
            "ollama", "local-model", "third", record_history=False,
        )
        return follow_up

    result = asyncio.run(exercise())
    assert result.success
    assert manager.model_runtime_states() == []


def test_provider_health_separates_authentication_discovery_and_connectivity():
    manager = ProviderManager()

    class ConfiguredProvider(MockProvider):
        def authentication_status(self):
            return "configured"

        def availability_scope(self):
            return "provider_endpoint_probe"

    manager.register(ConfiguredProvider("private-lab-protocol", {}))
    status = asyncio.run(manager.check_provider("private-lab-protocol"))
    asyncio.run(manager.discover_from_provider("private-lab-protocol"))
    status_after_discovery = asyncio.run(manager.check_provider("private-lab-protocol"))

    assert status["authentication_status"] == "configured"
    assert status["connectivity"]["state"] == "available"
    assert status["execution_readiness"] == "provider_available_model_not_tested"
    assert status["discovery"]["state"] == "not_run"
    assert status_after_discovery["discovery"]["state"] == "succeeded"
    assert status_after_discovery["discovery"]["model_count"] == 0


def test_adapter_contract_exposes_unlisted_protocol_operations_without_secrets():
    class SyntheticAdapter(BaseProvider):
        provider_name = "private-protocol"
        provider_protocol = "lab-wire-v3"
        adapter_operations = ("trajectory_forecasting",)
        operation_capability_requirements = {
            "generation": None, "trajectory_forecasting": "terrain_forecasting",
            "embeddings": "vector_encoding_v2",
        }
        supports_streaming = True
        supports_cancellation = True

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": "synthetic"}

        async def embed(self, model, inputs, **kwargs):
            return {"embeddings": [[1.0]]}

        async def cancel_execution(self, execution_id):
            return True

        async def stream_generate(self, model, prompt, **kwargs):
            yield {"delta": "synthetic"}

        async def execute_operation(self, model, operation, input_payload, **kwargs):
            return {"output": {"trajectory": [input_payload["x"], input_payload["x"] + 1]}}

    adapter = SyntheticAdapter()
    contract = adapter.adapter_contract()

    assert contract["protocol"] == "lab-wire-v3"
    assert contract["operations"] == [
        "cancel_execution", "embeddings", "generation", "stream_generate", "trajectory_forecasting",
    ]
    assert contract["streaming"] is True
    assert contract["cancellation"] is True
    assert contract["operation_capability_requirements"] == {
        "generation": None, "trajectory_forecasting": "terrain_forecasting",
        "embeddings": "vector_encoding_v2",
    }
    assert contract["generic_operations"] == ["trajectory_forecasting"]
    assert contract["contract_warnings"] == []
    assert "api_key" not in contract
    assert "token" not in contract


def test_undeployable_open_operation_is_not_advertised_by_adapter_contract():
    class DeclarationOnly(BaseProvider):
        provider_name = "private-declaration-only"
        provider_protocol = "future-wire-v9"
        adapter_operations = ("hazard_projection_v9",)

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": "unused"}

    contract = DeclarationOnly().adapter_contract()
    assert "hazard_projection_v9" not in contract["operations"]
    assert contract["generic_operations"] == []
    assert "execute_operation is not implemented" in contract["contract_warnings"][0]


def test_provider_manager_runs_declared_generic_operation_through_gates(monkeypatch):
    class OperationProvider(BaseProvider):
        provider_name = "private-terrain-gateway-r37"
        provider_protocol = "terrain-wire-r37"
        adapter_operations = ("terrain_forecasting",)
        operation_capability_requirements = {"generation": None, "terrain_forecasting": "terrain_forecasting"}

        def __init__(self):
            self.operation_calls = []

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": "unused"}

        async def execute_operation(self, model, operation, input_payload, **kwargs):
            self.operation_calls.append(operation)
            return {
                "output": {"route": [input_payload["start"], "ridge", "shelter"]},
                "usage": {"input_tokens": 17, "output_tokens": 6},
                "provider_metadata": {"request_id": "route-17", "api_key": "hidden"},
            }

    provider = OperationProvider()
    model = ModelRecord(
        model_id="private-terrain-gateway-r37:model-a", name="Private Route Model",
        provider=provider.provider_name, provider_type="private-runtime",
        status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(terrain_forecasting=True),
        capability_evidence={"terrain_forecasting": "verified"},
    )
    previous = model_registry.get(model.model_id)
    model_registry.register(model)
    manager = ProviderManager()
    manager.register(provider)
    monkeypatch.setattr(manager, "authorize_scope", lambda *args: None)
    monkeypatch.setattr(manager, "_require_execution_authorization", lambda *args, **kwargs: None)
    monkeypatch.setattr(manager, "_require_paid_policy", lambda *args: None)
    async def allow_rate(*args):
        return None
    async def available(*args):
        return True
    async def begin(*args, **kwargs):
        return "fake-admission"
    monkeypatch.setattr(manager, "_admit_provider_rate_limit", allow_rate)
    monkeypatch.setattr(manager, "_probe_availability", available)
    monkeypatch.setattr(manager, "_begin_provider_call", begin)
    monkeypatch.setattr(manager, "_end_provider_call", lambda admission: None)
    monkeypatch.setattr(manager, "_reserve_paid_execution", lambda *args, **kwargs: None)
    monkeypatch.setattr(manager, "_settle_paid_execution", lambda *args: None)
    monkeypatch.setattr(manager, "_record_minimal_usage", lambda *args: None)
    monkeypatch.setattr(manager, "_record_execution", lambda *args, **kwargs: None)
    try:
        model_registry.register(ModelRecord(
            model_id=model.model_id, name=model.name, provider=provider.provider_name,
            provider_type="private-runtime", status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(terrain_forecasting=True),
            capability_evidence={"terrain_forecasting": "inferred"},
        ))
        with pytest.raises(ValueError, match="lacks current declared evidence"):
            asyncio.run(manager.execute_operation(
                provider_name=provider.provider_name, model=model.model_id,
                operation="terrain_forecasting", input_payload={"start": "lake"},
                record_history=False,
            ))
        assert provider.operation_calls == []
        from datetime import datetime, timedelta, timezone
        model_registry.register(ModelRecord(
            model_id=model.model_id, name=model.name, provider=provider.provider_name,
            provider_type="private-runtime", status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(terrain_forecasting=True),
            capability_evidence={"terrain_forecasting": "verified"},
            capability_evidence_details={"terrain_forecasting": {
                "source": "expired-review", "observed_at": datetime.now(timezone.utc) - timedelta(days=3),
                "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1),
            }},
        ))
        with pytest.raises(ValueError, match="lacks current declared evidence"):
            asyncio.run(manager.execute_operation(
                provider_name=provider.provider_name, model=model.model_id,
                operation="terrain_forecasting", input_payload={"start": "lake"},
                record_history=False,
            ))
        assert provider.operation_calls == []
        model_registry.register(model)
        result = asyncio.run(manager.execute_operation(
            provider_name=provider.provider_name, model=model.model_id,
            operation="terrain_forecasting", input_payload={"start": "lake"},
            record_history=False,
        ))
        rejected_output = asyncio.run(manager.execute_operation(
            provider_name=provider.provider_name, model=model.model_id,
            operation="terrain_forecasting", input_payload={"start": "lake"},
            output_schema={
                "type": "object", "required": ["verified"],
                "properties": {"verified": {"type": "boolean"}},
            }, record_history=False,
        ))
    finally:
        model_registry.remove(model.model_id)
        if previous is not None:
            model_registry.register(previous)

    assert result.success is True
    assert result.metadata["typed_output"] == {"route": ["lake", "ridge", "shelter"]}
    assert result.usage.prompt_tokens == 17
    assert result.usage.completion_tokens == 6
    assert result.metadata["provider_metadata"]["request_id"] == "route-17"
    assert result.metadata["provider_metadata"]["api_key"] == "[redacted]"
    assert rejected_output.success is False
    assert "missing required JSON Schema properties" in rejected_output.error
    assert provider.operation_calls == ["terrain_forecasting", "terrain_forecasting"]


def test_provider_manager_rejects_unsupported_generic_operation_before_adapter_calls(monkeypatch):
    class NoOperationProvider(BaseProvider):
        provider_name = "private-no-operation-r38"

        async def is_available(self):
            raise AssertionError("Unsupported operation must be rejected before availability probe.")

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": "unused"}

    manager = ProviderManager()
    manager.register(NoOperationProvider())
    with pytest.raises(ValueError, match="does not implement declared generic operation"):
        asyncio.run(manager.execute_operation(
            provider_name="private-no-operation-r38", model="private:model-r38",
            operation="unknown_future_operation", input_payload={"value": 1},
        ))


def test_adapter_contract_does_not_report_unimplemented_feature_claims():
    class IncompleteAdapter(BaseProvider):
        provider_name = "unknown-private-runtime"
        provider_protocol = "future-wire-v7"
        supports_streaming = True
        supports_cancellation = True
        supports_resource_reporting = True

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": "mock"}

    contract = IncompleteAdapter().adapter_contract()
    assert contract["streaming"] is False
    assert contract["cancellation"] is False
    assert contract["resource_reporting"] is False
    assert contract["contract_warnings"] == [
        "streaming was declared but stream_generate is not implemented",
        "cancellation was declared but cancel_execution is not implemented",
        "resource_reporting was declared but get_resource_report is not implemented",
    ]


def test_provider_manager_dispatches_normalized_stream_and_financial_result(monkeypatch):
    class StreamingAdapter(BaseProvider):
        provider_name = "private-stream-protocol"
        supports_streaming = True
        supports_cancellation = True

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": "unused"}

        async def stream_generate(self, model, prompt, **kwargs):
            yield {"type": "delta", "text": "hello "}
            yield {"type": "delta", "text": "world"}
            yield {
                "type": "completed",
                "usage": {"input_tokens": 4, "output_tokens": 2, "total_tokens": 6},
                "finish_reason": "stop",
                "provider_metadata": {"request_id": "private-run-1", "api_key": "secret-stream-key"},
                "cost_usd": 0.002,
            }

        async def cancel_execution(self, execution_id):
            return True

    manager = ProviderManager()
    manager.register(StreamingAdapter())
    history = []
    monkeypatch.setattr(manager, "_record_execution", lambda result, prompt: history.append(result))

    async def consume():
        return [event async for event in manager.stream_generate(
            "private-stream-protocol", "unknown-model-r42", "hello", paid_execution_authorized=True,
        )]

    events = asyncio.run(consume())
    assert [event["type"] for event in events] == ["started", "delta", "delta", "completed"]
    result = events[-1]["result"]
    assert result["response"] == "hello world"
    assert result["usage"] == {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6}
    assert result["finish_reason"] == "stop"
    assert result["metadata"]["cost"]["basis"] == "provider_reported"
    assert "secret-stream-key" not in str(result["metadata"])
    assert len(history) == 1 and history[0].response == "hello world"


def test_provider_manager_reports_only_observed_working_or_unloading_model_states():
    manager = ProviderManager()
    key = manager._begin_model_call("private-runtime", "private-runtime:custom-model-r41")
    assert manager.model_runtime_states() == [{
        "provider": "private-runtime", "model_id": "custom-model-r41", "state": "working",
        "active_calls": 1, "queued_calls": 0, "observed_by": "nads_provider_manager",
    }]
    manager._end_model_call(key)
    assert manager.model_runtime_states() == []


def test_stream_cancel_dispatches_to_active_adapter_and_cleans_up(monkeypatch):
    class StreamingAdapter(BaseProvider):
        provider_name = "private-cancellable"
        supports_streaming = True
        supports_cancellation = True

        def __init__(self):
            self.cancelled = []

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": "unused"}

        async def stream_generate(self, model, prompt, **kwargs):
            yield {"type": "delta", "text": "partial"}
            await asyncio.Event().wait()

        async def cancel_execution(self, execution_id):
            self.cancelled.append(execution_id)
            return True

    manager = ProviderManager()
    adapter = StreamingAdapter()
    manager.register(adapter)
    monkeypatch.setattr(manager, "_record_execution", lambda *args, **kwargs: None)

    async def cancel_active():
        iterator = manager.stream_generate(
            "private-cancellable", "model-x", "prompt", paid_execution_authorized=True,
        )
        started = await anext(iterator)
        delta = await anext(iterator)
        cancelled = await manager.cancel_stream(started["execution_id"])
        await iterator.aclose()
        inactive = await manager.cancel_stream(started["execution_id"])
        return started, delta, cancelled, inactive

    started, delta, cancelled, inactive = asyncio.run(cancel_active())
    assert delta["text"] == "partial"
    assert cancelled["state"] == "cancellation_requested"
    assert adapter.cancelled == [started["execution_id"]]
    assert inactive == {
        "execution_id": started["execution_id"], "state": "not_active",
    }


def test_stream_cancellation_works_without_provider_side_cancel_interface(monkeypatch):
    class StreamOnlyAdapter(BaseProvider):
        provider_name = "private-stream-only"
        execution_scope = "local"
        supports_streaming = True

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": "unused"}

        async def stream_generate(self, model, prompt, **kwargs):
            yield {"type": "delta", "text": "partial"}
            await asyncio.Event().wait()

    manager = ProviderManager()
    manager.register(StreamOnlyAdapter())
    monkeypatch.setattr(manager, "_record_execution", lambda *args, **kwargs: None)

    async def cancel_active():
        iterator = manager.stream_generate("private-stream-only", "model-x", "prompt")
        started = await anext(iterator)
        await anext(iterator)
        cancelled = await manager.cancel_stream(started["execution_id"])
        await iterator.aclose()
        return cancelled

    assert asyncio.run(cancel_active())["state"] == "cancellation_requested"


def test_provider_reports_are_capability_gated_and_redacted():
    class ReportingAdapter(BaseProvider):
        provider_name = "private-reporting"
        supports_usage_reporting = True
        supports_rate_limit_reporting = True

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": "unused"}

        async def get_usage_report(self):
            return {"total_tokens": 12, "api_key": "must-not-escape", "nested": {"password": "hidden"}}

        async def get_rate_limit_report(self):
            return {"remaining_requests": 7, "reset_after_seconds": 30}

    manager = ProviderManager()
    manager.register(ReportingAdapter())
    report = asyncio.run(manager.provider_report("private-reporting", "usage"))
    unsupported = asyncio.run(manager.provider_report("private-reporting", "pricing"))
    limits = asyncio.run(manager.provider_report("private-reporting", "rate_limits"))
    assert report["report"] == {
        "total_tokens": 12, "api_key": "[redacted]", "nested": {"password": "[redacted]"},
    }
    assert unsupported["state"] == "unsupported"
    assert limits["report"] == {"remaining_requests": 7, "reset_after_seconds": 30}


def test_all_declared_provider_report_families_dispatch_through_generic_contract():
    class CompleteReportingAdapter(BaseProvider):
        provider_name = "unseen-reporting-protocol-r62"
        provider_protocol = "generic-report-wire-r62"
        supports_resource_reporting = True
        supports_usage_reporting = True
        supports_pricing_reporting = True
        supports_rate_limit_reporting = True

        async def is_available(self): return True
        async def discover_models(self): return []
        async def generate(self, model, prompt, **kwargs): return {"response": "unused"}
        async def get_resource_report(self):
            return {"capacity": {"free_units": 7}, "credential": "private-resource-secret"}
        async def get_usage_report(self):
            return {"total_tokens": 19, "credential": "private-usage-secret"}
        async def get_pricing_report(self):
            return {"currency": "USD", "input_per_million": 1.25, "credential": "private-price-secret"}
        async def get_rate_limit_report(self):
            return {"remaining_requests": 5, "reset_after_seconds": 12,
                    "credential": "private-quota-secret"}

    manager = ProviderManager()
    adapter = CompleteReportingAdapter()
    manager.register(adapter)
    contract = adapter.adapter_contract()
    assert all(contract[field] for field in (
        "resource_reporting", "usage_reporting", "pricing_reporting", "rate_limit_reporting",
    ))
    reports = {
        report_type: asyncio.run(manager.provider_report(adapter.provider_name, report_type))
        for report_type in ("resources", "usage", "pricing", "rate_limits")
    }
    assert all(result["state"] == "reported" for result in reports.values())
    assert reports["resources"]["report"]["capacity"] == {"free_units": 7}
    assert reports["usage"]["report"]["total_tokens"] == 19
    assert reports["pricing"]["report"]["input_per_million"] == 1.25
    assert reports["rate_limits"]["report"]["remaining_requests"] == 5
    assert all(
        result["report"]["credential"] == "[redacted]"
        for result in reports.values()
    )


def test_model_unload_is_blocked_while_same_model_has_active_execution():
    started = asyncio.Event()
    finish = asyncio.Event()
    unload_calls = []

    class LifecycleProvider(BaseProvider):
        provider_name = "ollama"
        execution_scope = "local"
        supports_model_unloading = True

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            started.set()
            await finish.wait()
            return {"response": "finished"}

        async def unload_model(self, model):
            unload_calls.append(model)
            return {"state": "unloaded", "model": model}

    manager = ProviderManager()
    manager.register(LifecycleProvider())

    async def scenario():
        active = asyncio.create_task(manager.generate(
            provider_name="ollama", model="ollama:private-model", prompt="work", record_history=False,
        ))
        await started.wait()
        with pytest.raises(ValueError, match="active execution"):
            await manager.unload_model("ollama", "private-model")
        assert unload_calls == []
        finish.set()
        assert (await active).success is True
        return await manager.unload_model("ollama", "private-model")

    result = asyncio.run(scenario())
    assert result["result"]["state"] == "unloaded"
    assert unload_calls == ["private-model"]


def test_idle_unload_requires_idle_lease_and_records_residency_transition():
    unload_calls = []
    finished_states = []

    class LifecycleProvider(BaseProvider):
        provider_name = "private-runtime-r81"
        execution_scope = "external"
        supports_model_unloading = True

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": prompt}

        async def unload_model(self, model):
            unload_calls.append(model)
            return {"state": "unloaded", "model": model}

    class RuntimeControl:
        unload_disabled = False

        def __init__(self):
            self.is_idle = False
            self.payloads = []
            self.jobs = self

        def active_payloads(self):
            return self.payloads

        def idle(self, key, model):
            return self.is_idle

        def note_finished(self, key, state):
            finished_states.append((key, state))

    manager = ProviderManager()
    provider = LifecycleProvider()
    manager.register(provider)
    control = RuntimeControl()
    manager.runtime_control = control

    async def scenario():
        control.payloads = [{"model_id": "busy-model"}]
        busy = await manager.unload_model(provider.provider_name, "resident-model", idle_only=True)
        control.payloads = []
        not_idle = await manager.unload_model(provider.provider_name, "resident-model", idle_only=True)
        control.is_idle = True
        unloaded = await manager.unload_model(provider.provider_name, "resident-model", idle_only=True)
        return busy, not_idle, unloaded

    busy, not_idle, unloaded = asyncio.run(scenario())
    assert busy["result"]["state"] == "skipped"
    assert not_idle["result"]["state"] == "skipped"
    assert unloaded["result"]["state"] == "unloaded"
    assert unload_calls == ["resident-model"]
    assert finished_states == [(manager._model_call_key(provider.provider_name, "resident-model"), "unloaded")]


@pytest.mark.parametrize(
    "report, message",
    [
        ({"remaining_requests": 0, "reset_after_seconds": 15}, "exhausted"),
        ({"state": "unknown"}, "unknown"),
    ],
)
def test_reported_provider_rate_limit_blocks_execution_before_dispatch(report, message):
    class LimitedProvider(BaseProvider):
        provider_name = "private-limited-provider"
        execution_scope = "local"
        supports_rate_limit_reporting = True

        def __init__(self):
            self.generation_calls = 0

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            self.generation_calls += 1
            return {"response": "must not run"}

        async def get_rate_limit_report(self):
            return report

    manager = ProviderManager()
    provider = LimitedProvider()
    manager.register(provider)

    with pytest.raises(ProviderRateLimitExceeded, match=message):
        asyncio.run(manager.generate(
            provider_name=provider.provider_name, model="private-model-z9", prompt="hello",
        ))
    assert provider.generation_calls == 0


def test_provider_rate_limit_reservation_serializes_requests_and_rechecks_before_dispatch(monkeypatch):
    class QuotaProvider(BaseProvider):
        provider_name = "unknown-quota-protocol-r23"
        execution_scope = "external"
        supports_rate_limit_reporting = True

        def __init__(self):
            self.remaining = 1
            self.report_calls = 0

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": prompt}

        async def get_rate_limit_report(self):
            self.report_calls += 1
            return {"remaining_requests": self.remaining}

    monkeypatch.setattr(
        provider_manager_module.model_selection_policy_repository,
        "permission_reason", lambda **kwargs: None,
    )
    manager = ProviderManager()
    provider = QuotaProvider()
    manager.register(provider)
    active = 0
    peak = 0

    async def invoke():
        nonlocal active, peak
        try:
            admission = await manager._begin_provider_call(
                provider, provider.provider_name, "unknown-model-73", operation="generation",
            )
        except ProviderRateLimitExceeded as error:
            return error
        try:
            active += 1
            peak = max(peak, active)
            provider.remaining = 0
            await asyncio.sleep(0.01)
            return "admitted"
        finally:
            active -= 1
            manager._end_provider_call(admission)

    async def run():
        return await asyncio.gather(invoke(), invoke())

    outcomes = asyncio.run(run())
    assert outcomes.count("admitted") == 1
    assert sum(isinstance(item, ProviderRateLimitExceeded) for item in outcomes) == 1
    assert peak == 1
    assert provider.report_calls == 2


def test_stream_metadata_and_errors_do_not_echo_provider_secrets(monkeypatch):
    class FailingStream(BaseProvider):
        provider_name = "private-failing-stream"
        execution_scope = "local"
        supports_streaming = True

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": "unused"}

        async def stream_generate(self, model, prompt, **kwargs):
            yield {"type": "delta", "text": "partial"}
            raise RuntimeError("api_key=secret-value")

    manager = ProviderManager()
    manager.register(FailingStream())
    history = []
    monkeypatch.setattr(manager, "_record_execution", lambda result, prompt: history.append(result))

    async def consume():
        return [event async for event in manager.stream_generate(
            "private-failing-stream", "unknown-model", "mock prompt",
        )]

    events = asyncio.run(consume())
    assert events[-1]["type"] == "failed"
    assert "secret-value" not in events[-1]["error"]
    assert "secret-value" not in history[-1].error


def test_external_provider_is_blocked_without_explicit_authorization():
    manager = ProviderManager()
    provider = MockProvider("private-gateway", {"response": "must not run"})
    calls = []
    authorization_history = []
    manager._record_execution = lambda result, prompt: authorization_history.append((result, prompt))

    async def available():
        calls.append("availability")
        return True

    provider.is_available = available
    manager.register(provider)

    try:
        run_generation(manager, "private-gateway", "private-model", authorized=False)
    except Exception as error:
        assert "explicit per-request" in str(error)
    else:
        raise AssertionError("External provider ran without authorization.")

    assert calls == []
    assert len(authorization_history) == 1
    denied, prompt = authorization_history[0]
    assert denied.success is False
    assert denied.metadata["authorization"]["approved"] is False
    assert prompt.startswith("[authorization denied]")


def test_explicit_authorization_is_preserved_in_external_execution_history():
    manager = ProviderManager()
    manager.register(MockProvider("private-gateway", {"response": "authorized result"}))
    history = []
    manager._record_execution = lambda result, prompt: history.append(result)

    result = run_generation(manager, "private-gateway", "private-model", authorized=True)

    assert result.success is True
    assert result.metadata["paid_execution_authorized"] is True
    assert history[0].metadata["paid_execution_authorized"] is True


def test_external_execution_uses_registered_rates_for_persistent_cost_metadata():
    model_id = "private-gateway:pricing-fixture"
    model_registry.register(ModelRecord(
        model_id=model_id,
        name="Pricing Fixture",
        provider="private-gateway",
        provider_type="private-gateway",
        status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(),
        cost_per_million_input_tokens=2.0,
        cost_per_million_output_tokens=4.0,
    ))
    manager = ProviderManager()
    manager.register(MockProvider("private-gateway", {
        "response": "result",
        "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
    }))
    manager._record_execution = lambda *args, **kwargs: None

    result = asyncio.run(manager.generate(
        provider_name="private-gateway",
        model=model_id,
        prompt="estimate this call",
        paid_execution_authorized=True,
    ))

    assert result.metadata["cost"]["basis"] == "pricing_estimate"
    assert result.metadata["cost"]["amount"] == 0.004
    assert result.metadata["authorization"]["approved"] is True


def test_openai_response_is_normalized_without_losing_provider_metadata(
    monkeypatch,
):
    manager = ProviderManager()
    manager.register(
        MockProvider(
            "openai",
            {
                "provider": "openai",
                "model": "gpt-example",
                "response_id": "resp_123",
                "output": "Hello from OpenAI",
                "usage": {
                    "input_tokens": 12,
                    "output_tokens": 5,
                    "total_tokens": 17,
                    "input_tokens_details": {"cached_tokens": 2},
                },
                "raw_response": {
                    "id": "resp_123",
                    "status": "completed",
                },
            },
        )
    )
    monkeypatch.setattr(
        manager,
        "_record_execution",
        lambda *args, **kwargs: None,
    )

    result = run_generation(manager, "openai", "gpt-example")

    assert result.success is True
    assert result.response == "Hello from OpenAI"
    assert result.model_id == "gpt-example"
    assert result.usage.prompt_tokens == 12
    assert result.usage.completion_tokens == 5
    assert result.usage.total_tokens == 17
    assert result.finish_reason == "stop"
    assert result.execution_time_ms is not None
    assert result.execution_time_ms >= 0
    assert result.metadata["provider_metadata"]["provider"] == "openai"
    assert result.metadata["provider_metadata"]["response_id"] == "resp_123"
    assert result.metadata["provider_metadata"]["id"] == "resp_123"
    assert result.metadata["provider_metadata"]["status"] == "completed"
    assert result.metadata["provider_metadata"]["usage_details"] == {
        "input_tokens_details": {"cached_tokens": 2}
    }


def test_total_usage_is_derived_when_provider_omits_it(monkeypatch):
    manager = ProviderManager()
    manager.register(
        MockProvider(
            "openai",
            {
                "model": "gpt-example",
                "output": "Done",
                "usage": {
                    "input_tokens": 4,
                    "output_tokens": 6,
                },
            },
        )
    )
    monkeypatch.setattr(
        manager,
        "_record_execution",
        lambda *args, **kwargs: None,
    )

    result = run_generation(manager, "openai", "gpt-example")

    assert result.usage.prompt_tokens == 4
    assert result.usage.completion_tokens == 6
    assert result.usage.total_tokens == 10


def test_record_history_false_skips_automatic_history(monkeypatch):
    manager = ProviderManager()
    manager.register(
        MockProvider(
            "ollama",
            {"model": "test-model", "response": "Done", "done": True},
        )
    )
    recorded = []
    metered = []
    monkeypatch.setattr(
        manager,
        "_record_execution",
        lambda result, prompt: recorded.append((result, prompt)),
    )
    monkeypatch.setattr(
        manager, "_record_minimal_usage", lambda result, operation: metered.append((result, operation)),
    )

    result = asyncio.run(
        manager.generate(
            provider_name="ollama",
            model="test-model",
            prompt="Run without history",
            record_history=False,
        )
    )

    assert result.success is True
    assert recorded == []
    assert len(metered) == 1
    assert metered[0][0] is result
    assert metered[0][1] == "generation"


def test_minimal_metering_persists_accounting_without_content_history(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'content-free-metering.db').as_posix()}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(provider_manager_module, "SessionLocal", sessions)
    result = ExecutionResult(
        success=True, provider="synthetic-local", model_id="identity-not-in-core",
        response="This output must not be persisted by minimal metering.",
        usage=ExecutionUsage(prompt_tokens=11, completion_tokens=7, total_tokens=18),
        execution_time_ms=27.0,
        metadata={"project_id": "private-project", "cost": {"basis": "pricing_estimate", "amount": 0.0002}},
    )
    with principal_scope("credential_content_free_owner"):
        REAL_MINIMAL_USAGE_RECORDER(ProviderManager(), result, "generation")
    with sessions() as db:
        assert db.query(ExecutionHistory).count() == 0
        row = db.query(ExecutionMetering).one()
        assert row.principal_id == "credential_content_free_owner"
        assert row.project_id == "private-project"
        assert row.operation == "generation"
        assert (row.prompt_tokens, row.completion_tokens, row.total_tokens) == (11, 7, 18)
        assert row.cost_basis == "pricing_estimate"
        assert row.cost_amount_usd == pytest.approx(0.0002)
        assert not hasattr(row, "prompt") and not hasattr(row, "response")
        summary = ExecutionHistoryRepository(db).get_cost_summary(
            limit=10, principal_id="credential_content_free_owner",
        )
        assert summary["token_usage"]["total_tokens"] == 18
        assert summary["counts"]["pricing_estimate"] == 1
    engine.dispose()


def test_recorded_execution_history_captures_only_hashed_principal_identity(monkeypatch):
    captured = {}

    class FakeSession:
        def close(self):
            pass

        def rollback(self):
            pass

    class FakeRepository:
        def __init__(self, _session):
            pass

        def create(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(provider_manager_module, "SessionLocal", FakeSession)
    monkeypatch.setattr(
        provider_manager_module, "ExecutionHistoryRepository", FakeRepository,
    )
    manager = ProviderManager()

    with principal_scope("credential_" + "a" * 64):
        manager._record_execution(
            ExecutionResult(provider="private-provider", model_id="private-model", response="ok"),
            "private prompt",
        )

    assert captured["principal_id"] == "credential_" + "a" * 64
    assert "private prompt" == captured["prompt"]
    assert "credential_" + "a" * 64 != "private bearer secret"
