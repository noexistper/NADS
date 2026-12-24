
from typing import Any


class ModelChangeClassifier:

    IMPORTANCE_LEVELS = {
        "critical": 5,
        "high": 4,
        "medium": 3,
        "low": 2,
        "informational": 1,
    }

    CRITICAL_CAPABILITIES = {
        "reasoning",
        "vision",
        "coding",
        "tools",
        "audio",
        "thinking",
        "image_generation",
        "video_generation",
    }

    HIGH_IMPORTANCE_FIELDS = {
        "context_length",
        "architecture",
        "licence",
        "status",
    }

    MEDIUM_IMPORTANCE_FIELDS = {
        "quantization",
        "parameter_size",
        "tags",
        "api_endpoint",
        "cost_per_million_input_tokens",
        "cost_per_million_output_tokens",
    }

    INFORMATIONAL_METADATA_FIELDS = {
        "downloads",
        "likes",
        "stars",
        "forks",
        "watchers",
    }

    def classify(
        self,
        event: dict[str, Any],
    ) -> dict[str, Any]:

        field_name = event.get("field_name")
        previous = event.get("previous_value")
        new = event.get("new_value")
        change_type = event.get("change_type")

        result = {
            "model_id": event.get("model_id"),
            "change_type": change_type,
            "field_name": field_name,
            "importance": "low",
            "importance_score": 2,
            "reason": "Minor or unclassified model change.",
            "affected_attributes": [],
        }

        # New and removed models are important inventory events.
        if change_type == "new_model":
            return self._result(
                event,
                "high",
                "A new model has been discovered.",
                ["model_inventory"],
            )

        if change_type == "removed_model":
            return self._result(
                event,
                "high",
                "A previously discovered model is no longer available in discovery results.",
                ["model_inventory"],
            )

        if change_type != "updated_model":
            return self._result(
                event,
                "low",
                "Unrecognized change type.",
                [],
            )

        # Capability changes.
        if field_name == "capabilities":
            return self._classify_capabilities(
                event,
                previous,
                new,
            )

        # Technical metadata changes.
        if field_name == "metadata":
            return self._classify_metadata(
                event,
                previous,
                new,
            )

        # Provider metadata can contain several different
        # types of information, including download statistics.
        if field_name == "provider_metadata":
            return self._classify_provider_metadata(
                event,
                previous,
                new,
            )

        if field_name in self.HIGH_IMPORTANCE_FIELDS:
            return self._result(
                event,
                "high",
                f"Important technical field changed: {field_name}.",
                [field_name],
            )

        if field_name in self.MEDIUM_IMPORTANCE_FIELDS:
            return self._result(
                event,
                "medium",
                f"Model configuration field changed: {field_name}.",
                [field_name],
            )

        if field_name == "name":
            return self._result(
                event,
                "low",
                "Model display name changed.",
                ["name"],
            )

        return self._result(
            event,
            "low",
            f"Field changed: {field_name}.",
            [field_name] if field_name else [],
        )

    def _classify_capabilities(
        self,
        event: dict[str, Any],
        previous: Any,
        new: Any,
    ) -> dict[str, Any]:

        previous = previous or {}
        new = new or {}

        if not isinstance(previous, dict) or not isinstance(new, dict):
            return self._result(
                event,
                "high",
                "Capability information changed and requires verification.",
                ["capabilities"],
            )

        changed = [
            capability
            for capability in set(previous) | set(new)
            if previous.get(capability, False)
            != new.get(capability, False)
        ]

        if not changed:
            return self._result(
                event,
                "low",
                "Capability record changed without a detected boolean difference.",
                ["capabilities"],
            )

        return self._result(
            event,
            "critical",
            "Model capabilities gained or lost: "
            + ", ".join(sorted(changed)),
            changed,
        )

    def _classify_metadata(
        self,
        event: dict[str, Any],
        previous: Any,
        new: Any,
    ) -> dict[str, Any]:

        previous = previous or {}
        new = new or {}

        if not isinstance(previous, dict) or not isinstance(new, dict):
            return self._result(
                event,
                "medium",
                "Technical metadata changed.",
                ["metadata"],
            )

        changed = [
            field
            for field in set(previous) | set(new)
            if previous.get(field) != new.get(field)
        ]

        if not changed:
            return self._result(
                event,
                "low",
                "Metadata changed without identifiable field differences.",
                ["metadata"],
            )

        if any(
            field in self.HIGH_IMPORTANCE_FIELDS
            for field in changed
        ):
            importance = "high"

        elif any(
            field in self.MEDIUM_IMPORTANCE_FIELDS
            for field in changed
        ):
            importance = "medium"

        else:
            importance = "low"

        return self._result(
            event,
            importance,
            "Technical metadata fields changed: "
            + ", ".join(sorted(changed)),
            changed,
        )

    def _classify_provider_metadata(
        self,
        event: dict[str, Any],
        previous: Any,
        new: Any,
    ) -> dict[str, Any]:

        previous = previous or {}
        new = new or {}

        if not isinstance(previous, dict) or not isinstance(new, dict):
            return self._result(
                event,
                "low",
                "Provider metadata changed.",
                ["provider_metadata"],
            )

        changed = [
            field
            for field in set(previous) | set(new)
            if previous.get(field) != new.get(field)
        ]

        if not changed:
            return self._result(
                event,
                "low",
                "Provider metadata changed without identifiable differences.",
                ["provider_metadata"],
            )

        if all(
            field in self.INFORMATIONAL_METADATA_FIELDS
            for field in changed
        ):
            importance = "informational"
            reason = "Provider popularity or usage statistics changed."

        elif "task" in changed or "library" in changed:
            importance = "high"
            reason = "Provider model task or implementation library changed."

        else:
            importance = "low"
            reason = "Provider-specific metadata changed."

        return self._result(
            event,
            importance,
            reason,
            changed,
        )

    def _result(
        self,
        event: dict[str, Any],
        importance: str,
        reason: str,
        affected_attributes: list[str],
    ) -> dict[str, Any]:

        return {
            "model_id": event.get("model_id"),
            "change_type": event.get("change_type"),
            "field_name": event.get("field_name"),
            "importance": importance,
            "importance_score": self.IMPORTANCE_LEVELS[importance],
            "reason": reason,
            "affected_attributes": affected_attributes,
        }

    def classify_many(
        self,
        events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:

        return [
            self.classify(event)
            for event in events
        ]


model_change_classifier = ModelChangeClassifier()
