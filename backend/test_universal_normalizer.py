
from app.intelligence.model_normalizer import model_normalizer
from app.schemas.model import ProviderType


def run_tests():

    print("\nNADS UNIVERSAL NORMALIZER TEST")
    print("--------------------------------")

    # Test 1: Unknown model name.
    model = model_normalizer.normalize(
        item={
            "id": "brand-new-model-2030",
            "name": "Brand New Model",
            "capabilities": {
                "vision": True,
                "coding": True,
                "video_generation": True,
            },
            "context_length": 128000,
            "custom_provider_field": "preserved",
        },
        provider="test_provider",
        provider_type=ProviderType.CLOUD,
    )

    assert model.name == "Brand New Model"
    assert model.capabilities.vision is True
    assert model.capabilities.coding is True
    assert model.capabilities.video_generation is True

    assert model.capability_evidence["vision"] == "declared"

    assert (
        model.provider_metadata["custom_provider_field"]
        == "preserved"
    )

    print("PASS: Unknown model names accepted.")
    print("PASS: Declared capabilities recognised.")
    print("PASS: Unknown metadata preserved.")

    # Test 2: New provider task metadata.
    model2 = model_normalizer.normalize(
        item={
            "id": "new-image-model",
            "tasks": ["text-to-image"],
        },
        provider="another_provider",
        provider_type=ProviderType.CUSTOM,
    )

    assert model2.capabilities.image_generation is True
    assert (
        model2.capability_evidence["image_generation"]
        == "declared"
    )

    print("PASS: Provider task metadata recognised.")

    # Test 3: Unknown capability must not be invented.
    model3 = model_normalizer.normalize(
        item={
            "id": "unknown-capability-model",
            "custom_capability": True,
        },
        provider="test_provider",
        provider_type=ProviderType.CLOUD,
    )

    assert not any(model3.capabilities.model_dump().values())
    assert "custom_capability" in model3.provider_metadata

    print("PASS: Unknown capabilities remain unconfirmed.")

    print("\nALL UNIVERSAL NORMALIZER TESTS PASSED")


if __name__ == "__main__":
    run_tests()
