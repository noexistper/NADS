import asyncio

import app.services.discovery_scheduler as scheduler_module
from app.services.discovery_scheduler import DiscoveryScheduler


class FakeHistoryRepository:
    def __init__(self, is_successful, errors):
        self.is_successful = is_successful
        self.errors = errors

    def create_run(self, query, trigger_type):
        return "test-run"

    def complete_run(self, run_id, result, started_at):
        return {
            "run_id": run_id,
            "is_successful": self.is_successful,
            "errors": self.errors,
        }

    def fail_run(self, run_id, error_message):
        return None


def discovery_result():
    return {
        "models_processed": 0,
        "persistence": {"inserted": 0, "updated": 0},
        "change_event_persistence": {"inserted": 0},
        "change_detection": {},
        "alert_processing": {"alerts_created": 0},
        "source_summary": {},
        "discovery_errors": {},
        "normalization_errors": {},
        "change_event_error": None,
        "alert_error": None,
    }


def test_partial_discovery_failure_does_not_update_last_success(monkeypatch):
    scheduler = DiscoveryScheduler()
    monkeypatch.setattr(
        scheduler_module,
        "discovery_history_repository",
        FakeHistoryRepository(
            is_successful=False,
            errors={"discovery": {"openai": "unavailable"}},
        ),
    )

    async def fake_sync_discovered_models(**kwargs):
        return discovery_result()

    monkeypatch.setattr(
        scheduler_module,
        "sync_discovered_models",
        fake_sync_discovered_models,
    )

    result = asyncio.run(scheduler.run_discovery())

    assert result is not None
    assert scheduler.last_success is None
    assert scheduler.last_error == "Discovery completed with errors in: discovery."


def test_successful_discovery_updates_last_success_and_clears_error(monkeypatch):
    scheduler = DiscoveryScheduler()
    scheduler.last_error = "previous failure"
    monkeypatch.setattr(
        scheduler_module,
        "discovery_history_repository",
        FakeHistoryRepository(is_successful=True, errors={}),
    )

    async def fake_sync_discovered_models(**kwargs):
        return discovery_result()

    monkeypatch.setattr(
        scheduler_module,
        "sync_discovered_models",
        fake_sync_discovered_models,
    )

    asyncio.run(scheduler.run_discovery())

    assert scheduler.last_success is not None
    assert scheduler.last_error is None
