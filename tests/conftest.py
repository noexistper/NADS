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

    monkeypatch.setattr(
        provider_manager_module, "financial_policy_repository", TestPolicy()
    )
