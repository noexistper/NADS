
from unittest.mock import Mock

from app.intelligence.alert_engine import ModelChangeAlertEngine


def create_event(
    event_id=1001,
    field_name="capabilities",
    previous_value=None,
    new_value=None,
    change_type="updated_model",
):
    return {
        "id": event_id,
        "model_id": "ollama:test-model",
        "provider": "ollama",
        "change_type": change_type,
        "field_name": field_name,
        "previous_value": previous_value,
        "new_value": new_value,
    }


def create_engine():
    engine = ModelChangeAlertEngine()
    engine.repository = Mock()
    return engine


def test_critical_change_creates_alert(monkeypatch):
    engine = create_engine()

    mock_repository = Mock()
    mock_repository.create_alert.return_value = {
        "created": True,
        "reason": None,
        "alert": {"id": 1, "status": "unread"},
    }

    monkeypatch.setattr(
        "app.intelligence.alert_engine.model_alert_repository",
        mock_repository,
    )

    event = create_event(
        previous_value={"vision": False},
        new_value={"vision": True},
    )

    result = engine.process_event(event)

    assert result["alert_created"] is True
    assert result["classification"]["importance"] == "critical"
    assert result["alert"]["id"] == 1

    mock_repository.create_alert.assert_called_once()


def test_low_importance_change_is_skipped(monkeypatch):
    engine = create_engine()

    mock_repository = Mock()

    monkeypatch.setattr(
        "app.intelligence.alert_engine.model_alert_repository",
        mock_repository,
    )

    event = create_event(
        field_name="name",
        previous_value="Old Model",
        new_value="New Model",
    )

    result = engine.process_event(event)

    assert result["alert_created"] is False
    assert result["alert"] is None

    mock_repository.create_alert.assert_not_called()


def test_informational_change_is_skipped(monkeypatch):
    engine = create_engine()

    mock_repository = Mock()

    monkeypatch.setattr(
        "app.intelligence.alert_engine.model_alert_repository",
        mock_repository,
    )

    event = create_event(
        field_name="provider_metadata",
        previous_value={"downloads": 1000},
        new_value={"downloads": 2000},
    )

    result = engine.process_event(event)

    assert result["alert_created"] is False
    assert result["classification"]["importance"] == "informational"

    mock_repository.create_alert.assert_not_called()


def test_duplicate_alert_is_not_reported_as_created(monkeypatch):
    engine = create_engine()

    mock_repository = Mock()
    mock_repository.create_alert.return_value = {
        "created": False,
        "reason": "Alert already exists.",
        "alert": {"id": 1},
    }

    monkeypatch.setattr(
        "app.intelligence.alert_engine.model_alert_repository",
        mock_repository,
    )

    event = create_event(
        previous_value={"vision": False},
        new_value={"vision": True},
    )

    result = engine.process_event(event)

    assert result["alert_created"] is False
    assert result["reason"] == "Alert already exists."


def test_alert_contains_model_information(monkeypatch):
    engine = create_engine()

    mock_repository = Mock()
    mock_repository.create_alert.return_value = {
        "created": True,
        "reason": None,
        "alert": {"id": 2},
    }

    monkeypatch.setattr(
        "app.intelligence.alert_engine.model_alert_repository",
        mock_repository,
    )

    event = create_event(
        previous_value={"vision": False},
        new_value={"vision": True},
    )

    engine.process_event(event)

    kwargs = mock_repository.create_alert.call_args.kwargs

    assert kwargs["event_id"] == event["id"]
    assert kwargs["model_id"] == event["model_id"]
    assert kwargs["provider"] == event["provider"]
    assert kwargs["importance"] == "critical"
    assert "ollama:test-model" in kwargs["message"]
    assert "CRITICAL" in kwargs["message"]


def test_medium_change_creates_alert(monkeypatch):
    engine = create_engine()

    mock_repository = Mock()
    mock_repository.create_alert.return_value = {
        "created": True,
        "reason": None,
        "alert": {"id": 3},
    }

    monkeypatch.setattr(
        "app.intelligence.alert_engine.model_alert_repository",
        mock_repository,
    )

    event = create_event(
        field_name="metadata",
        previous_value={"quantization": "Q4_K_M"},
        new_value={"quantization": "Q8_0"},
    )

    result = engine.process_event(event)

    assert result["alert_created"] is True
    assert result["classification"]["importance"] == "medium"


def test_batch_processing_counts_results(monkeypatch):
    engine = create_engine()

    mock_repository = Mock()
    mock_repository.create_alert.return_value = {
        "created": True,
        "reason": None,
        "alert": {"id": 4},
    }

    monkeypatch.setattr(
        "app.intelligence.alert_engine.model_alert_repository",
        mock_repository,
    )

    events = [
        create_event(
            event_id=1001,
            previous_value={"vision": False},
            new_value={"vision": True},
        ),
        create_event(
            event_id=1002,
            field_name="name",
            previous_value="Old",
            new_value="New",
        ),
        create_event(
            event_id=1003,
            field_name="provider_metadata",
            previous_value={"downloads": 100},
            new_value={"downloads": 200},
        ),
    ]

    result = engine.process_many(events)

    assert result["events_processed"] == 3
    assert result["alerts_created"] == 1
    assert result["alerts_skipped"] == 2
    assert len(result["results"]) == 3
