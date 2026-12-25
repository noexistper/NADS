import importlib
import os
import uuid

import pytest


os.environ["PYTHON_DOTENV_DISABLED"] = "true"


@pytest.fixture(autouse=True)
def allow_deterministic_external_provider_fixtures(monkeypatch):
    """Keep mocked adapter tests offline; financial policy is tested separately."""
    provider_manager_module = importlib.import_module("app.providers.provider_manager")

    class TestPolicy:
        def get_policy(self):
            return {
                "external_execution_enabled": True,
                "max_spend_usd": 1_000_000.0,
                "spent_usd": 0.0,
                "reserved_usd": 0.0,
                "remaining_usd": 1_000_000.0,
            }

        def reserve(self, **kwargs):
            return uuid.uuid4().hex

        def settle(self, reservation_id, amount_usd, basis):
            return {"remaining_usd": 1_000_000.0}

    class TestSelectionPolicy:
        def get_policy(self, owner_id=None):
            return {
                "selection_mode": "authorized_auto",
                "allowed_provider_names": [],
                "preferred_model_ids": [],
                "pinned_model_ids": [],
                "excluded_model_ids": [],
                "local_only": False,
            }

        def permission_reason(self, **kwargs):
            return None

    monkeypatch.setattr(
        provider_manager_module, "financial_policy_repository", TestPolicy()
    )
    # Mocked provider fixtures must not write accounting rows to the developer database.
    monkeypatch.setattr(
        provider_manager_module.ProviderManager, "_record_minimal_usage", lambda *args, **kwargs: None,
    )
    selection_module = importlib.import_module("app.database.model_selection_policy_repository")
    selection_policy = TestSelectionPolicy()
    monkeypatch.setattr(provider_manager_module, "model_selection_policy_repository", selection_policy)
    monkeypatch.setattr(selection_module, "model_selection_policy_repository", selection_policy)
    allocator_module = importlib.import_module("app.intelligence.model_allocator")
    monkeypatch.setattr(allocator_module.model_allocator, "selection_policy_repository", selection_policy)
    monkeypatch.setattr(allocator_module, "model_selection_policy_repository", selection_policy)
    for module_name in ("app.api.models", "app.api.intelligence", "app.api.agents"):
        module = importlib.import_module(module_name)
        monkeypatch.setattr(module, "model_selection_policy_repository", selection_policy)
    evaluation_api = importlib.import_module("app.api.evaluation")

    class TestEvaluationRepository:
        def record(self, model_id, evaluation, method="evidence_based"):
            return {"event_id": 1, "changed": True}

        def list_for_model(self, model_id, limit=50, before_id=None):
            return []

    monkeypatch.setattr(evaluation_api, "model_evaluation_repository", TestEvaluationRepository())
