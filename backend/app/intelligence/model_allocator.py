
import math
from typing import Any

from app.intelligence.model_registry import model_registry
from app.intelligence.model_evaluator import model_evaluator
from app.providers import provider_manager
from app.database.model_selection_policy_repository import model_selection_policy_repository
from app.database.benchmark_repository import benchmark_repository
from app.security.api_key import get_current_principal_id


class ModelAllocator:
    """
    Selects the most suitable available AI model
    for a requested task.
    """

    def __init__(self, selection_policy_repository=None, benchmarks=None, availability=None):
        self.selection_policy_repository = selection_policy_repository or model_selection_policy_repository
        self.benchmarks = benchmarks or benchmark_repository
        self.availability = availability or provider_manager.recent_availability

    def allocate(
        self,
        required_capabilities: list[str],
        provider_type: str | None = None,
        min_context_length: int | None = None,
        excluded_model_ids: list[str] | None = None,
        preferred_model_id: str | None = None,
        include_candidates: bool = False,
        resource_policy=None,
        require_execution_adapter: bool = False,
        execution_scope: str | None = None,
        provider_name: str | None = None,
        required_operation: str | None = None,
        benchmark_category: str | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:

        if execution_scope is not None and (
            not isinstance(execution_scope, str) or not execution_scope.strip()
            or len(execution_scope) > 100
        ):
            raise ValueError("Execution scope must be a bounded non-empty identifier.")

        if benchmark_category is not None:
            benchmark_category = benchmark_category.strip()
            if not benchmark_category or len(benchmark_category) > 100:
                raise ValueError("Benchmark category must contain 1 to 100 characters.")

        models = model_registry.list_all()
        excluded_ids = set(excluded_model_ids or [])
        owner_id = get_current_principal_id()
        selection_policy = (
            self.selection_policy_repository.get_policy(owner_id, project_id=project_id)
            if project_id is not None else self.selection_policy_repository.get_policy(owner_id)
        )
        excluded_ids.update(selection_policy.get("excluded_model_ids", []))
        pinned_ids = set(selection_policy.get("pinned_model_ids", []))
        allowed_providers = {
            value.casefold() for value in selection_policy.get("allowed_provider_names", [])
        }
        preferred_model_ids = selection_policy.get("preferred_model_ids", [])

        candidates = []
        rejected = []
        resource_state = resource_policy.sampler() if resource_policy is not None else None

        for model in models:

            reasons = []

            if preferred_model_id and model.model_id != preferred_model_id:
                continue

            if model.model_id in excluded_ids:
                rejected.append({
                    "model_id": model.model_id,
                    "reason": "Model was excluded from this allocation.",
                })
                continue

            if pinned_ids and model.model_id not in pinned_ids:
                rejected.append({
                    "model_id": model.model_id,
                    "reason": "Model is outside the pinned model selection.",
                })
                continue

            if allowed_providers and model.provider.casefold() not in allowed_providers:
                rejected.append({
                    "model_id": model.model_id,
                    "reason": "Provider is outside the saved model-selection policy.",
                })
                continue

            if selection_policy.get("local_only"):
                adapter = provider_manager.get_provider(model.provider)
                if adapter is None or getattr(adapter, "execution_scope", "external") != "local":
                    rejected.append({
                        "model_id": model.model_id,
                        "reason": "The saved model-selection policy permits local execution only.",
                    })
                    continue

            # Only currently executable models qualify.
            if model.status.value not in {"available", "deployed"}:
                rejected.append({
                    "model_id": model.model_id,
                    "reason": "Model is not deployed or available."
                })
                continue

            adapter_registered = provider_manager.get_provider(model.provider) is not None
            if require_execution_adapter and not adapter_registered:
                rejected.append({
                    "model_id": model.model_id,
                    "reason": "Model is discovered, but its provider has no execution adapter registered.",
                    "provider": model.provider,
                })
                continue
            if execution_scope is not None:
                adapter = provider_manager.get_provider(model.provider)
                if adapter is None or getattr(adapter, "execution_scope", "unknown") != execution_scope:
                    rejected.append({
                        "model_id": model.model_id,
                        "reason": "Provider execution scope does not match the requested policy.",
                        "execution_scope": execution_scope,
                    })
                    continue

            if required_operation is not None:
                adapter = provider_manager.get_provider(model.provider)
                supported_operations = (
                    adapter.adapter_contract().get("operations", [])
                    if adapter is not None else []
                )
                if required_operation not in supported_operations:
                    rejected.append({
                        "model_id": model.model_id,
                        "reason": "The registered execution adapter does not support the required operation.",
                        "required_operation": required_operation,
                    })
                    continue

            # Optional provider filter.
            if provider_name and model.provider.casefold() != provider_name.casefold():
                rejected.append({
                    "model_id": model.model_id,
                    "reason": "Provider name does not match.",
                })
                continue

            if (
                provider_type
                and model.provider_type != provider_type
            ):
                rejected.append({
                    "model_id": model.model_id,
                    "reason": "Provider type does not match."
                })
                continue

            measured_by_category = {}
            categories_to_check = set(required_capabilities)
            if benchmark_category:
                categories_to_check.add(benchmark_category)
            for category in categories_to_check:
                try:
                    measured_rows = self.benchmarks.compare(
                        [model.model_id], category=category,
                        **({"owner_id": owner_id} if owner_id else {}),
                    )
                    measured = next((
                        row for row in measured_rows
                        if isinstance(row, dict) and row.get("model_id") == model.model_id
                        and row.get("category") == category
                        and isinstance(row.get("benchmark_runs"), int)
                        and row.get("benchmark_runs", 0) > 0
                        and isinstance(row.get("average_score_percent"), (int, float))
                        and not isinstance(row.get("average_score_percent"), bool)
                        and row["average_score_percent"] > 0
                    ), None)
                    if measured:
                        measured_by_category[category] = measured
                except Exception:
                    continue
            measured_task = measured_by_category.get(benchmark_category)
            evaluation = model_evaluator.evaluate(
                model, execution_evidence=list(measured_by_category.values()) or None,
            )

            confirmed = model.capabilities.model_dump()

            missing = []

            for capability in required_capabilities:

                if capability not in confirmed:
                    missing.append(capability)
                    continue

                evidence = model.capability_evidence_status(capability, default="declared")
                measured_confirmation = capability in measured_by_category
                if (confirmed[capability] is not True or evidence not in {"declared", "verified"}) and not measured_confirmation:
                    # Inferred tags describe a possibility, not a
                    # provider-declared or runtime-verified capability. A
                    # passing actual benchmark for the exact requested
                    # capability is a separate, measured execution basis.
                    missing.append(capability)

            if missing:
                rejected.append({
                    "model_id": model.model_id,
                    "reason": "Required capabilities are not confirmed.",
                    "missing_capabilities": missing
                })
                continue

            resource = None
            if resource_policy is not None:
                resource = resource_policy.evaluate(model, min_context_length or 2048, resource_state)
                if not resource["eligible"]:
                    rejected.append({"model_id": model.model_id, "reason": "Insufficient current host resources.",
                                     "resource_reasons": resource["reasons"], "resource": resource})
                    continue

            context_length = model.metadata.context_length

            if min_context_length is not None:
                if (
                    context_length is None
                    or context_length < min_context_length
                ):
                    rejected.append({
                        "model_id": model.model_id,
                        "reason": "Context length is insufficient or unknown."
                    })
                    continue

            reasons.append("Model is available.")

            reasons.append(
                "All required capabilities are confirmed."
            )
            for capability, measured in measured_by_category.items():
                reasons.append(
                    f"The model passed measured {capability} execution evidence "
                    f"at {measured['average_score_percent']}% across "
                    f"{measured['benchmark_runs']} benchmark run(s)."
                )
            if model.model_id in preferred_model_ids:
                reasons.append("Model is in the operator's saved preference list.")

            candidates.append({
                "model_id": model.model_id,
                "model_name": model.name,
                "provider": model.provider,
                "provider_type": model.provider_type,
                "adapter_registered": adapter_registered,
                "context_length": context_length,
                "evaluation": evaluation,
                "resource": resource,
                "ranking_evidence": {
                    "benchmark": {
                        "category": benchmark_category,
                        "benchmark_runs": 0,
                        "average_score_percent": None,
                        "average_duration_ms": None,
                    },
                    "recent_provider_available": None,
                    "combined_price_per_million": None,
                },
                "reasons": reasons
            })

        # Use only cached provider health here. Allocation remains non-invasive;
        # callers can separately request an active health check where supported.
        available_candidates = []
        provider_availability: dict[str, bool | None] = {}
        for candidate in candidates:
            provider = candidate["provider"]
            if provider not in provider_availability:
                try:
                    value = self.availability(provider)
                    provider_availability[provider] = value if isinstance(value, bool) else None
                except Exception:
                    provider_availability[provider] = None
            observed = provider_availability[provider]
            candidate["ranking_evidence"]["recent_provider_available"] = observed
            if observed is False:
                rejected.append({
                    "model_id": candidate["model_id"],
                    "reason": "A recent health check found the provider unavailable.",
                })
                continue
            available_candidates.append(candidate)
        candidates = available_candidates

        if candidates and benchmark_category is not None:
            try:
                owner_id = get_current_principal_id()
                comparison = self.benchmarks.compare(
                    [item["model_id"] for item in candidates],
                    category=benchmark_category,
                    **({"owner_id": owner_id} if owner_id else {}),
                )
            except Exception:
                comparison = []
            benchmark_by_model = {
                row.get("model_id"): row for row in comparison
                if isinstance(row, dict) and isinstance(row.get("model_id"), str)
            }
            for candidate in candidates:
                row = benchmark_by_model.get(candidate["model_id"], {})
                runs = row.get("benchmark_runs", 0)
                score = row.get("average_score_percent")
                duration = row.get("average_duration_ms")
                if not isinstance(runs, int) or runs < 0:
                    runs = 0
                if not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 100:
                    score = None
                if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration < 0:
                    duration = None
                candidate["ranking_evidence"]["benchmark"].update({
                    "benchmark_runs": runs,
                    "average_score_percent": score if runs else None,
                    "average_duration_ms": duration if runs else None,
                })

        for candidate in candidates:
            rates = candidate["evaluation"].get("cost_assessment", {})
            input_cost, output_cost = rates.get("input_cost"), rates.get("output_cost")
            combined = None
            if all(isinstance(value, (int, float)) and math.isfinite(value) and value >= 0 for value in (input_cost, output_cost)):
                combined = input_cost + output_cost
            candidate["ranking_evidence"]["combined_price_per_million"] = combined
            benchmark = candidate["ranking_evidence"]["benchmark"]
            if benchmark["benchmark_runs"]:
                candidate["reasons"].append(
                    f"Measured {benchmark['average_score_percent']}% in {benchmark_category} "
                    f"across {benchmark['benchmark_runs']} benchmark run(s)."
                )
            if candidate["ranking_evidence"]["recent_provider_available"] is True:
                candidate["reasons"].append("A recent provider health check succeeded.")
            elif candidate["ranking_evidence"]["recent_provider_available"] is None:
                candidate["reasons"].append("Recent provider availability is unknown.")
            if combined is None:
                candidate["reasons"].append("Token pricing is unknown; it is not treated as free.")
            else:
                candidate["reasons"].append(f"Configured input plus output price is ${combined:g} per million tokens.")

        if not candidates:
            result = {
                "status": "no_suitable_model",
                "selected_model": None,
                "candidate_count": 0,
                "rejected_models": rejected,
                "selection_mode": "manual" if preferred_model_id else "recommended",
                "saved_selection_mode": selection_policy.get("selection_mode", "authorized_auto"),
            }
            if preferred_model_id:
                result["requested_model_id"] = preferred_model_id
                if not any(item.get("model_id") == preferred_model_id for item in rejected):
                    result["rejected_models"].append({
                        "model_id": preferred_model_id,
                        "reason": "The requested model is not present in the active inventory.",
                    })
            result["resource_blocked"] = resource_policy is not None and any(
                item.get("resource_reasons") for item in rejected
            )
            if include_candidates:
                result["candidates"] = []
            return result

        # Prefer models with more confirmed capabilities.
        candidates.sort(
            key=lambda item: (
                -preferred_model_ids.index(item["model_id"]) if item["model_id"] in preferred_model_ids else -len(preferred_model_ids),
                item["ranking_evidence"]["benchmark"]["benchmark_runs"] > 0,
                item["ranking_evidence"]["benchmark"]["average_score_percent"] or 0,
                item["ranking_evidence"]["recent_provider_available"] is True,
                item["ranking_evidence"]["benchmark"]["average_duration_ms"] is not None,
                -(item["ranking_evidence"]["benchmark"]["average_duration_ms"] or 0),
                item["evaluation"]["scores"]["confirmed_capabilities"],
                item["ranking_evidence"]["combined_price_per_million"] is not None,
                -(item["ranking_evidence"]["combined_price_per_million"] or 0),
                bool((item.get("resource") or {}).get("loaded")),
                -(item.get("resource") or {}).get("estimated_vram_mb", 0),
                item["context_length"] or 0
            ),
            reverse=True
        )

        if selection_policy.get("selection_mode") == "manual" and not preferred_model_id:
            result = {
                "status": "manual_selection_required",
                "selected_model": None,
                "candidate_count": len(candidates),
                "rejected_models": rejected,
                "selection_mode": "manual",
                "saved_selection_mode": "manual",
                "reason": "Choose an available model explicitly before execution.",
                "resource_blocked": False,
            }
            if include_candidates:
                result["candidates"] = candidates
            return result

        selected = candidates[0]

        result = {
            "status": "allocated",
            "selected_model": selected,
            "candidate_count": len(candidates),
            "resource": selected.get("resource"),
            "rejected_models": rejected
        }
        result["selection_mode"] = "manual" if preferred_model_id else "recommended"
        result["saved_selection_mode"] = selection_policy.get("selection_mode", "authorized_auto")
        if include_candidates:
            result["candidates"] = candidates
        return result


model_allocator = ModelAllocator()
