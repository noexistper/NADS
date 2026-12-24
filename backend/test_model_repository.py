
from app.database.model_repository import model_repository
from app.intelligence.model_normalizer import model_normalizer
from app.schemas.model import ProviderType


def run_tests():

    print("\nNADS PERSISTENT MODEL REPOSITORY TEST")
    print("-------------------------------------")

    sample = model_normalizer.normalize(
        item={
            "id": "repository-test-model",
            "name": "Repository Test Model",
            "capabilities": {
                "vision": True,
                "coding": True,
            },
            "context_length": 64000,
            "custom_field": "preserved",
        },
        provider="test_provider",
        provider_type=ProviderType.CLOUD,
    )

    # First save: insert.
    first = model_repository.save_many([sample])

    assert first["inserted"] == 1
    assert first["updated"] == 0

    print("PASS: New model inserted.")

    # Second save: update existing record.
    sample.name = "Repository Test Model Updated"

    second = model_repository.save_many([sample])

    assert second["inserted"] == 0
    assert second["updated"] == 1

    print("PASS: Existing model updated without duplication.")

    # Retrieve record.
    stored = model_repository.get(
        "test_provider:repository-test-model"
    )

    assert stored is not None
    assert stored["name"] == "Repository Test Model Updated"
    assert stored["capabilities"]["vision"] is True
    assert stored["provider_metadata"]["custom_field"] == "preserved"

    print("PASS: Model retrieved with metadata intact.")

    # Check total count.
    count = model_repository.count()

    assert count >= 1

    print("PASS: Database count:", count)

    print("\nALL REPOSITORY TESTS PASSED")


if __name__ == "__main__":
    run_tests()
