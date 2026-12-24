
from app.intelligence.model_normalizer import model_normalizer
from app.schemas.model import ProviderType


def test_structured_capabilities_are_declared():
    model = model_normalizer.normalize(
        {
            "id": "test-model",
            "capabilities": {
                "vision": True,
                "coding": True,
            },
        },
        provider="test",
        provider_type=ProviderType.CLOUD,
    )

    assert model.capabilities.vision is True
    assert model.capabilities.coding is True

    assert model.capability_evidence["vision"] == "declared"
    assert model.capability_evidence["coding"] == "declared"


def test_list_capabilities_are_declared():
    model = model_normalizer.normalize(
        {
            "id": "test-model",
            "capabilities": ["vision", "tool_calling"],
        },
        provider="test",
        provider_type=ProviderType.LOCAL,
    )

    assert model.capabilities.vision is True
    assert model.capabilities.tools is True

    assert model.capability_evidence["vision"] == "declared"
    assert model.capability_evidence["tools"] == "declared"


def test_huggingface_tasks_are_declared():
    model = model_normalizer.normalize(
        {
            "id": "test-model",
            "tasks": ["text-to-image", "automatic-speech-recognition"],
        },
        provider="huggingface",
        provider_type=ProviderType.HUGGINGFACE,
    )

    assert model.capabilities.image_generation is True
    assert model.capabilities.audio is True

    assert model.capability_evidence["image_generation"] == "declared"
    assert model.capability_evidence["audio"] == "declared"


def test_unknown_capabilities_remain_false():
    model = model_normalizer.normalize(
        {"id": "test-model"},
        provider="test",
        provider_type=ProviderType.CUSTOM,
    )

    assert model.capabilities.reasoning is False
    assert model.capabilities.vision is False
    assert model.capability_evidence == {}


def test_provider_metadata_is_preserved():
    model = model_normalizer.normalize(
        {
            "id": "test-model",
            "downloads": 5000,
            "likes": 100,
            "custom_field": "preserved",
        },
        provider="huggingface",
        provider_type=ProviderType.HUGGINGFACE,
    )

    assert model.provider_metadata["downloads"] == 5000
    assert model.provider_metadata["likes"] == 100
    assert model.provider_metadata["custom_field"] == "preserved"


def test_local_status_is_preserved():
    model = model_normalizer.normalize(
        {
            "id": "test-model",
            "status": "available",
        },
        provider="ollama",
        provider_type=ProviderType.LOCAL,
    )

    assert model.status.value == "available"


def test_cloud_discovery_does_not_assume_availability():
    model = model_normalizer.normalize(
        {
            "id": "test-model",
            "status": "available",
        },
        provider="test",
        provider_type=ProviderType.CLOUD,
    )

    assert model.status.value == "discovered"


def test_endpoint_and_pricing_fields_are_normalized():
    model = model_normalizer.normalize(
        {
            "id": "priced-model",
            "api_endpoint": "https://models.example.test/v1",
            "cost_per_million_input_tokens": 0.25,
            "cost_per_million_output_tokens": 0.75,
        },
        provider="custom",
        provider_type=ProviderType.CUSTOM,
    )

    assert model.api_endpoint == "https://models.example.test/v1"
    assert model.cost_per_million_input_tokens == 0.25
    assert model.cost_per_million_output_tokens == 0.75
    assert "api_endpoint" not in model.provider_metadata
    assert "cost_per_million_input_tokens" not in model.provider_metadata
    assert "cost_per_million_output_tokens" not in model.provider_metadata
