from app.intelligence.model_allocator import ModelAllocator
from app.intelligence.model_registry import ModelRegistry
from app.intelligence.model_resource_policy import LocalModelResourcePolicy
from app.schemas.model import ModelCapabilities, ModelMetadata, ModelRecord, ModelStatus, ProviderType


def record(model_id: str, parameter_size: str, size_bytes: int) -> ModelRecord:
    return ModelRecord(
        model_id=model_id, name=model_id, provider="ollama", provider_type=ProviderType.LOCAL,
        status=ModelStatus.AVAILABLE, capabilities=ModelCapabilities(coding=True),
        capability_evidence={"coding": "verified"},
        metadata=ModelMetadata(context_length=8192, parameter_size=parameter_size, quantization="Q4_K_M"),
        provider_metadata={"size_bytes": size_bytes},
    )


def test_resource_policy_estimates_quantized_weights_and_context_overhead():
    policy = LocalModelResourcePolicy(lambda: {})
    model = record("ollama:qwen:9b", "9B", 6_000_000_000)
    report = policy.evaluate(model, 4096, {"ram_available_mb": 8192, "cpu_percent": 10,
                                         "gpus": [{"free_mb": 2048}], "loaded_models": []})
    assert report["estimated_vram_mb"] == 6520
    assert report["eligible"] is False
    assert any("VRAM" in reason for reason in report["reasons"])


def test_allocator_prefers_smaller_resource_eligible_local_model(monkeypatch):
    import app.intelligence.model_allocator as module

    registry = ModelRegistry()
    registry.register_many([
        record("ollama:large", "9B", 6_000_000_000),
        record("ollama:small", "3B", 2_000_000_000),
    ])
    monkeypatch.setattr(module, "model_registry", registry)
    policy = LocalModelResourcePolicy(lambda: {
        "ram_available_mb": 8192, "cpu_percent": 20,
        "gpus": [{"free_mb": 4500}], "loaded_models": [],
    })
    result = ModelAllocator().allocate(
        required_capabilities=["coding"], provider_type="local", min_context_length=4096,
        resource_policy=policy,
    )
    assert result["status"] == "allocated"
    assert result["selected_model"]["model_id"] == "ollama:small"
    assert result["resource"]["gpu_available"] is True


def test_allocator_reuses_eligible_resident_model_before_loading_another(monkeypatch):
    import app.intelligence.model_allocator as module

    registry = ModelRegistry()
    registry.register_many([
        record("ollama:resident-small", "3B", 2_000_000_000),
        record("ollama:unloaded-tiny", "3B", 2_000_000_000),
    ])
    monkeypatch.setattr(module, "model_registry", registry)
    policy = LocalModelResourcePolicy(lambda: {
        "ram_available_mb": 8192, "cpu_percent": 20,
        "gpus": [{"free_mb": 7000}],
        "loaded_models": [{"name": "resident-small", "size": 2_000_000_000,
                           "size_vram": 1_900_000_000}],
    })
    result = ModelAllocator().allocate(
        required_capabilities=["coding"], provider_type="local", min_context_length=4096,
        resource_policy=policy,
    )
    assert result["selected_model"]["model_id"] == "ollama:resident-small"
    assert result["selected_model"]["resource"]["loaded"] is True


def test_allocator_reports_resource_block_without_choosing_over_budget_model(monkeypatch):
    import app.intelligence.model_allocator as module

    registry = ModelRegistry()
    registry.register(record("ollama:large", "9B", 6_000_000_000))
    monkeypatch.setattr(module, "model_registry", registry)
    policy = LocalModelResourcePolicy(lambda: {
        "ram_available_mb": 512, "cpu_percent": 98,
        "gpus": [{"free_mb": 800}], "loaded_models": [],
    })
    result = ModelAllocator().allocate(
        required_capabilities=["coding"], provider_type="local", min_context_length=4096,
        resource_policy=policy,
    )
    assert result["status"] == "no_suitable_model"
    assert result["resource_blocked"] is True
    assert result["selected_model"] is None


