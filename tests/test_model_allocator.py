import app.intelligence.model_allocator as allocator_module
from app.intelligence.model_registry import ModelRegistry
from app.schemas.model import (
    ModelCapabilities,
    ModelRecord,
    ModelStatus,
    ProviderType,
)


def test_allocator_rejects_inferred_only_capability(monkeypatch):
    registry = ModelRegistry()
    registry.register(
        ModelRecord(
            model_id="test:tagged-coder",
            name="Tagged Coder",
            provider="test",
            provider_type=ProviderType.LOCAL,
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(),
            tags=["coding"],
        )
    )
    monkeypatch.setattr(allocator_module, "model_registry", registry)

    result = allocator_module.ModelAllocator().allocate(
        required_capabilities=["coding"]
    )

    assert result["status"] == "no_suitable_model"
    assert result["candidate_count"] == 0
    assert result["rejected_models"][0]["missing_capabilities"] == [
        "coding"
    ]


def test_allocator_can_exclude_already_selected_models(monkeypatch):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(
            model_id="test:model-a",
            name="Model A",
            provider="test",
            provider_type=ProviderType.LOCAL,
            status=ModelStatus.AVAILABLE,
        ),
        ModelRecord(
            model_id="test:model-b",
            name="Model B",
            provider="test",
            provider_type=ProviderType.LOCAL,
            status=ModelStatus.AVAILABLE,
        ),
    ])
    monkeypatch.setattr(allocator_module, "model_registry", registry)
    allocator = allocator_module.ModelAllocator()

    first = allocator.allocate(required_capabilities=[])
    second = allocator.allocate(
        required_capabilities=[],
        excluded_model_ids=[first["selected_model"]["model_id"]],
    )

    assert first["selected_model"]["model_id"] != second["selected_model"][
        "model_id"
    ]


def test_allocator_honors_explicit_model_selection(monkeypatch):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(
            model_id="test:model-a",
            name="Model A",
            provider="test",
            provider_type=ProviderType.LOCAL,
            status=ModelStatus.AVAILABLE,
        ),
        ModelRecord(
            model_id="test:model-b",
            name="Model B",
            provider="test",
            provider_type=ProviderType.LOCAL,
            status=ModelStatus.AVAILABLE,
        ),
    ])
    monkeypatch.setattr(allocator_module, "model_registry", registry)

    result = allocator_module.ModelAllocator().allocate(
        required_capabilities=[],
        preferred_model_id="test:model-b",
    )

    assert result["status"] == "allocated"
    assert result["selection_mode"] == "manual"
    assert result["selected_model"]["model_id"] == "test:model-b"


def test_manual_selection_policy_never_auto_allocates_an_unpinned_model(monkeypatch):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(model_id="private:model-a", name="A", provider="private", provider_type=ProviderType.LOCAL,
                    status=ModelStatus.AVAILABLE),
        ModelRecord(model_id="private:model-b", name="B", provider="private", provider_type=ProviderType.LOCAL,
                    status=ModelStatus.AVAILABLE),
    ])

    class ManualPolicy:
        def get_policy(self, owner_id=None):
            return {"selection_mode": "manual", "pinned_model_ids": [], "excluded_model_ids": [],
                    "preferred_model_ids": [], "allowed_provider_names": [], "local_only": False}

    monkeypatch.setattr(allocator_module, "model_registry", registry)
    allocator = allocator_module.ModelAllocator(ManualPolicy(), availability=lambda provider: True)
    pending = allocator.allocate(required_capabilities=[], include_candidates=True)
    assert pending["status"] == "manual_selection_required"
    assert pending["selected_model"] is None
    assert {item["model_id"] for item in pending["candidates"]} == {"private:model-a", "private:model-b"}

    selected = allocator.allocate(required_capabilities=[], preferred_model_id="private:model-b")
    assert selected["status"] == "allocated"
    assert selected["selection_mode"] == "manual"
    assert selected["selected_model"]["model_id"] == "private:model-b"


