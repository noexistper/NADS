
from app.discovery.huggingface_discovery import search_huggingface
from app.discovery.github_discovery import search_github

from app.providers import provider_manager

from app.database.model_repository import model_repository
from app.database.model_change_repository import model_change_repository

from app.intelligence.model_registry import model_registry
from app.intelligence.model_normalizer import model_normalizer
from app.intelligence.change_detector import model_change_detector
from app.intelligence.alert_engine import model_change_alert_engine

from app.schemas.model import ProviderType


def normalize_items(
    items: list[dict],
    provider: str,
    provider_type: ProviderType,
) -> tuple[list, list[str]]:

    normalized = []
    errors = []

    for item in items:

        try:
            if provider == "huggingface":
                item = dict(item)

                task = item.get("task")

                if task:
                    item["tasks"] = [task]

            model = model_normalizer.normalize(
                item=item,
                provider=provider,
                provider_type=provider_type,
            )

            normalized.append(model)

        except Exception as error:
            errors.append(str(error))

    return normalized, errors


async def discover_all(
    query: str = "AI",
    limit: int = 10,
):

    adapters = provider_manager.inventory_sources()
    results = {provider: [] for provider in adapters}
    results.setdefault("huggingface", [])
    results["github"] = []
    results["errors"] = {}

    # Discover registered provider models.
    for provider_name in adapters:

        try:
            result = await provider_manager.discover_from_provider(
                provider_name
            )

            if result["success"]:
                results[provider_name] = result["models"]

            else:
                error_key = (
                    "huggingface_inference"
                    if provider_name == "huggingface"
                    else provider_name
                )
                results["errors"][error_key] = result.get(
                    "error",
                    "Provider discovery failed.",
                )

        except Exception as error:
            error_key = (
                "huggingface_inference"
                if provider_name == "huggingface"
                else provider_name
            )
            results["errors"][error_key] = str(error)

    # Discover Hugging Face models.
    try:
        searched_models = await search_huggingface(
            query=query,
            limit=limit,
        )
        models_by_id = {
            item.get("model_id") or item.get("id"): item
            for item in searched_models
            if item.get("model_id") or item.get("id")
        }
        for item in results["huggingface"]:
            model_id = item.get("model_id") or item.get("id")
            if model_id:
                models_by_id[model_id] = {
                    **models_by_id.get(model_id, {}),
                    **item,
                }
        results["huggingface"] = list(models_by_id.values())

    except Exception as error:
        results["errors"]["huggingface_search"] = str(error)

    # Discover GitHub repositories separately.
    try:
        results["github"] = await search_github(
            query=f"{query} AI",
            limit=limit,
        )

    except Exception as error:
        results["errors"]["github"] = str(error)

    provider_counts = {name: len(results[name]) for name in adapters}
    runtime_kind_counts = {}
    for name, (kind, _) in adapters.items():
        runtime_kind_counts[kind] = runtime_kind_counts.get(kind, 0) + len(results[name])

    return {
        "query": query,
        "sources": results,
        "summary": {
            "provider_counts": provider_counts,
            "runtime_kind_counts": runtime_kind_counts,
            "registered_provider_count": len(adapters),
            "registered_model_count": sum(provider_counts.values()),
            "local_models": sum(len(results[name]) for name, (kind, _) in adapters.items() if kind == "local"),
            "huggingface_models": len(results["huggingface"]),
            "github_repositories": len(results["github"]),
        },
    }