def test_cpu_only_model_admission_reserves_host_ram_for_model_weights():
    model = record("ollama:large", "9B", 6_000_000_000)
    report = LocalModelResourcePolicy(lambda: {}).evaluate(
        model, 4096, {"ram_available_mb": 5000, "cpu_percent": 10, "gpus": [], "loaded_models": []},
    )
    assert report["required_ram_mb"] > 6000
    assert report["eligible"] is False


def test_fully_gpu_resident_model_uses_live_ollama_memory_split_for_host_ram():
    model = record("ollama:qwen:9b", "9B", 6_500_000_000)
    report = LocalModelResourcePolicy(lambda: {}).evaluate(
        model, 4096, {
            "ram_available_mb": 1500, "cpu_percent": 20,
            "gpus": [{"free_mb": 1600}],
            "loaded_models": [{"name": "qwen:9b", "size": 5_600_000_000,
                               "size_vram": 5_600_000_000}],
        },
    )
    assert report["loaded"] is True
    assert report["host_model_estimate_mb"] == 0
    assert report["required_ram_mb"] == 1024
    assert report["eligible"] is True


def test_resident_ollama_context_is_not_charged_twice_during_admission(monkeypatch):
    monkeypatch.delenv("NADS_RESOURCE_GPU_RESERVE_MB", raising=False)
    model = record("ollama:qwen:9b", "9B", 5_500_000_000)
    state = {
        "ram_available_mb": 4096,
        "cpu_percent": 20,
        "gpus": [{"free_mb": 513}],
        "loaded_models": [{
            "name": "qwen:9b", "size": 5_500_000_000,
            "size_vram": 5_500_000_000, "context_length": 2048,
        }],
    }

    report = LocalModelResourcePolicy(lambda: {}).evaluate(model, 2048, state)

    assert report["loaded"] is True
    assert report["estimated_vram_mb"] == 0
    assert report["eligible"] is True


def test_resident_ollama_context_charges_only_requested_context_increase():
    model = record("ollama:qwen:9b", "9B", 5_500_000_000)
    state = {
        "ram_available_mb": 4096,
        "cpu_percent": 20,
        "gpus": [{"free_mb": 700}],
        "loaded_models": [{
            "name": "qwen:9b", "size": 5_500_000_000,
            "size_vram": 5_500_000_000, "context_length": 2048,
        }],
    }

    report = LocalModelResourcePolicy(lambda: {}).evaluate(model, 4096, state)

    assert report["estimated_vram_mb"] == 256
    assert report["eligible"] is False
    assert any("VRAM" in reason for reason in report["reasons"])


def test_partially_gpu_resident_model_keeps_cpu_weight_reserve():
    model = record("ollama:qwen:9b", "9B", 6_500_000_000)
    report = LocalModelResourcePolicy(lambda: {}).evaluate(
        model, 4096, {
            "ram_available_mb": 1500, "cpu_percent": 20,
            "gpus": [{"free_mb": 5000}],
            "loaded_models": [{"name": "qwen:9b", "size": 6_000_000_000,
                               "size_vram": 3_000_000_000}],
        },
    )
    assert report["host_model_estimate_mb"] > 3000
    assert report["eligible"] is False


def test_unloaded_model_admission_uses_discovered_runtime_layer_split(monkeypatch):
    monkeypatch.setenv("NADS_RESOURCE_GPU_RESERVE_MB", "512")
    model = record("ollama:qwen:9b", "9B", 6_500_000_000).model_copy(update={
        "provider_metadata": {
            "size_bytes": 6_500_000_000,
            "runtime_gpu_layers": 20,
            "runtime_total_layers": 32,
        },
    })

    report = LocalModelResourcePolicy(lambda: {}).evaluate(
        model, 4096, {
            "ram_available_mb": 4096, "cpu_percent": 20,
            "gpus": [{"free_mb": 5600}], "loaded_models": [],
        },
    )

    assert report["estimated_vram_mb"] == 4579
    assert report["host_model_estimate_mb"] > 1500
    assert report["eligible"] is True
