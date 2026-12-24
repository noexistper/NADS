from typing import Any

from app.schemas.model import ModelRecord


class IOCompatibilityEvaluator:
    """Compare user-requested open format labels with declared model formats."""

    @staticmethod
    def _declared(model: ModelRecord, direction: str) -> tuple[dict[str, dict[str, Any]], str]:
        contracts = getattr(model.metadata, f"{direction}_contracts")
        if contracts:
            return {
                item.format: item.model_dump(mode="json") for item in contracts
            }, "model_contract_declaration"
        formats = getattr(model.metadata, f"{direction}_formats")
        return {
            item: {"format": item, "media_type": None}
            for item in formats
        }, "provider_format_declaration"

    def evaluate(
        self,
        model: ModelRecord,
        input_formats: list[str],
        output_formats: list[str],
    ) -> dict[str, Any]:
        directions = {}
        for direction, requested in (
            ("input", input_formats),
            ("output", output_formats),
        ):
            declared, source = self._declared(model, direction)
            normalized = [value.strip() for value in requested if value.strip()]
            if not normalized:
                directions[direction] = {
                    "state": "not_requested",
                    "requested": [],
                    "declared": list(declared),
                    "evidence_source": source if declared else "none",
                }
                continue
            if not declared:
                state = "unknown"
            elif all(value in declared for value in normalized):
                state = "compatible"
            else:
                state = "incompatible"
            directions[direction] = {
                "state": state,
                "requested": normalized,
                "declared": list(declared),
                "matched_contracts": [declared[value] for value in normalized if value in declared],
                "evidence_source": source if declared else "none",
            }

        states = [item["state"] for item in directions.values()]
        if "incompatible" in states:
            overall = "incompatible"
        elif "unknown" in states:
            overall = "unknown"
        elif "compatible" in states:
            overall = "compatible"
        else:
            overall = "not_requested"
        return {
            "model_id": model.model_id,
            "state": overall,
            "method": "exact_declared_format_match",
            "schema_validation_performed": False,
            "directions": directions,
        }


io_compatibility_evaluator = IOCompatibilityEvaluator()