async def sync_discovered_models(
    query: str = "AI",
    limit: int = 10,
    discovery_run_id: str | None = None,
):

    # 1. Capture the previous inventory BEFORE updating it.
    previous_models = model_repository.get_all_for_comparison()

    # 2. Discover current models.
    discovery = await discover_all(query, limit)
    sources = discovery["sources"]
    sources.setdefault("errors", {})
    sources.setdefault("github", [])

    models = []
    normalization_errors = {}

    adapters = provider_manager.inventory_sources()
    provider_types = {name: kind for name, (kind, _) in adapters.items() if name in sources}
    if "huggingface" in sources:
        provider_types.setdefault("huggingface", ProviderType.HUGGINGFACE)
    full_inventory = [name for name in provider_types if adapters.get(name, (None, False))[1]]
    previous_by_id = {model["model_id"]: model for model in previous_models}

    normalized_by_provider = {}

    # 3. Normalize discovered models.
    for provider, provider_type in provider_types.items():

        normalized, errors = normalize_items(
            items=sources.get(provider, []),
            provider=provider,
            provider_type=provider_type,
        )

        unique = {}
        duplicates = set()
        for model in normalized:
            if model.model_id in unique:
                duplicates.add(model.model_id)
                continue
            unique[model.model_id] = model
            previous = previous_by_id.get(model.model_id, {})
            metadata = previous.get("provider_metadata") or {}
            if metadata.get("pricing_source") == "operator_configured":
                model.cost_per_million_input_tokens = previous.get("cost_per_million_input_tokens")
                model.cost_per_million_output_tokens = previous.get("cost_per_million_output_tokens")
                for key in ("pricing_currency", "pricing_updated_at", "pricing_source"):
                    model.provider_metadata[key] = metadata.get(key)
            else:
                model.provider_metadata.pop("pricing_source", None)
            model.provider_metadata["inventory_source"] = provider
            model.provider_metadata["inventory_protocol"] = getattr(
                provider_manager.get_provider(provider), "provider_protocol", "unknown")
        for mid in duplicates:
            unique.pop(mid)
            errors.append("Duplicate deployment identity quarantined: " + mid)
        normalized = list(unique.values())
        normalized_by_provider[provider] = normalized
        models.extend(normalized)

        if errors:
            normalization_errors[provider] = errors

    # Quarantine deployment identities claimed by another provider before a
    # batch reaches persistence. Keep the existing owner and other providers'
    # independent records intact, and prevent a partial result from proving
    # completeness for the affected source.
    claims_by_id = {}
    for provider, provider_models in normalized_by_provider.items():
        for model in provider_models:
            claims_by_id.setdefault(model.model_id, set()).add(provider)
    identity_conflicts = []
    conflicted_by_provider = {}
    lookup = getattr(model_repository, "get", None)
    for provider, provider_models in normalized_by_provider.items():
        for model in provider_models:
            claimed_by = claims_by_id[model.model_id]
            existing = previous_by_id.get(model.model_id)
            if existing is None and callable(lookup):
                existing = lookup(model.model_id)
            existing_provider = existing.get("provider") if isinstance(existing, dict) else None
            if len(claimed_by) > 1 or (
                existing_provider is not None and existing_provider.casefold() != provider.casefold()
            ):
                conflict = {
                    "model_id": model.model_id,
                    "reported_by": sorted(claimed_by),
                    "existing_provider": existing_provider,
                    "state": "quarantined",
                }
                if conflict not in identity_conflicts:
                    identity_conflicts.append(conflict)
                for conflicting_provider in claimed_by:
                    conflicted_by_provider.setdefault(conflicting_provider, set()).add(model.model_id)

    if conflicted_by_provider:
        for provider, model_ids in conflicted_by_provider.items():
            normalized_by_provider[provider] = [
                model for model in normalized_by_provider[provider]
                if model.model_id not in model_ids
            ]
            normalization_errors.setdefault(provider, []).extend(
                f"Deployment identity conflict quarantined: {model_id}"
                for model_id in sorted(model_ids)
            )
        models = [model for provider_models in normalized_by_provider.values() for model in provider_models]

    # 4. Convert normalized records for comparison.
    current_models = [
        model.model_dump(mode="json")
        for model in models
    ]


    current_by_id = {
        model["model_id"]: model
        for model in current_models
    }

    # 5. Compare provider inventories independently.
    change_results = []
    skipped_providers = []

    for provider in provider_types:

        if provider not in sources:
            skipped_providers.append({
                "provider": provider,
                "reason": "Discovery source was not included in the result.",
            })
            continue

        if provider in sources["errors"]:
            skipped_providers.append({
                "provider": provider,
                "reason": "Discovery failed.",
            })
            continue

        if provider in normalization_errors:
            skipped_providers.append({
                "provider": provider,
                "reason": "Some model records failed normalization.",
            })
            continue

        provider_current = [
            model for model in current_models
            if model.get("provider") == provider
        ]

        provider_previous = [
            model for model in previous_models
            if model.get("provider") == provider
        ]

        if provider not in full_inventory:
            if not provider_current:
                skipped_providers.append({
                    "provider": provider,
                    "reason": (
                        "Search returned no current models; absence from a "
                        "query-scoped result does not indicate removal."
                    ),
                })
                continue

            current_provider_ids = {
                model["model_id"]
                for model in provider_current
            }
            provider_previous = [
                model
                for model in provider_previous
                if model["model_id"] in current_provider_ids
            ]

        comparison = model_change_detector.compare_many(
            previous_models=provider_previous,
            current_models=provider_current,
        )

        change_results.append({
            "provider": provider,
            **comparison,
        })

    # 6. Aggregate change statistics.
    change_summary = {
        "new_models": sum(
            item["new_models"] for item in change_results
        ),
        "updated_models": sum(
            item["updated_models"] for item in change_results
        ),
        "unchanged_models": sum(
            item["unchanged_models"] for item in change_results
        ),
        "removed_models": sum(
            item["removed_models"] for item in change_results
        ),
    }

    total_compared = sum(
        item["total_compared"] for item in change_results
    )

    removed_model_ids = [
        model_id
        for item in change_results
        for model_id in item["removed_model_ids"]
    ]

    # 7. Build permanent change-event records.
    change_events = []

    for provider_result in change_results:

        provider = provider_result["provider"]

        for change in provider_result["changes"]:

            model_id = change["model_id"]
            change_type = change["change_type"]

            if change_type == "new_model":

                change_events.append({
                    "model_id": model_id,
                    "provider": provider,
                    "change_type": "new_model",
                    "field_name": None,
                    "previous_value": None,
                    "new_value": current_by_id.get(model_id),
                    "discovery_run_id": discovery_run_id,
                    "description": (
                        f"New model discovered from {provider}."
                    ),
                })

            elif change_type == "updated_model":

                for field_name, values in change["changes"].items():

                    change_events.append({
                        "model_id": model_id,
                        "provider": provider,
                        "change_type": "updated_model",
                        "field_name": field_name,
                        "previous_value": values["before"],
                        "new_value": values["after"],
                        "discovery_run_id": discovery_run_id,
                        "description": (
                            f"Model {model_id} changed "
                            f"field '{field_name}'."
                        ),
                    })

    # Record removed models with their last known snapshots.
    for provider_result in change_results:

        provider = provider_result["provider"]

        for model_id in provider_result["removed_model_ids"]:

            change_events.append({
                "model_id": model_id,
                "provider": provider,
                "change_type": "removed_model",
                "field_name": None,
                "previous_value": previous_by_id.get(model_id),
                "new_value": None,
                "discovery_run_id": discovery_run_id,
                "description": (
                    f"Model {model_id} was no longer "
                    f"reported by {provider}."
                ),
            })

    # 8. Persist normalized model records before publishing them at runtime.
    persistence = model_repository.save_many(models)

    registered = model_registry.register_many(models)

    deactivated_by_provider = {}
    for provider in full_inventory:
        if (
            provider not in sources
            or provider in sources["errors"]
            or provider in normalization_errors
        ):
            continue

        seen_model_ids = {
            model.model_id
            for model in normalized_by_provider[provider]
        }
        deactivated_ids = model_repository.deactivate_missing_for_provider(
            provider=provider,
            seen_model_ids=seen_model_ids,
        )
        deactivated_by_provider[provider] = deactivated_ids

        for model_id in deactivated_ids:
            model_registry.remove(model_id)

    persistence["deactivated_by_provider"] = deactivated_by_provider

    inventory_reconciliation = {}
    for provider in provider_types:
        runtime_kind, declared_complete = adapters.get(provider, ("unknown", False))
        adapter = provider_manager.get_provider(provider)
        included = provider in sources
        discovery_failed = provider in sources.get("errors", {})
        normalization_failed = provider in normalization_errors
        if provider in conflicted_by_provider:
            state = "identity_conflict"
        elif not included:
            state = "source_skipped"
        elif discovery_failed:
            state = "discovery_failed"
        elif normalization_failed:
            state = "normalization_incomplete"
        elif declared_complete:
            state = "complete_reconciled"
        else:
            state = "partial_preserved"
        inventory_reconciliation[provider] = {
            "provider": provider,
            "protocol": getattr(adapter, "provider_protocol", "unknown") if adapter else "unknown",
            "runtime_kind": runtime_kind,
            "complete_inventory_declared": bool(declared_complete),
            "state": state,
            "model_count": len(normalized_by_provider.get(provider, [])),
            "deactivated_model_ids": list(deactivated_by_provider.get(provider, [])),
        }

    # 9. Persist permanent change events.
    change_event_persistence = {
        "inserted": 0,
        "total": model_change_repository.count(),
    }

    change_event_error = None

    try:
        change_event_persistence = model_change_repository.save_many(
            change_events
        )

    except Exception as error:
        change_event_error = str(error)

    # 10. Process alerts only after change events are persisted.
    alert_processing = {
        "events_processed": 0,
        "alerts_created": 0,
        "alerts_skipped": 0,
        "results": [],
        "reason": None,
    }

    alert_error = None

    if change_event_error:
        alert_processing["reason"] = (
            "Alert processing skipped because change-event persistence failed."
        )

    elif not discovery_run_id:
        alert_processing["reason"] = (
            "No discovery run ID supplied. Automatic alert processing skipped."
        )

    else:
        try:
            run_events = model_change_repository.list_by_run_id(
                discovery_run_id
            )

            alert_processing = model_change_alert_engine.process_many(
                run_events
            )

        except Exception as error:
            alert_error = str(error)

    # 11. Return discovery, change detection and alert results.
    return {
        "status": "completed",
        "query": query,
        "models_processed": len(registered),
        "registry_total": model_registry.count(),
        "persistence": persistence,
        "change_event_persistence": change_event_persistence,
        "change_event_error": change_event_error,
        "alert_processing": alert_processing,
        "alert_error": alert_error,
        "source_summary": {
            **discovery["summary"],
            "provider_inventory": inventory_reconciliation,
        },
        "inventory_reconciliation": inventory_reconciliation,
        "identity_conflicts": identity_conflicts,
        "github_repositories_discovered": len(sources["github"]),
        "discovery_errors": sources["errors"],
        "normalization_errors": normalization_errors,
        "change_detection": {
            "total_compared": total_compared,
            **change_summary,
            "removed_model_ids": removed_model_ids,
            "providers": change_results,
            "skipped_providers": skipped_providers,
        },
        "models": [
            model.model_dump(mode="json")
            for model in registered
        ],
    }


