
import asyncio
from types import SimpleNamespace

from app.discovery import discovery_service
from app.intelligence.model_registry import ModelRegistry
from app.schemas.model import ModelRecord, ModelStatus, ProviderType


class FakeModelRepository:

    def __init__(self):
        self.models = {}

    def get_all_for_comparison(self):
        return [
            model
            for model in self.models.values()
            if model.get("is_active", True)
        ]

    def get(self, model_id):
        return self.models.get(model_id)

    def save_many(self, models):
        inserted = 0
        updated = 0

        for model in models:
            data = model.model_dump(mode="json")

            if data["model_id"] in self.models:
                updated += 1
            else:
                inserted += 1

            data["is_active"] = True
            self.models[data["model_id"]] = data

        return {
            "inserted": inserted,
            "updated": updated,
            "processed": inserted + updated,
            "total": len(self.models),
        }


    def deactivate_missing_for_provider(self, provider, seen_model_ids):
        deactivated = []
        for model_id, model in self.models.items():
            if (
                model["provider"] == provider
                and model.get("is_active", True)
                and model_id not in seen_model_ids
            ):
                model["is_active"] = False
                deactivated.append(model_id)
        return deactivated


def test_discovery_summary_uses_registered_provider_ids_without_fixed_provider_fields(monkeypatch):
    inventory = {
        "private-runtime-alpha": [{"model_id": "alpha-unknown-17"}],
        "future-runtime-beta": [{"model_id": "beta-unknown-29"}, {"model_id": "beta-unknown-30"}],
    }
    sources = {
        "private-runtime-alpha": ("custom-local-runtime", True),
        "future-runtime-beta": ("private-inference-fabric", False),
    }
    monkeypatch.setattr(discovery_service.provider_manager, "inventory_sources", lambda: sources)

    async def discover(provider_name):
        return {"success": True, "models": inventory[provider_name]}

    async def empty_search(*args, **kwargs):
        return []

    monkeypatch.setattr(discovery_service.provider_manager, "discover_from_provider", discover)
    monkeypatch.setattr(discovery_service, "search_huggingface", empty_search)
    monkeypatch.setattr(discovery_service, "search_github", empty_search)

    summary = asyncio.run(discovery_service.discover_all("custom objective", 12))["summary"]
    assert summary["provider_counts"] == {
        "private-runtime-alpha": 1, "future-runtime-beta": 2,
    }
    assert summary["runtime_kind_counts"] == {
        "custom-local-runtime": 1, "private-inference-fabric": 2,
    }
    assert summary["registered_provider_count"] == 2
    assert summary["registered_model_count"] == 3
    assert not {"openai_models", "anthropic_models", "gemini_models"} & set(summary)


class FakeChangeRepository:

    def __init__(self):
        self.events = []
        self.next_id = 1

    def count(self):
        return len(self.events)

    def save_many(self, events):
        inserted = 0

        for event in events:
            stored = {
                **event,
                "id": self.next_id,
            }

            self.next_id += 1
            self.events.append(stored)
            inserted += 1

        return {
            "inserted": inserted,
            "total": len(self.events),
        }

    def list_by_run_id(self, run_id):
        return [
            event.copy()
            for event in self.events
            if event.get("discovery_run_id") == run_id
        ]


class FakeAlertRepository:

    def __init__(self):
        self.alerts = {}
        self.next_id = 1

    def create_alert(self, **kwargs):
        event_id = kwargs["event_id"]

        if event_id in self.alerts:
            return {
                "created": False,
                "reason": "Alert already exists.",
                "alert": self.alerts[event_id],
            }

        alert = {
            **kwargs,
            "id": self.next_id,
            "status": "unread",
        }

        self.next_id += 1
        self.alerts[event_id] = alert

        return {
            "created": True,
            "reason": None,
            "alert": alert,
        }


