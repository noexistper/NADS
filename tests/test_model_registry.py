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


def test_registry_quarantines_cross_provider_identity_collisions_atomically():
    import pytest

    registry = ModelRegistry()
    first = create_model("collision", "runtime-a")
    existing = create_model("stable", "runtime-a")
    registry.register(existing)
    with pytest.raises(ValueError, match="different provider"):
        registry.register(create_model("stable", "runtime-b"))
    assert registry.get("stable") is existing

    with pytest.raises(ValueError, match="Conflicting deployment identities"):
        registry.register_many([first, create_model("collision", "runtime-b")])
    assert registry.get("collision") is None
    assert registry.get("stable") is existing


def test_runtime_inventory_metadata_does_not_assume_unknown_completeness():
    from app.providers.base import BaseProvider
    from app.providers.provider_manager import ProviderManager

    class FutureProvider(BaseProvider):
        provider_name = "unseen-runtime"
        execution_scope = "private-network"
        inventory_kind = "trajectory"

        async def is_available(self):
            return False

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": prompt}

    manager = ProviderManager()
    adapter = FutureProvider()
    manager.register(adapter)
    assert manager.inventory_sources() == {"unseen-runtime": ("trajectory", False)}
    adapter.complete_inventory = True
    assert manager.inventory_sources() == {"unseen-runtime": ("trajectory", True)}


def test_unclassified_remote_provider_keeps_inventory_type_unknown():
    from app.providers.base import BaseProvider
    from app.providers.provider_manager import ProviderManager

    class FutureNetwork(BaseProvider):
        provider_name = "unclassified-net"
        execution_scope = "remote-private"

        async def is_available(self):
            return True

        async def discover_models(self):
            return []

        async def generate(self, model, prompt, **kwargs):
            return {"response": prompt}

    manager = ProviderManager()
    manager.register(FutureNetwork())
    assert manager.inventory_sources()["unclassified-net"] == ("unknown", False)
