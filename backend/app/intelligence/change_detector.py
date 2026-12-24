
from typing import Any


class ModelChangeDetector:

    TRACKED_FIELDS = [
        "name",
        "status",
        "capabilities",
        "metadata",
        "provider_metadata",
        "tags",
        "api_endpoint",
        "cost_per_million_input_tokens",
        "cost_per_million_output_tokens",
    ]

    def compare(
        self,
        previous: dict[str, Any] | None,
        current: dict[str, Any],
    ) -> dict[str, Any]:

        model_id = current.get("model_id")

        if previous is None:
            return {
                "model_id": model_id,
                "change_type": "new_model",
                "has_changes": True,
                "changes": {},
            }

        changes = {}

        for field in self.TRACKED_FIELDS:

            old_value = previous.get(field)
            new_value = current.get(field)

            if old_value != new_value:
                changes[field] = {
                    "before": old_value,
                    "after": new_value,
                }

        return {
            "model_id": model_id,
            "change_type": (
                "updated_model" if changes else "unchanged"
            ),
            "has_changes": bool(changes),
            "changes": changes,
        }

    def compare_many(
        self,
        previous_models: list[dict[str, Any]],
        current_models: list[dict[str, Any]],
    ) -> dict[str, Any]:

        previous_index = {
            model["model_id"]: model
            for model in previous_models
        }

        current_index = {
            model["model_id"]: model
            for model in current_models
        }

        results = []

        for model_id, current in current_index.items():

            previous = previous_index.get(model_id)

            results.append(
                self.compare(previous, current)
            )

        removed_models = [
            model_id
            for model_id in previous_index
            if model_id not in current_index
        ]

        new_count = sum(
            1 for item in results
            if item["change_type"] == "new_model"
        )

        updated_count = sum(
            1 for item in results
            if item["change_type"] == "updated_model"
        )

        unchanged_count = sum(
            1 for item in results
            if item["change_type"] == "unchanged"
        )

        return {
            "total_compared": len(results),
            "new_models": new_count,
            "updated_models": updated_count,
            "unchanged_models": unchanged_count,
            "removed_models": len(removed_models),
            "removed_model_ids": removed_models,
            "changes": results,
        }


model_change_detector = ModelChangeDetector()
