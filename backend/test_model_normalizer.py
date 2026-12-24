
from app.intelligence.model_normalizer import model_normalizer
from app.schemas.model import ProviderType


def test_openai_discovery_record_is_normalized_without_assuming_access():
    model = model_normalizer.normalize(
        {
            "model_id": "openai:gpt-example",
            "name": "gpt-example",
            "provider": "openai",
            "provider_type": "cloud",
            "status": "available",
            "capabilities": [],
            "tags": ["openai", "cloud"],
            "owned_by": "openai",
        },
        provider="openai",
        provider_type=ProviderType.CLOUD,
    )

    assert model.model_id == "openai:gpt-example"
    assert model.provider == "openai"
    assert model.provider_type is ProviderType.CLOUD
    assert model.status.value == "discovered"
    assert model.provider_metadata["owned_by"] == "openai"
    assert not any(model.capabilities.model_dump().values())


def test_openai_model_id_without_provider_prefix_is_normalized():
    model = model_normalizer.normalize(
        {"id": "gpt-example", "name": "GPT Example"},
        provider="openai",
        provider_type=ProviderType.CLOUD,
    )

    assert model.model_id == "openai:gpt-example"
    assert model.name == "GPT Example"