def test_discovery_to_alert_pipeline(monkeypatch):

    model_repository = FakeModelRepository()
    change_repository = FakeChangeRepository()
    alert_repository = FakeAlertRepository()

    registry = ModelRegistry()

    monkeypatch.setattr(
        discovery_service,
        "model_repository",
        model_repository,
    )

    monkeypatch.setattr(
        discovery_service,
        "model_change_repository",
        change_repository,
    )

    monkeypatch.setattr(
        discovery_service,
        "model_registry",
        registry,
    )

    monkeypatch.setattr(
        "app.intelligence.alert_engine.model_alert_repository",
        alert_repository,
    )

    current_model = {
        "id": "test-model",
        "name": "Test Model",
        "status": "available",
        "capabilities": {
            "coding": True,
            "vision": False,
        },
    }
    ollama_inventory = [current_model]

    async def fake_discover_all(query="AI", limit=10):

        return {
            "query": query,
            "sources": {
                "ollama": list(ollama_inventory),
                "openai": [],
                "huggingface": [],
                "github": [],
                "errors": {},
            },
            "summary": {
                "local_models": 1,
                "openai_models": 0,
                "huggingface_models": 0,
                "github_repositories": 0,
            },
        }

    monkeypatch.setattr(
        discovery_service,
        "discover_all",
        fake_discover_all,
    )

    # First discovery: model should be classified as new.
    first_result = asyncio.run(
        discovery_service.sync_discovered_models(
            query="test",
            limit=1,
            discovery_run_id="integration-run-1",
        )
    )

    assert first_result["status"] == "completed"
    assert first_result["models_processed"] == 1
    assert first_result["change_detection"]["new_models"] == 1
    assert first_result["change_event_persistence"]["inserted"] == 1
    assert first_result["alert_processing"]["alerts_created"] == 1

    first_alert = list(alert_repository.alerts.values())[0]

    assert first_alert["importance"] == "high"
    assert first_alert["status"] == "unread"

    # Second discovery: vision capability changes.
    current_model["capabilities"]["vision"] = True

    second_result = asyncio.run(
        discovery_service.sync_discovered_models(
            query="test",
            limit=1,
            discovery_run_id="integration-run-2",
        )
    )

    assert second_result["status"] == "completed"
    assert second_result["change_detection"]["updated_models"] == 1
    assert second_result["change_event_persistence"]["inserted"] == 1
    assert second_result["alert_processing"]["alerts_created"] == 1

    # Verify the second alert is critical.
    alerts = list(alert_repository.alerts.values())

    assert len(alerts) == 2
    assert alerts[1]["importance"] == "critical"
    assert alerts[1]["importance_score"] == 5

    # Verify the registry contains the updated capability.
    stored_model = registry.get("ollama:test-model")

    assert stored_model is not None
    assert stored_model.capabilities.vision is True
    assert stored_model.status == ModelStatus.AVAILABLE

    # Verify both discovery runs produced permanent change events.
    assert len(change_repository.events) == 2

    # A successful full Ollama inventory can deactivate a removed model.
    ollama_inventory.clear()

    third_result = asyncio.run(
        discovery_service.sync_discovered_models(
            query="test",
            limit=1,
            discovery_run_id="integration-run-3",
        )
    )

    assert third_result["change_detection"]["removed_models"] == 1
    assert third_result["persistence"]["deactivated_by_provider"]["ollama"] == [
        "ollama:test-model"
    ]
    assert model_repository.models["ollama:test-model"]["is_active"] is False
    assert registry.get("ollama:test-model") is None


