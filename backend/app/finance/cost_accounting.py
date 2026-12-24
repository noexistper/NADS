from __future__ import annotations

import math
from typing import Any


def _nonnegative_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) and number >= 0 else None


def calculate_execution_cost(
    *,
    provider: str,
    execution_scope: str,
    usage: dict[str, int | None],
    pricing_model: dict[str, Any] | None,
    raw_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a truthful USD cost record without treating missing usage as zero."""
    raw_result = raw_result if isinstance(raw_result, dict) else {}
    provider_metadata = raw_result.get("provider_metadata")
    provider_metadata = provider_metadata if isinstance(provider_metadata, dict) else {}
    reported = _nonnegative_number(raw_result.get("cost_usd"))
    if reported is None:
        reported = _nonnegative_number(provider_metadata.get("cost_usd"))
    if reported is not None:
        return {
            "currency": "USD",
            "amount": reported,
            "basis": "provider_reported",
            "source": "provider_response",
        }
    if execution_scope == "local":
        return {
            "currency": "USD",
            "amount": 0.0,
            "basis": "known_local_api_fee",
            "source": "local_execution_policy",
        }

    input_rate = _nonnegative_number(
        (pricing_model or {}).get("cost_per_million_input_tokens")
    )
    output_rate = _nonnegative_number(
        (pricing_model or {}).get("cost_per_million_output_tokens")
    )
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    if (
        input_rate is not None and output_rate is not None
        and isinstance(prompt_tokens, int) and prompt_tokens >= 0
        and isinstance(completion_tokens, int) and completion_tokens >= 0
    ):
        amount = (prompt_tokens * input_rate + completion_tokens * output_rate) / 1_000_000
        return {
            "currency": "USD",
            "amount": amount,
            "basis": "pricing_estimate",
            "source": (
                ((pricing_model or {}).get("provider_metadata") or {}).get("pricing_source")
                or "model_inventory"
            ),
            "input_rate_per_million_tokens": input_rate,
            "output_rate_per_million_tokens": output_rate,
        }
    return {
        "currency": "USD",
        "amount": None,
        "basis": "unknown",
        "source": "missing_usage_or_pricing",
        "input_rate_per_million_tokens": input_rate,
        "output_rate_per_million_tokens": output_rate,
    }
