
from typing import Any

from app.database.model_alert_repository import (
    model_alert_repository,
)

from app.intelligence.change_classifier import (
    model_change_classifier,
)


class ModelChangeAlertEngine:

    ALERT_LEVELS = {
        "critical",
        "high",
        "medium",
    }

    ALERT_TITLES = {
        "critical": "Critical Model Change Detected",
        "high": "Important Model Change Detected",
        "medium": "Model Configuration Changed",
    }

    def process_event(
        self,
        event: dict[str, Any],
    ) -> dict[str, Any]:

        # Classify the change.
        classification = model_change_classifier.classify(event)

        importance = classification["importance"]

        # Low and informational events remain in history.
        if importance not in self.ALERT_LEVELS:
            return {
                "alert_created": False,
                "reason": "Importance level does not require an alert.",
                "classification": classification,
                "alert": None,
            }

        # Construct a useful alert message.
        model_id = event.get("model_id", "Unknown model")
        provider = event.get("provider", "Unknown provider")

        field_name = event.get("field_name")

        title = self.ALERT_TITLES[importance]

        message = (
            f"Model: {model_id}\n"
            f"Provider: {provider}\n"
            f"Change type: {event.get('change_type')}\n"
            f"Changed field: {field_name or 'Model inventory'}\n"
            f"Importance: {importance.upper()}\n"
            f"Reason: {classification['reason']}"
        )

        # Persist alert. Repository prevents duplicate event alerts.
        result = model_alert_repository.create_alert(
            event_id=event["id"],
            model_id=model_id,
            provider=provider,
            importance=importance,
            importance_score=classification["importance_score"],
            title=title,
            message=message,
        )

        return {
            "alert_created": result["created"],
            "reason": result["reason"],
            "classification": classification,
            "alert": result["alert"],
        }

    def process_many(
        self,
        events: list[dict[str, Any]],
    ) -> dict[str, Any]:

        results = [
            self.process_event(event)
            for event in events
        ]

        return {
            "events_processed": len(results),
            "alerts_created": sum(
                1 for result in results
                if result["alert_created"]
            ),
            "alerts_skipped": sum(
                1 for result in results
                if not result["alert_created"]
            ),
            "results": results,
        }


model_change_alert_engine = ModelChangeAlertEngine()