def test_unknown_adapter_inventory_is_open_and_only_complete_sources_can_remove(monkeypatch):
    repository = FakeModelRepository()
    changes = FakeChangeRepository()
    alerts = FakeAlertRepository()
    registry = ModelRegistry()
    inventory = [{"model_id": "private-axis-v3", "name": "Axis", "status": "available",
                  "capabilities": {"spatial_projection_v9": True}}]
    complete = False

    monkeypatch.setattr(discovery_service, "model_repository", repository)
    monkeypatch.setattr(discovery_service, "model_change_repository", changes)
    monkeypatch.setattr(discovery_service, "model_registry", registry)
    monkeypatch.setattr(discovery_service.provider_manager, "inventory_sources",
                        lambda: {"future-sensor-net": ("private-runtime-kind", complete)})
    monkeypatch.setattr(
        discovery_service.provider_manager, "get_provider",
        lambda _name: SimpleNamespace(provider_protocol="private-wire-v23"),
    )
    monkeypatch.setattr("app.intelligence.alert_engine.model_alert_repository", alerts)

    async def discovered(query="AI", limit=10):
        return {"query": query,
                "sources": {"future-sensor-net": list(inventory), "errors": {}},
                "summary": {"provider_counts": {"future-sensor-net": len(inventory)}}}

    monkeypatch.setattr(discovery_service, "discover_all", discovered)
    first = asyncio.run(discovery_service.sync_discovered_models(discovery_run_id="private-1"))
    first_provenance = first["inventory_reconciliation"]["future-sensor-net"]
    assert first_provenance["protocol"] == "private-wire-v23"
    assert first_provenance["runtime_kind"] == "private-runtime-kind"
    assert first_provenance["state"] == "partial_preserved"
    assert first["source_summary"]["provider_inventory"]["future-sensor-net"] == first_provenance
    model_id = "future-sensor-net:private-axis-v3"
    registered = registry.get(model_id)
    assert registered and registered.provider_type == "private-runtime-kind"
    assert registered.status == ModelStatus.DISCOVERED
    assert registered.capabilities.spatial_projection_v9 is True
    assert registered.capability_evidence["spatial_projection_v9"] == "declared"
    assert registered.provider_metadata["inventory_source"] == "future-sensor-net"

    persisted = repository.models[model_id]
    persisted["cost_per_million_input_tokens"] = 0.12
    persisted["cost_per_million_output_tokens"] = 0.34
    persisted["provider_metadata"].update({
        "pricing_source": "operator_configured", "pricing_currency": "USD",
    })
    asyncio.run(discovery_service.sync_discovered_models(discovery_run_id="private-priced"))
    assert repository.models[model_id]["cost_per_million_input_tokens"] == 0.12
    assert repository.models[model_id]["cost_per_million_output_tokens"] == 0.34
    assert repository.models[model_id]["provider_metadata"]["pricing_source"] == "operator_configured"

    inventory.clear()
    result = asyncio.run(discovery_service.sync_discovered_models(discovery_run_id="private-2"))
    assert result["change_detection"]["removed_models"] == 0
    assert result["inventory_reconciliation"]["future-sensor-net"]["state"] == "partial_preserved"
    assert result["inventory_reconciliation"]["future-sensor-net"]["deactivated_model_ids"] == []
    assert repository.models[model_id]["is_active"] is True

    complete = True
    result = asyncio.run(discovery_service.sync_discovered_models(discovery_run_id="private-3"))
    assert result["change_detection"]["removed_models"] == 1
    assert result["inventory_reconciliation"]["future-sensor-net"]["state"] == "complete_reconciled"
    assert result["inventory_reconciliation"]["future-sensor-net"]["deactivated_model_ids"] == [model_id]
    assert repository.models[model_id]["is_active"] is False
    assert registry.get(model_id) is None


def test_conflicting_provider_identity_is_quarantined_and_durably_reported(monkeypatch):
    repository = FakeModelRepository()
    changes = FakeChangeRepository()
    registry = ModelRegistry()
    existing = ModelRecord(
        model_id="future-sensor-net:shared-deployment", name="Existing owner",
        provider="owner-runtime", provider_type="custom", status=ModelStatus.AVAILABLE,
    )
    repository.models[existing.model_id] = {**existing.model_dump(mode="json"), "is_active": True}
    registry.register(existing)
    monkeypatch.setattr(discovery_service, "model_repository", repository)
    monkeypatch.setattr(discovery_service, "model_change_repository", changes)
    monkeypatch.setattr(discovery_service, "model_registry", registry)
    monkeypatch.setattr(
        discovery_service.provider_manager, "inventory_sources",
        lambda: {"future-sensor-net": ("custom", True)},
    )
    monkeypatch.setattr(
        discovery_service.provider_manager, "get_provider",
        lambda _name: SimpleNamespace(provider_protocol="private-wire-v23"),
    )

    async def discovered(query="AI", limit=10):
        return {
            "query": query,
            "sources": {"future-sensor-net": [{"model_id": "shared-deployment"}], "errors": {}},
            "summary": {"provider_counts": {"future-sensor-net": 1}},
        }

    monkeypatch.setattr(discovery_service, "discover_all", discovered)
    result = asyncio.run(discovery_service.sync_discovered_models(discovery_run_id="identity-conflict"))

    assert result["identity_conflicts"] == [{
        "model_id": existing.model_id, "reported_by": ["future-sensor-net"],
        "existing_provider": "owner-runtime", "state": "quarantined",
    }]
    assert result["inventory_reconciliation"]["future-sensor-net"]["state"] == "identity_conflict"
    assert result["persistence"]["processed"] == 0
    assert repository.models[existing.model_id]["provider"] == "owner-runtime"
    assert repository.models[existing.model_id]["is_active"] is True
    assert registry.get(existing.model_id).provider == "owner-runtime"