def test_allocator_filters_by_adapter_execution_scope_for_unknown_provider_types(monkeypatch):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(model_id="private-local:model-a", name="Local", provider="private-local",
                    provider_type="future-local-runtime", status=ModelStatus.AVAILABLE),
        ModelRecord(model_id="private-cloud:model-b", name="Remote", provider="private-cloud",
                    provider_type="future-gateway", status=ModelStatus.AVAILABLE),
    ])

    class Adapter:
        def __init__(self, scope): self.execution_scope = scope

    monkeypatch.setattr(allocator_module, "model_registry", registry)
    monkeypatch.setattr(allocator_module.provider_manager, "get_provider", lambda name: {
        "private-local": Adapter("local"), "private-cloud": Adapter("external"),
    }.get(name))
    result = allocator_module.ModelAllocator(availability=lambda _: True).allocate(
        required_capabilities=[], execution_scope="local", require_execution_adapter=True,
    )
    assert result["selected_model"]["model_id"] == "private-local:model-a"
    assert any(item["model_id"] == "private-cloud:model-b" for item in result["rejected_models"])


def test_allocator_reports_missing_explicit_model(monkeypatch):
    monkeypatch.setattr(allocator_module, "model_registry", ModelRegistry())

    result = allocator_module.ModelAllocator().allocate(
        required_capabilities=[],
        preferred_model_id="test:missing",
    )

    assert result["status"] == "no_suitable_model"
    assert result["selection_mode"] == "manual"
    assert result["rejected_models"] == [{
        "model_id": "test:missing",
        "reason": "The requested model is not present in the active inventory.",
    }]


def test_allocator_selects_novel_capability_for_unknown_provider_type(monkeypatch):
    registry = ModelRegistry()
    registry.register(
        ModelRecord(
            model_id="lab-gateway:private-model-r17",
            name="Private Foundation R17",
            provider="lab-gateway",
            provider_type="remote-lab-runtime",
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(
                robotics_navigation=True,
                environment_prediction=True,
            ),
            capability_evidence={
                "robotics_navigation": "verified",
                "environment_prediction": "declared",
            },
        )
    )
    monkeypatch.setattr(allocator_module, "model_registry", registry)
    monkeypatch.setattr(
        allocator_module.provider_manager,
        "get_provider",
        lambda _provider: None,
    )

    discovered = allocator_module.ModelAllocator().allocate(
        required_capabilities=["robotics_navigation"],
        provider_type="remote-lab-runtime",
        include_candidates=True,
    )
    execution = allocator_module.ModelAllocator().allocate(
        required_capabilities=["robotics_navigation"],
        require_execution_adapter=True,
    )

    assert discovered["status"] == "allocated"
    assert discovered["selected_model"]["model_id"] == (
        "lab-gateway:private-model-r17"
    )
    assert discovered["selected_model"]["adapter_registered"] is False
    assert execution["status"] == "no_suitable_model"
    assert "no execution adapter" in execution["rejected_models"][0]["reason"]


def test_allocator_requires_adapter_operation_for_automatic_model_selection(monkeypatch):
    registry = ModelRegistry()
    registry.register(
        ModelRecord(
            model_id="lab-audio:private-asr-r17",
            name="Private ASR R17",
            provider="lab-audio",
            provider_type="private-runtime",
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(audio=True),
            capability_evidence={"audio": "verified"},
        )
    )

    class Adapter:
        def adapter_contract(self):
            return {"operations": ["audio_transcription"]}

    monkeypatch.setattr(allocator_module, "model_registry", registry)
    monkeypatch.setattr(
        allocator_module.provider_manager,
        "get_provider",
        lambda provider: Adapter() if provider == "lab-audio" else None,
    )
    allocator = allocator_module.ModelAllocator()

    supported = allocator.allocate(
        required_capabilities=["audio"],
        required_operation="audio_transcription",
        require_execution_adapter=True,
    )
    unsupported = allocator.allocate(
        required_capabilities=["audio"],
        required_operation="speech_generation",
        require_execution_adapter=True,
    )
    other_provider = allocator.allocate(
        required_capabilities=["audio"],
        provider_name="another-private-runtime",
    )

    assert supported["status"] == "allocated"
    assert supported["selected_model"]["provider"] == "lab-audio"
    assert unsupported["status"] == "no_suitable_model"
    assert unsupported["rejected_models"][0]["required_operation"] == "speech_generation"
    assert other_provider["status"] == "no_suitable_model"
    assert other_provider["rejected_models"][0]["reason"] == "Provider name does not match."


