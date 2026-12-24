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