def test_huggingface_query_absence_does_not_deactivate_inventory(monkeypatch):
    model_repository = FakeModelRepository()
    change_repository = FakeChangeRepository()
    alert_repository = FakeAlertRepository()
    registry = ModelRegistry()
    huggingface_inventory = [
        {
            "model_id": "org/example-model",
            "name": "Example Model",
            "task": "text-generation",
        }
    ]

    monkeypatch.setattr(
        discovery_service,
        "model_repository",
        model_repository,
    )
    monkeypatch.setattr(
        discovery_service,
        "model_change_repository",
        change_repository,
    )
    monkeypatch.setattr(discovery_service, "model_registry", registry)
    monkeypatch.setattr(
        "app.intelligence.alert_engine.model_alert_repository",
        alert_repository,
    )

    async def fake_discover_all(query="AI", limit=10):
        return {
            "query": query,
            "sources": {
                "ollama": [],
                "openai": [],
                "huggingface": list(huggingface_inventory),
                "github": [],
                "errors": {},
            },
            "summary": {
                "local_models": 0,
                "openai_models": 0,
                "huggingface_models": len(huggingface_inventory),
                "github_repositories": 0,
            },
        }

    monkeypatch.setattr(discovery_service, "discover_all", fake_discover_all)

    asyncio.run(
        discovery_service.sync_discovered_models(
            query="first search",
            discovery_run_id="huggingface-run-1",
        )
    )
    huggingface_inventory.clear()

    result = asyncio.run(
        discovery_service.sync_discovered_models(
            query="second search",
            discovery_run_id="huggingface-run-2",
        )
    )

    model_id = "huggingface:org/example-model"
    assert result["change_detection"]["removed_models"] == 0
    assert model_repository.models[model_id]["is_active"] is True
    assert registry.get(model_id) is not None


def test_failed_full_inventory_does_not_deactivate_models(monkeypatch):
    model_repository = FakeModelRepository()
    change_repository = FakeChangeRepository()
    registry = ModelRegistry()
    existing_model = ModelRecord(
        model_id="ollama:existing-model",
        name="Existing Model",
        provider="ollama",
        provider_type=ProviderType.LOCAL,
        status=ModelStatus.AVAILABLE,
    )
    model_repository.models[existing_model.model_id] = {
        **existing_model.model_dump(mode="json"),
        "is_active": True,
    }
    registry.register(existing_model)

    monkeypatch.setattr(
        discovery_service,
        "model_repository",
        model_repository,
    )
    monkeypatch.setattr(
        discovery_service,
        "model_change_repository",
        change_repository,
    )
    monkeypatch.setattr(discovery_service, "model_registry", registry)

    async def failed_discovery(query="AI", limit=10):
        return {
            "query": query,
            "sources": {
                "ollama": [],
                "openai": [],
                "huggingface": [],
                "github": [],
                "errors": {"ollama": "Provider unavailable."},
            },
            "summary": {
                "local_models": 0,
                "openai_models": 0,
                "huggingface_models": 0,
                "github_repositories": 0,
            },
        }

    monkeypatch.setattr(discovery_service, "discover_all", failed_discovery)

    result = asyncio.run(
        discovery_service.sync_discovered_models(
            query="test",
            discovery_run_id="failed-inventory-run",
        )
    )

    assert "ollama" not in result["persistence"]["deactivated_by_provider"]
    assert model_repository.models["ollama:existing-model"]["is_active"] is True
    assert registry.get("ollama:existing-model") is not None
