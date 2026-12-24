from app.intelligence.model_registry import ModelRegistry
from app.schemas.model import ModelRecord, ProviderType


def create_model(model_id, provider):
    return ModelRecord(
        model_id=model_id,
        name=model_id,
        provider=provider,
        provider_type=ProviderType.LOCAL,
    )


def test_registry_registers_lists_filters_and_removes_models():
    registry = ModelRegistry()
    first = create_model("ollama:first", "ollama")
    second = create_model("test:second", "test")

    assert registry.register(first) is first
    assert registry.register_many([second]) == [second]
    assert registry.get("ollama:first") is first
    assert registry.list_all() == [first, second]
    assert registry.list_by_provider("OLLAMA") == [first]
    assert registry.count() == 2
    assert registry.remove("ollama:first") is True
    assert registry.remove("ollama:first") is False
    assert registry.get("ollama:first") is None
