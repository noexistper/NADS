
from app.intelligence.change_detector import ModelChangeDetector


def test_model_change_detection():
    detector = ModelChangeDetector()

    previous_models = [
        {
            "model_id": "ollama:test-model",
            "name": "Test Model",
            "status": "available",
            "capabilities": {"coding": True, "vision": False},
            "metadata": {"context_length": 8192},
            "provider_metadata": {},
            "tags": ["test"],
            "api_endpoint": None,
        },
        {
            "model_id": "ollama:unchanged-model",
            "name": "Unchanged Model",
            "status": "available",
            "capabilities": {"coding": True},
            "metadata": {"context_length": 4096},
            "provider_metadata": {},
            "tags": ["test"],
            "api_endpoint": None,
        },
        {
            "model_id": "ollama:removed-model",
            "name": "Removed Model",
            "status": "available",
            "capabilities": {},
            "metadata": {},
            "provider_metadata": {},
            "tags": [],
            "api_endpoint": None,
        },
    ]

    current_models = [
        {
            "model_id": "ollama:test-model",
            "name": "Test Model",
            "status": "available",
            "capabilities": {"coding": True, "vision": True},
            "metadata": {"context_length": 8192},
            "provider_metadata": {},
            "tags": ["test"],
            "api_endpoint": None,
        },
        {
            "model_id": "ollama:unchanged-model",
            "name": "Unchanged Model",
            "status": "available",
            "capabilities": {"coding": True},
            "metadata": {"context_length": 4096},
            "provider_metadata": {},
            "tags": ["test"],
            "api_endpoint": None,
        },
        {
            "model_id": "openai:new-model",
            "name": "New Model",
            "status": "discovered",
            "capabilities": {"reasoning": True},
            "metadata": {},
            "provider_metadata": {},
            "tags": ["new"],
            "api_endpoint": None,
        },
    ]

    result = detector.compare_many(
        previous_models,
        current_models,
    )

    assert result["new_models"] == 1
    assert result["updated_models"] == 1
    assert result["unchanged_models"] == 1
    assert result["removed_models"] == 1

    updated = next(
        item for item in result["changes"]
        if item["model_id"] == "ollama:test-model"
    )

    assert updated["changes"]["capabilities"]["before"]["vision"] is False
    assert updated["changes"]["capabilities"]["after"]["vision"] is True


def test_endpoint_and_pricing_changes_are_tracked():
    detector = ModelChangeDetector()
    previous = {
        "model_id": "custom:priced-model",
        "name": "Priced Model",
        "status": "discovered",
        "capabilities": {},
        "metadata": {},
        "provider_metadata": {},
        "tags": [],
        "api_endpoint": "https://old.example.test/v1",
        "cost_per_million_input_tokens": 0.25,
        "cost_per_million_output_tokens": 0.75,
    }
    current = {
        **previous,
        "api_endpoint": "https://new.example.test/v1",
        "cost_per_million_output_tokens": 1.25,
    }

    result = detector.compare(previous, current)

    assert result["change_type"] == "updated_model"
    assert result["changes"]["api_endpoint"]["before"] == (
        "https://old.example.test/v1"
    )
    assert result["changes"]["cost_per_million_output_tokens"]["after"] == 1.25
