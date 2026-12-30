
import pytest

from datetime import datetime, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.connection import Base
from app.database.models import model_record
from app.database.models import discovery_history
from app.database.models import model_change_event
from app.database.models import model_alert
from app.database.models import benchmark_run
from app.database.models import execution_history

from app.database.model_repository import ModelRepository
from app.database.discovery_history_repository import (
    DiscoveryHistoryRepository,
)
from app.database.model_change_repository import ModelChangeRepository
from app.database.model_alert_repository import ModelAlertRepository
from app.database.benchmark_repository import BenchmarkRepository
from app.database.execution_history_repository import (
    ExecutionHistoryEvidenceReader,
)
from app.database.models.execution_history import ExecutionHistory

from app.schemas.model import (
    ModelRecord,
    ModelCapabilities,
    ModelMetadata,
    ProviderType,
    ModelStatus,
)

@pytest.fixture
def test_database(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    Base.metadata.create_all(bind=engine)

    # Redirect every repository to the isolated test database.
    repository_modules = [
        model_record,
        discovery_history,
        model_change_event,
        model_alert,
        benchmark_run,
    ]

    # Patch the actual repository modules.
    import app.database.model_repository as model_repo_module
    import app.database.discovery_history_repository as history_repo_module
    import app.database.model_change_repository as change_repo_module
    import app.database.model_alert_repository as alert_repo_module
    import app.database.benchmark_repository as benchmark_repo_module
    import app.database.execution_history_repository as execution_history_repo_module

    repository_modules = [
        model_repo_module,
        history_repo_module,
        change_repo_module,
        alert_repo_module,
        benchmark_repo_module,
        execution_history_repo_module,
    ]

    for module in repository_modules:
        monkeypatch.setattr(
            module,
            "SessionLocal",
            TestingSessionLocal,
        )
        monkeypatch.setattr(
            module,
            "create_database",
            lambda: None,
        )

    yield TestingSessionLocal

    engine.dispose()

def create_test_model():
    return ModelRecord(
        model_id="test:database-model",
        name="Database Test Model",
        provider="test",
        provider_type=ProviderType.CLOUD,
        status=ModelStatus.DISCOVERED,
        capabilities=ModelCapabilities(
            coding=True,
            vision=True,
        ),
        metadata=ModelMetadata(
            context_length=8192,
            parameter_size="7B",
            quantization="Q4_K_M",
        ),
        api_endpoint="https://models.example.test/v1",
        cost_per_million_input_tokens=0.25,
        cost_per_million_output_tokens=0.75,
        provider_metadata={
            "downloads": 1000,
        },
        capability_evidence={
            "coding": "declared",
            "vision": "verified",
        },
        tags=["test", "database"],
    )

def test_model_insert_and_retrieve(test_database):
    repository = ModelRepository()

    result = repository.save_many([
        create_test_model()
    ])

    assert result["inserted"] == 1
    assert result["updated"] == 0

    stored = repository.get("test:database-model")

    assert stored is not None
    assert stored["name"] == "Database Test Model"
    assert stored["capabilities"]["coding"] is True
    assert stored["capabilities"]["vision"] is True
    assert stored["capability_evidence"]["vision"] == "verified"
    assert stored["provider_metadata"]["downloads"] == 1000
    assert stored["api_endpoint"] == "https://models.example.test/v1"
    assert stored["cost_per_million_input_tokens"] == 0.25
    assert stored["cost_per_million_output_tokens"] == 0.75


def test_model_repository_lists_retired_records_without_reactivating_them(test_database):
    repository = ModelRepository()
    retired = create_test_model().model_copy(update={
        "model_id": "custom:retired-private-r8", "provider": "custom",
        "name": "Retired private R8",
    })
    other = create_test_model().model_copy(update={
        "model_id": "other:retired-private-r8", "provider": "other",
    })
    repository.save_many([retired, other])
    assert repository.deactivate(retired.model_id, provider="custom")
    assert repository.deactivate(other.model_id, provider="other")

    records = repository.list_inactive(provider="custom", limit=10)
    assert [item["model_id"] for item in records] == [retired.model_id]
    assert records[0]["is_active"] is False
    assert repository.get(retired.model_id)["is_active"] is False

    with pytest.raises(ValueError, match="Inactive model limit"):
        repository.list_inactive(limit=0)

def test_model_update_does_not_duplicate_record(test_database):
    repository = ModelRepository()

    repository.save_many([create_test_model()])

    updated_model = create_test_model()
    updated_model.name = "Updated Database Model"

    result = repository.save_many([updated_model])

    assert result["inserted"] == 0
    assert result["updated"] == 1
    assert repository.count() == 1

    stored = repository.get("test:database-model")

    assert stored["name"] == "Updated Database Model"


def test_model_deactivation_preserves_record_and_excludes_active_inventory(test_database):
    repository = ModelRepository()
    model = create_test_model()
    repository.save_many([model])

    assert repository.deactivate(model.model_id, provider=model.provider) is True
    stored = repository.get(model.model_id)
    assert stored is not None
    assert stored["is_active"] is False
    assert repository.list_all(provider=model.provider, limit=100) == []
    assert repository.count(include_inactive=True) == 1
    assert repository.deactivate(model.model_id, provider=model.provider) is False

def test_model_comparison_data_is_preserved(test_database):
    repository = ModelRepository()

    repository.save_many([create_test_model()])

    models = repository.get_all_for_comparison()

    assert len(models) == 1
    assert models[0]["model_id"] == "test:database-model"
    assert models[0]["provider"] == "test"
    assert models[0]["provider_type"] == "cloud"
    assert models[0]["capability_evidence"]["coding"] == "declared"
    assert models[0]["api_endpoint"] == "https://models.example.test/v1"
    assert models[0]["cost_per_million_input_tokens"] == 0.25
    assert models[0]["cost_per_million_output_tokens"] == 0.75


def test_open_vocabulary_capabilities_survive_registry_persistence(test_database):
    repository = ModelRepository()
    model = create_test_model().model_copy(
        update={
            "model_id": "private-runtime:forecast-r17",
            "provider_type": "private-inference-network",
            "capabilities": ModelCapabilities(
                trajectory_forecasting=True,
                robotics_navigation=True,
            ),
            "capability_evidence": {
                "trajectory_forecasting": "verified",
                "robotics_navigation": "declared",
            },
        }
    )
    repository.save_many([model])

    loaded = repository.load_active_models()[0]

    assert loaded.provider_type == "private-inference-network"
    assert loaded.capabilities.model_dump()["trajectory_forecasting"] is True
    assert loaded.capability_evidence["robotics_navigation"] == "declared"


def test_malformed_persisted_model_does_not_break_reads_or_registry_hydration(
    test_database,
):
    repository = ModelRepository()
    valid_model = create_test_model()
    invalid_model = create_test_model().model_copy(
        update={
            "model_id": "test:malformed-model",
            "name": "Malformed Model",
        }
    )
    repository.save_many([valid_model, invalid_model])

    with test_database() as db:
        record = db.query(model_record.StoredModel).filter_by(
            model_id="test:malformed-model"
        ).one()
        record.capabilities = "{invalid-json"
        db.commit()

    loaded = repository.load_active_models()

    assert [model.model_id for model in loaded] == ["test:database-model"]
    assert repository.get("test:malformed-model") is None
    assert [model["model_id"] for model in repository.list_all()] == [
        "test:database-model"
    ]
    assert [model["model_id"] for model in repository.get_all_for_comparison()] == [
        "test:database-model"
    ]

def test_active_models_can_be_loaded_and_removed_models_reactivated(
    test_database,
):
    repository = ModelRepository()
    active_model = create_test_model()
    removed_model = create_test_model().model_copy(
        update={
            "model_id": "test:removed-model",
            "name": "Removed Model",
        }
    )
    repository.save_many([active_model, removed_model])

    loaded = repository.load_active_models()

    assert {model.model_id for model in loaded} == {
        "test:database-model",
        "test:removed-model",
    }
    assert loaded[0].api_endpoint == "https://models.example.test/v1"

    deactivated = repository.deactivate_missing_for_provider(
        provider="test",
        seen_model_ids={"test:database-model"},
    )

    assert deactivated == ["test:removed-model"]
    assert [model.model_id for model in repository.load_active_models()] == [
        "test:database-model"
    ]
    assert repository.get("test:removed-model")["is_active"] is False
    assert repository.count() == 1
    assert repository.count(include_inactive=True) == 2

    repository.save_many([removed_model])

    assert repository.get("test:removed-model")["is_active"] is True
    assert repository.count() == 2

def test_discovery_history_lifecycle(test_database):
    repository = DiscoveryHistoryRepository()

    run_id = repository.create_run(
        query="AI",
        trigger_type="manual",
    )

    running = repository.get(run_id)

    assert running is not None
    assert running["status"] == "running"

    started_at = datetime.fromisoformat(
        running["started_at"]
    )

    result = repository.complete_run(
        run_id=run_id,
        started_at=started_at,
        result={
            "models_processed": 5,
            "persistence": {
                "inserted": 3,
                "updated": 2,
            },
            "source_summary": {
                "github_repositories": 1,
                "provider_inventory": {
                    "private-runtime": {
                        "protocol": "wire-v9", "runtime_kind": "custom-local",
                        "complete_inventory_declared": False, "state": "partial_preserved",
                        "model_count": 2, "deactivated_model_ids": [],
                    },
                },
            },
            "discovery_errors": {},
            "normalization_errors": {},
        },
    )

    assert result["status"] == "completed"
    assert result["models_discovered"] == 5
    assert result["models_inserted"] == 3
    assert result["models_updated"] == 2
    assert result["github_repositories"] == 1
    assert result["source_summary"]["provider_inventory"]["private-runtime"]["state"] == "partial_preserved"
    assert result["is_successful"] is True

def test_discovery_failure_is_persisted(test_database):
    repository = DiscoveryHistoryRepository()

    run_id = repository.create_run(
        query="AI",
        trigger_type="manual",
    )

    result = repository.fail_run(
        run_id,
        "Test discovery failure",
    )

    assert result is not None
    assert result["status"] == "failed"
    assert result["is_successful"] is False
    assert result["error_message"] == "Test discovery failure"

def test_discovery_run_records_change_and_alert_errors(test_database):
    repository = DiscoveryHistoryRepository()
    run_id = repository.create_run(query="AI")
    run = repository.get(run_id)

    result = repository.complete_run(
        run_id=run_id,
        started_at=datetime.fromisoformat(run["started_at"]),
        result={
            "models_processed": 1,
            "persistence": {"inserted": 1, "updated": 0},
            "source_summary": {},
            "discovery_errors": {},
            "normalization_errors": {},
            "change_event_error": "event storage unavailable",
            "alert_error": "alert storage unavailable",
        },
    )

    assert result["status"] == "completed"
    assert result["is_successful"] is False
    assert result["errors"]["change_events"] == "event storage unavailable"
    assert result["errors"]["alerts"] == "alert storage unavailable"

def test_change_events_are_persisted(test_database):
    repository = ModelChangeRepository()

    result = repository.save_many([
        {
            "model_id": "test:model",
            "provider": "test",
            "change_type": "updated_model",
            "field_name": "capabilities",
            "previous_value": {"vision": False},
            "new_value": {"vision": True},
            "discovery_run_id": "test-run-1",
            "description": "Vision capability added.",
        }
    ])

    assert result["inserted"] == 1
    assert result["total"] == 1

    events = repository.list_by_run_id("test-run-1")

    assert len(events) == 1
    assert events[0]["model_id"] == "test:model"
    assert events[0]["previous_value"] == {"vision": False}
    assert events[0]["new_value"] == {"vision": True}

def test_change_event_filters_work(test_database):
    repository = ModelChangeRepository()

    repository.save_many([
        {
            "model_id": "test:model-a",
            "provider": "test",
            "change_type": "new_model",
        },
        {
            "model_id": "test:model-b",
            "provider": "ollama",
            "change_type": "updated_model",
        },
    ])

    filtered = repository.list_all(
        provider="ollama",
        change_type="updated_model",
    )

    assert len(filtered) == 1
    assert filtered[0]["model_id"] == "test:model-b"
    page_two = repository.list_all(limit=1, offset=1)
    assert page_two[0]["model_id"] == "test:model-a"

def test_alert_creation_and_retrieval(test_database):
    change_repository = ModelChangeRepository()
    alert_repository = ModelAlertRepository()

    change_repository.save_many([
        {
            "model_id": "test:alert-model",
            "provider": "test",
            "change_type": "updated_model",
            "field_name": "capabilities",
            "previous_value": {"vision": False},
            "new_value": {"vision": True},
        }
    ])

    event = change_repository.list_all()[0]

    result = alert_repository.create_alert(
        event_id=event["id"],
        model_id="test:alert-model",
        provider="test",
        importance="critical",
        importance_score=5,
        title="Critical Model Change Detected",
        message="Vision capability added.",
    )

    assert result["created"] is True
    assert result["alert"]["status"] == "unread"

    stored = alert_repository.get_by_event(event["id"])

    assert stored is not None
    assert stored["importance"] == "critical"
    assert stored["importance_score"] == 5


def test_alert_history_pagination_uses_stable_order(test_database):
    change_repository = ModelChangeRepository()
    alert_repository = ModelAlertRepository()
    change_repository.save_many([
        {"model_id": "test:older-alert", "provider": "test", "change_type": "new_model"},
        {"model_id": "test:newer-alert", "provider": "test", "change_type": "new_model"},
    ])
    events = change_repository.list_all()
    for event in events:
        alert_repository.create_alert(
            event_id=event["id"],
            model_id=event["model_id"],
            provider=event["provider"],
            importance="medium",
            importance_score=3,
            title="Model update",
            message="Test alert.",
        )

    first_page = alert_repository.list_all(limit=1, offset=0)
    second_page = alert_repository.list_all(limit=1, offset=1)
    complete_order = alert_repository.list_all(limit=10)

    assert len(first_page) == 1
    assert len(second_page) == 1
    assert [first_page[0]["id"], second_page[0]["id"]] == [
        item["id"] for item in complete_order
    ]

def test_duplicate_alert_is_prevented(test_database):
    change_repository = ModelChangeRepository()
    alert_repository = ModelAlertRepository()

    change_repository.save_many([
        {
            "model_id": "test:duplicate-model",
            "provider": "test",
            "change_type": "new_model",
        }
    ])

    event = change_repository.list_all()[0]

    arguments = {
        "event_id": event["id"],
        "model_id": "test:duplicate-model",
        "provider": "test",
        "importance": "high",
        "importance_score": 4,
        "title": "New Model Discovered",
        "message": "Test alert.",
    }

    first = alert_repository.create_alert(**arguments)
    second = alert_repository.create_alert(**arguments)

    assert first["created"] is True
    assert second["created"] is False
    assert second["reason"] == "Alert already exists."
    assert alert_repository.count() == 1

def test_alert_status_can_be_updated(test_database):
    change_repository = ModelChangeRepository()
    alert_repository = ModelAlertRepository()

    change_repository.save_many([
        {
            "model_id": "test:status-model",
            "provider": "test",
            "change_type": "new_model",
        }
    ])

    event = change_repository.list_all()[0]

    created = alert_repository.create_alert(
        event_id=event["id"],
        model_id="test:status-model",
        provider="test",
        importance="high",
        importance_score=4,
        title="Test Alert",
        message="Testing alert status.",
    )

    alert_id = created["alert"]["id"]

    updated = alert_repository.update_status(
        alert_id,
        "acknowledged",
    )

    assert updated["status"] == "acknowledged"
    assert updated["acknowledged_at"] is not None


def test_benchmark_runs_persist_and_compare(test_database):
    repository = BenchmarkRepository()

    base_run = {
        "benchmark_id": "bench-one",
        "provider": "ollama",
        "model_id": "ollama:test-model",
        "score_percent": 75.0,
        "total_tests": 4,
        "successful_tests": 4,
        "failed_tests": 0,
        "passed_tests": 3,
        "scored_failed_tests": 1,
        "duration_ms": 100.0,
        "scoring_method": "deterministic_reference_v1",
        "category_scores": {"reasoning": 75.0, "coding": 60.0},
        "results": [
            {"test_id": "reasoning-one", "category": "reasoning", "passed": True, "execution_time_ms": 10,
             "prompt_tokens": 8, "completion_tokens": 3,
             "metadata": {"cost": {"currency": "USD", "amount": 0.0002, "basis": "pricing_estimate"}}},
            {"test_id": "coding-one", "category": "coding", "passed": False, "execution_time_ms": 20,
             "prompt_tokens": 4, "completion_tokens": 2,
             "metadata": {"cost": {"currency": "USD", "amount": None, "basis": "unknown"}}},
        ],
        "started_at": "2026-01-01T00:00:00+00:00",
        "completed_at": "2026-01-01T00:00:01+00:00",
    }
    repository.create(base_run)
    repository.create({
        **base_run,
        "benchmark_id": "bench-two",
        "score_percent": 85.0,
        "category_scores": {"reasoning": 85.0, "coding": 90.0},
        "results": [
            {"test_id": "reasoning-two", "category": "reasoning", "passed": True},
            {"test_id": "coding-two", "category": "coding", "passed": True},
        ],
        "duration_ms": 120.0,
        "completed_at": "2026-01-01T00:00:02+00:00",
    })

    stored = repository.get("bench-one")
    comparison = repository.compare(["ollama:test-model", "missing-model"])

    assert stored["results"][0]["test_id"] == "reasoning-one"
    assert stored["category_scores"] == {"reasoning": 75.0, "coding": 60.0}
    assert stored["token_usage"]["input_tokens"] == 12
    assert stored["token_usage"]["output_tokens"] == 5
    assert stored["cost_accounting"]["amount"] == 0.0002
    assert stored["cost_accounting"]["basis"] == "mixed"
    assert comparison[0]["benchmark_runs"] == 2
    assert comparison[0]["average_score_percent"] == 80.0
    assert comparison[0]["best_score_percent"] == 85.0
    assert comparison[0]["passed_tests"] == 6
    assert comparison[1]["benchmark_runs"] == 0
    measured = repository.execution_evidence("ollama:test-model")
    assert measured[0]["category"] == "coding"
    assert measured[0]["total_tests"] == 2
    assert measured[0]["passed_tests"] == 1
    assert measured[0]["average_score_percent"] == 75.0
    assert measured[0]["average_duration_ms"] == 20.0

    coding_comparison = repository.compare(
        ["ollama:test-model"],
        category="coding",
    )
    assert coding_comparison[0]["average_score_percent"] == 75.0
    assert coding_comparison[0]["total_tests"] == 2
    assert coding_comparison[0]["passed_tests"] == 1
    trend = repository.trend("ollama:test-model", "coding")
    assert [run["score_percent"] for run in trend] == [60.0, 90.0]


def test_benchmark_execution_evidence_respects_owner_scope(test_database):
    repository = BenchmarkRepository()
    common = {
        "provider": "private-runtime",
        "model_id": "private-runtime:shared-model",
        "total_tests": 1,
        "successful_tests": 1,
        "failed_tests": 0,
        "scored_failed_tests": 0,
        "duration_ms": 30,
        "scoring_method": "deterministic_reference_v1",
        "category_scores": {"coding": 100.0},
        "results": [{"category": "coding", "passed": True, "execution_time_ms": 30}],
        "started_at": "2026-01-01T00:00:00+00:00",
        "completed_at": "2026-01-01T00:00:01+00:00",
    }
    repository.create({
        **common, "benchmark_id": "bench-owner-a", "owner_id": "owner-a",
        "score_percent": 100, "passed_tests": 1,
    })
    repository.create({
        **common, "benchmark_id": "bench-owner-b", "owner_id": "owner-b",
        "score_percent": 0, "passed_tests": 0,
        "results": [{"category": "coding", "passed": False, "execution_time_ms": 50}],
        "category_scores": {"coding": 0.0},
    })

    owner_a = repository.execution_evidence("private-runtime:shared-model", owner_id="owner-a")
    owner_b = repository.execution_evidence("private-runtime:shared-model", owner_id="owner-b")
    assert owner_a[0]["passed_tests"] == 1
    assert owner_a[0]["average_score_percent"] == 100.0
    assert owner_b[0]["passed_tests"] == 0
    assert owner_b[0]["average_score_percent"] == 0.0


def test_execution_history_reader_returns_bounded_recent_candidate_records(
    test_database,
):
    with test_database() as db:
        db.add_all([
            ExecutionHistory(
                provider="ollama",
                model_id="model-a",
                success=True,
                prompt="older comparison",
                created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            ),
            ExecutionHistory(
                provider="ollama",
                model_id="model-a",
                success=False,
                prompt="newer comparison",
                created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            ),
            ExecutionHistory(
                provider="openai",
                model_id="model-b",
                success=True,
                prompt="other model comparison",
                created_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
            ),
        ])
        db.commit()

    reader = ExecutionHistoryEvidenceReader(
        session_factory=test_database,
        initializer=lambda: None,
    )
    records = reader.recent_for_models(
        ["model-a", "model-a", "model-b", "missing"],
        per_model_limit=1,
    )

    assert [record["model_id"] for record in records] == ["model-a", "model-b"]
    assert records[0]["prompt"] == "newer comparison"
    assert records[0]["success"] is False


def test_execution_evidence_resolves_provider_qualified_model_without_cross_matching(
    test_database,
):
    with test_database.begin() as db:
        db.add_all([
            ExecutionHistory(provider="ollama", model_id="model-a:latest",
                             success=True, prompt="raw Ollama ID"),
            ExecutionHistory(provider="ollama", model_id="ollama:model-a:latest",
                             success=False, prompt="qualified Ollama ID"),
            ExecutionHistory(provider="custom", model_id="model-a:latest",
                             success=False, prompt="different provider"),
        ])
    reader = ExecutionHistoryEvidenceReader(test_database, initializer=lambda: None)
    records = reader.recent_for_models(["ollama:model-a:latest"])
    assert {row["prompt"] for row in records} == {"raw Ollama ID", "qualified Ollama ID"}
    assert all(row["model_id"] == "ollama:model-a:latest" for row in records)