def test_allocator_accepts_actual_capability_benchmark_without_provider_claim(monkeypatch):
    registry = ModelRegistry()
    model = ModelRecord(
        model_id="local-runtime:measured-coder", name="Measured coder",
        provider="local-runtime", provider_type="local", status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(coding=False),
    )
    registry.register(model)
    monkeypatch.setattr(allocator_module, "model_registry", registry)

    class Benchmarks:
        def compare(self, model_ids, category, owner_id=None):
            assert model_ids == [model.model_id]
            assert category == "coding"
            return [{
                "model_id": model.model_id, "category": category, "benchmark_runs": 1,
                "average_score_percent": 100.0, "average_duration_ms": 250.0,
                "total_tests": 1, "passed_tests": 1,
            }]

    result = allocator_module.ModelAllocator(
        benchmarks=Benchmarks(), availability=lambda _provider: True,
    ).allocate(required_capabilities=["coding"], benchmark_category="coding")

    assert result["status"] == "allocated"
    assert result["selected_model"]["model_id"] == model.model_id
    assert result["selected_model"]["evaluation"]["task_suitability"]["coding"]["level"] == "measured_passed"
    assert any("passed measured coding execution evidence" in item
               for item in result["selected_model"]["reasons"])


def test_allocator_separates_role_ranking_from_required_capability_evidence(monkeypatch):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(model_id="local:strong-reasoner", name="Strong reasoner", provider="local",
                    provider_type=ProviderType.LOCAL, status=ModelStatus.AVAILABLE,
                    capabilities=ModelCapabilities(coding=False)),
        ModelRecord(model_id="local:fast-reasoner", name="Fast reasoner", provider="local",
                    provider_type=ProviderType.LOCAL, status=ModelStatus.AVAILABLE,
                    capabilities=ModelCapabilities(coding=False)),
    ])
    monkeypatch.setattr(allocator_module, "model_registry", registry)

    class Benchmarks:
        scores = {
            "local:strong-reasoner": {"coding": 100.0, "reasoning": 75.0},
            "local:fast-reasoner": {"coding": 100.0, "reasoning": 50.0},
        }

        def compare(self, model_ids, category, owner_id=None):
            return [{"model_id": model_id, "category": category, "benchmark_runs": 1,
                     "average_score_percent": self.scores[model_id].get(category, 0),
                     "average_duration_ms": 10 if model_id.endswith("fast-reasoner") else 20,
                     "total_tests": 1, "passed_tests": 1}
                    for model_id in model_ids if self.scores[model_id].get(category, 0) > 0]

    result = allocator_module.ModelAllocator(
        benchmarks=Benchmarks(), availability=lambda _provider: True,
    ).allocate(required_capabilities=["coding"], benchmark_category="reasoning")

    assert result["status"] == "allocated"
    assert result["selected_model"]["model_id"] == "local:strong-reasoner"
    assert any("passed measured coding execution evidence" in item
               for item in result["selected_model"]["reasons"])
    assert any("passed measured reasoning execution evidence" in item
               for item in result["selected_model"]["reasons"])


