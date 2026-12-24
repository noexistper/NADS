from app import main
from app.intelligence.model_registry import ModelRegistry
from app.schemas.model import (
    ModelRecord,
    ModelStatus,
    ProviderType,
)


def test_startup_hydrates_active_persisted_models(monkeypatch):
    model = ModelRecord(
        model_id="openai:gpt-example",
        name="GPT Example",
        provider="openai",
        provider_type=ProviderType.CLOUD,
        status=ModelStatus.DISCOVERED,
    )

    class FakeRepository:
        def load_active_models(self):
            return [model]

    registry = ModelRegistry()
    monkeypatch.setattr(main, "model_repository", FakeRepository())
    monkeypatch.setattr(main, "model_registry", registry)

    loaded = main.hydrate_model_registry()

    assert loaded == 1
    assert registry.get("openai:gpt-example") is model
