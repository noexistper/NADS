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