def test_allocator_ranks_by_scoped_benchmark_availability_cost_and_latency(monkeypatch):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(
            model_id="private-runtime:fast-budget",
            name="Fast budget model",
            provider="private-runtime",
            provider_type="remote-lab-runtime",
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(domain_prediction=True),
            capability_evidence={"domain_prediction": "verified"},
            cost_per_million_input_tokens=1,
            cost_per_million_output_tokens=1,
        ),
        ModelRecord(
            model_id="private-runtime:accurate",
            name="Accurate model",
            provider="private-runtime",
            provider_type="remote-lab-runtime",
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(domain_prediction=True),
            capability_evidence={"domain_prediction": "verified"},
            cost_per_million_input_tokens=4,
            cost_per_million_output_tokens=4,
        ),
        ModelRecord(
            model_id="private-runtime:unknown-price",
            name="Unknown price model",
            provider="private-runtime",
            provider_type="remote-lab-runtime",
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(domain_prediction=True),
            capability_evidence={"domain_prediction": "verified"},
        ),
        ModelRecord(
            model_id="private-runtime:offline",
            name="Cached offline model",
            provider="offline-runtime",
            provider_type="remote-lab-runtime",
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(domain_prediction=True),
            capability_evidence={"domain_prediction": "verified"},
        ),
    ])
    monkeypatch.setattr(allocator_module, "model_registry", registry)

    class Benchmarks:
        def compare(self, model_ids, category, owner_id=None):
            assert set(model_ids) == {
                "private-runtime:fast-budget", "private-runtime:accurate",
                "private-runtime:unknown-price",
            }
            assert category == "spatial-prediction-v2"
            return [
                {"model_id": "private-runtime:fast-budget", "benchmark_runs": 2,
                 "average_score_percent": 70, "average_duration_ms": 20},
                {"model_id": "private-runtime:accurate", "benchmark_runs": 1,
                 "average_score_percent": 95, "average_duration_ms": 80},
                {"model_id": "private-runtime:unknown-price", "benchmark_runs": 0,
                 "average_score_percent": None, "average_duration_ms": None},
                {"model_id": "private-runtime:offline", "benchmark_runs": 4,
                 "average_score_percent": 100, "average_duration_ms": 1},
            ]

    allocator = allocator_module.ModelAllocator(
        benchmarks=Benchmarks(),
        availability=lambda provider: provider != "offline-runtime",
    )
    result = allocator.allocate(
        required_capabilities=["domain_prediction"],
        benchmark_category="spatial-prediction-v2",
        include_candidates=True,
    )

    assert result["selected_model"]["model_id"] == "private-runtime:accurate"
    assert result["selected_model"]["ranking_evidence"] == {
        "benchmark": {
            "category": "spatial-prediction-v2", "benchmark_runs": 1,
            "average_score_percent": 95, "average_duration_ms": 80,
        },
        "recent_provider_available": True,
        "combined_price_per_million": 8,
    }
    assert result["candidate_count"] == 3
    assert result["rejected_models"][0]["model_id"] == "private-runtime:offline"
    assert any("unknown; it is not treated as free" in reason
               for candidate in result["candidates"] for reason in candidate["reasons"])


def test_allocator_rejects_invalid_benchmark_category(monkeypatch):
    monkeypatch.setattr(allocator_module, "model_registry", ModelRegistry())
    try:
        allocator_module.ModelAllocator().allocate([], benchmark_category=" ")
    except ValueError as error:
        assert "Benchmark category" in str(error)
    else:
        raise AssertionError("Blank benchmark categories must be rejected.")


def test_allocator_uses_benchmark_latency_after_equal_score_and_price(monkeypatch):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(
            model_id="edge:slow-private-r5", name="Slow private R5",
            provider="edge-runtime", provider_type="edge-lab", status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(trajectory_forecasting=True, reasoning=True),
            capability_evidence={"trajectory_forecasting": "verified", "reasoning": "verified"},
            cost_per_million_input_tokens=2, cost_per_million_output_tokens=3,
        ),
        ModelRecord(
            model_id="edge:fast-private-r9", name="Fast private R9",
            provider="edge-runtime", provider_type="edge-lab", status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(trajectory_forecasting=True),
            capability_evidence={"trajectory_forecasting": "verified"},
            cost_per_million_input_tokens=2, cost_per_million_output_tokens=3,
        ),
    ])
    monkeypatch.setattr(allocator_module, "model_registry", registry)

    class Benchmarks:
        def compare(self, model_ids, category, owner_id=None):
            return [
                {"model_id": "edge:slow-private-r5", "benchmark_runs": 2,
                 "average_score_percent": 82, "average_duration_ms": 140},
                {"model_id": "edge:fast-private-r9", "benchmark_runs": 2,
                 "average_score_percent": 82, "average_duration_ms": 35},
            ]

    result = allocator_module.ModelAllocator(
        benchmarks=Benchmarks(), availability=lambda _provider: True,
    ).allocate(
        required_capabilities=["trajectory_forecasting"],
        benchmark_category="trajectory-forecasting-v2",
    )

    assert result["selected_model"]["model_id"] == "edge:fast-private-r9"
    assert result["selected_model"]["ranking_evidence"]["benchmark"]["average_duration_ms"] == 35
