
from app.intelligence.change_classifier import ModelChangeClassifier


def create_event(
    change_type="updated_model",
    field_name="capabilities",
    previous_value=None,
    new_value=None,
):
    return {
        "model_id": "test:model",
        "change_type": change_type,
        "field_name": field_name,
        "previous_value": previous_value,
        "new_value": new_value,
    }


def test_capability_change_is_critical():
    classifier = ModelChangeClassifier()

    event = create_event(
        field_name="capabilities",
        previous_value={"vision": False},
        new_value={"vision": True},
    )

    result = classifier.classify(event)

    assert result["importance"] == "critical"
    assert result["importance_score"] == 5
    assert "vision" in result["affected_attributes"]


def test_context_length_change_is_high():
    classifier = ModelChangeClassifier()

    event = create_event(
        field_name="metadata",
        previous_value={"context_length": 8192},
        new_value={"context_length": 32768},
    )

    result = classifier.classify(event)

    assert result["importance"] == "high"
    assert result["importance_score"] == 4


def test_quantization_change_is_medium():
    classifier = ModelChangeClassifier()

    event = create_event(
        field_name="metadata",
        previous_value={"quantization": "Q4_K_M"},
        new_value={"quantization": "Q8_0"},
    )

    result = classifier.classify(event)

    assert result["importance"] == "medium"
    assert result["importance_score"] == 3


def test_pricing_change_is_medium():
    classifier = ModelChangeClassifier()

    event = create_event(
        field_name="cost_per_million_input_tokens",
        previous_value=0.25,
        new_value=0.5,
    )

    result = classifier.classify(event)

    assert result["importance"] == "medium"
    assert result["importance_score"] == 3


def test_name_change_is_low():
    classifier = ModelChangeClassifier()

    event = create_event(
        field_name="name",
        previous_value="Old Model",
        new_value="New Model",
    )

    result = classifier.classify(event)

    assert result["importance"] == "low"
    assert result["importance_score"] == 2


def test_download_count_change_is_informational():
    classifier = ModelChangeClassifier()

    event = create_event(
        field_name="provider_metadata",
        previous_value={"downloads": 1000},
        new_value={"downloads": 2000},
    )

    result = classifier.classify(event)

    assert result["importance"] == "informational"
    assert result["importance_score"] == 1


def test_new_model_is_high():
    classifier = ModelChangeClassifier()

    event = create_event(
        change_type="new_model",
        field_name=None,
    )

    result = classifier.classify(event)

    assert result["importance"] == "high"
    assert result["importance_score"] == 4


def test_removed_model_is_high():
    classifier = ModelChangeClassifier()

    event = create_event(
        change_type="removed_model",
        field_name=None,
    )

    result = classifier.classify(event)

    assert result["importance"] == "high"
    assert result["importance_score"] == 4


def test_provider_task_change_is_high():
    classifier = ModelChangeClassifier()

    event = create_event(
        field_name="provider_metadata",
        previous_value={"task": "text-generation"},
        new_value={"task": "image-text-to-text"},
    )

    result = classifier.classify(event)

    assert result["importance"] == "high"
    assert result["importance_score"] == 4


def test_classify_many_processes_multiple_events():
    classifier = ModelChangeClassifier()

    events = [
        create_event(
            field_name="capabilities",
            previous_value={"vision": False},
            new_value={"vision": True},
        ),
        create_event(
            field_name="provider_metadata",
            previous_value={"downloads": 100},
            new_value={"downloads": 200},
        ),
    ]

    results = classifier.classify_many(events)

    assert len(results) == 2
    assert results[0]["importance"] == "critical"
    assert results[1]["importance"] == "informational"
