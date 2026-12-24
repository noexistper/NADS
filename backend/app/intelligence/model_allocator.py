
from typing import Any

from app.intelligence.model_registry import model_registry
from app.intelligence.model_evaluator import model_evaluator
from app.providers import provider_manager
from app.database.model_selection_policy_repository import model_selection_policy_repository
from app.security.api_key import get_current_principal_id


class ModelAllocator:
    """
    Selects the most suitable available AI model
    for a requested task.
    """

    def __init__(self, selection_policy_repository=None):
        self.selection_policy_repository = selection_policy_repository or model_selection_policy_repository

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
        provider_name: str | None = None,
        required_operation: str | None = None,
    ) -> dict[str, Any]:

        models = model_registry.list_all()
        excluded_ids = set(excluded_model_ids or [])
        selection_policy = self.selection_policy_repository.get_policy(get_current_principal_id())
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

            evaluation = model_evaluator.evaluate(model)

            confirmed = model.capabilities.model_dump()

            missing = []

            for capability in required_capabilities:

                if capability not in confirmed:
                    missing.append(capability)
                    continue

                evidence = model.capability_evidence.get(capability)
                if confirmed[capability] is not True or evidence == "inferred":
                    # Inferred tags describe a possibility, not a
                    # provider-declared or runtime-verified capability.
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
                "reasons": reasons
            })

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
                item["evaluation"]["scores"]["confirmed_capabilities"],
                bool((item.get("resource") or {}).get("loaded")),
                -(item.get("resource") or {}).get("estimated_vram_mb", 0),
                item["context_length"] or 0
            ),
            reverse=True
        )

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
