
from pathlib import Path
import json
import os

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import DeclarativeBase, sessionmaker

_DEFAULT_DATABASE_PATH = Path(__file__).resolve().parents[2] / "nads.db"
_CONFIGURED_DATABASE_PATH = os.getenv("NADS_DATABASE_PATH", "").strip()
DATABASE_PATH = (
    Path(_CONFIGURED_DATABASE_PATH).expanduser().resolve()
    if _CONFIGURED_DATABASE_PATH
    else _DEFAULT_DATABASE_PATH
)
DATABASE_URL = f"sqlite:///{DATABASE_PATH.as_posix()}"

class Base(DeclarativeBase):
    pass

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)

def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()

def create_database():
    from app.database.models.agent_job import AgentJob
    from app.database.models.development_session import DevelopmentSession
    from app.database.models.dependency_environment import DependencyEnvironment
    from app.database.models.model_record import StoredModel
    from app.database.models.discovery_history import DiscoveryHistory
    from app.database.models.model_change_event import ModelChangeEvent
    from app.database.models.model_alert import ModelAlert
    from app.database.models.execution_history import ExecutionHistory
    from app.database.models.execution_metering import ExecutionMetering
    from app.database.models.benchmark_run import BenchmarkRun
    from app.database.models.benchmark_definition import BenchmarkDefinition
    from app.database.models.trusted_extension import TrustedExtension
    from app.database.models.trusted_extension_event import TrustedExtensionEvent
    from app.database.models.collaboration_run import CollaborationRun
    from app.database.models.resource_snapshot import ResourceSnapshot
    from app.database.models.stored_artifact import StoredArtifact
    from app.database.models.model_lifecycle_event import ModelLifecycleEvent
    from app.database.models.financial_policy import (
        FinancialPolicy, FinancialPolicyEvent, FinancialReservation,
        FinancialScopedBudget, FinancialReservationScope,
    )
    from app.database.models.model_selection_policy import ModelSelectionPolicy, ModelSelectionPolicyEvent
    from app.database.models.model_evaluation_event import ModelEvaluationEvent
    from app.database.models.provider_connection import ProviderConnection

    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    upgrade_model_record_schema(engine)
    upgrade_agent_job_schema(engine)
    upgrade_financial_scope_schema(engine)
    upgrade_development_session_schema(engine)
    upgrade_collaboration_run_schema(engine)
    upgrade_execution_history_schema(engine)
    upgrade_benchmark_run_schema(engine)
    upgrade_model_lifecycle_schema(engine)


def upgrade_model_lifecycle_schema(target_engine):
    """Add credential ownership to lifecycle observations without rewriting history."""
    inspector = inspect(target_engine)
    if "model_lifecycle_events" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("model_lifecycle_events")}
    with target_engine.begin() as connection:
        if "principal_id" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE model_lifecycle_events ADD COLUMN principal_id VARCHAR(80)"
            )
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_model_lifecycle_events_principal_id "
            "ON model_lifecycle_events (principal_id)"
        )


def upgrade_benchmark_run_schema(target_engine):
    """Add private credential-owner attribution to benchmark history."""
    inspector = inspect(target_engine)
    if "benchmark_runs" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("benchmark_runs")}
    with target_engine.begin() as connection:
        if "owner_id" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE benchmark_runs ADD COLUMN owner_id VARCHAR(80)"
            )
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_benchmark_runs_owner_id "
            "ON benchmark_runs (owner_id)"
        )


def upgrade_execution_history_schema(target_engine):
    """Add nullable credential-owner attribution without rewriting history."""
    inspector = inspect(target_engine)
    if "execution_history" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("execution_history")}
    with target_engine.begin() as connection:
        if "principal_id" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE execution_history ADD COLUMN principal_id VARCHAR(80)"
            )
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_execution_history_principal_id "
            "ON execution_history (principal_id)"
        )


def upgrade_collaboration_run_schema(target_engine):
    """Add project and credential-owner attribution without rewriting history."""
    inspector = inspect(target_engine)
    if "collaboration_runs" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("collaboration_runs")}
    with target_engine.begin() as connection:
        if "task_dependencies" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE collaboration_runs ADD COLUMN task_dependencies JSON NOT NULL DEFAULT '{}'"
            )
        if "budget_scope_id" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE collaboration_runs ADD COLUMN budget_scope_id VARCHAR(512)"
            )
        if "owner_id" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE collaboration_runs ADD COLUMN owner_id VARCHAR(80)"
            )
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_collaboration_runs_budget_scope_id "
            "ON collaboration_runs (budget_scope_id)"
        )
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_collaboration_runs_owner_id "
            "ON collaboration_runs (owner_id)"
        )


def upgrade_agent_job_schema(target_engine):
    """Add durable result and lease-fencing fields without rewriting existing job rows."""
    inspector = inspect(target_engine)
    if "agent_jobs" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("agent_jobs")}
    with target_engine.begin() as connection:
        if "result" not in columns:
            connection.exec_driver_sql("ALTER TABLE agent_jobs ADD COLUMN result JSON")
        if "lease_id" not in columns:
            connection.exec_driver_sql("ALTER TABLE agent_jobs ADD COLUMN lease_id VARCHAR(32)")


def upgrade_development_session_schema(target_engine):
    """Add nullable owner/project attribution without rewriting sessions."""
    inspector = inspect(target_engine)
    if "development_sessions" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("development_sessions")}
    with target_engine.begin() as connection:
        if "owner_id" not in columns:
            connection.exec_driver_sql("ALTER TABLE development_sessions ADD COLUMN owner_id VARCHAR(80)")
        if "project_id" not in columns:
            connection.exec_driver_sql("ALTER TABLE development_sessions ADD COLUMN project_id VARCHAR(64)")
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_development_sessions_owner_id "
            "ON development_sessions (owner_id)"
        )
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_development_sessions_project_id "
            "ON development_sessions (project_id)"
        )


def upgrade_financial_scope_schema(target_engine):
    """Add period metadata to existing scoped budget rows without replacing data."""
    inspector = inspect(target_engine)
    table_names = set(inspector.get_table_names())
    reservation_columns = (
        {column["name"] for column in inspector.get_columns("financial_reservations")}
        if "financial_reservations" in table_names else set()
    )
    if "financial_reservations" in table_names:
        with target_engine.begin() as connection:
            if "project_id" not in reservation_columns:
                connection.exec_driver_sql("ALTER TABLE financial_reservations ADD COLUMN project_id VARCHAR(512)")
            connection.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_financial_reservations_project_id ON financial_reservations (project_id)"
            )
    if "financial_scoped_budgets" not in table_names:
        if "financial_reservations" in table_names:
            with target_engine.begin() as connection:
                if "user_id" not in reservation_columns:
                    connection.exec_driver_sql("ALTER TABLE financial_reservations ADD COLUMN user_id VARCHAR(80)")
                connection.exec_driver_sql(
                    "CREATE INDEX IF NOT EXISTS ix_financial_reservations_user_id "
                    "ON financial_reservations (user_id)"
                )
        return
    has_reservation_scopes = "financial_reservation_scopes" in inspector.get_table_names()
    columns = {column["name"] for column in inspector.get_columns("financial_scoped_budgets")}
    with target_engine.begin() as connection:
        if "financial_reservations" in table_names and "user_id" not in reservation_columns:
            connection.exec_driver_sql("ALTER TABLE financial_reservations ADD COLUMN user_id VARCHAR(80)")
        if "financial_reservations" in table_names:
            connection.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_financial_reservations_user_id "
                "ON financial_reservations (user_id)"
            )
        if "period" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE financial_scoped_budgets ADD COLUMN period VARCHAR(12) NOT NULL DEFAULT 'lifetime'"
            )
        if "window_key" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE financial_scoped_budgets ADD COLUMN window_key VARCHAR(10) NOT NULL DEFAULT 'all'"
            )
        rows = connection.exec_driver_sql(
            "SELECT scope_key, scope_type, scope_id, period, window_key "
            "FROM financial_scoped_budgets WHERE period IN ('daily', 'monthly')"
        ).all()
        for scope_key, scope_type, scope_id, period, window_key in rows:
            canonical_key = json.dumps(
                ["window", scope_type, scope_id, period, window_key],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            if scope_key == canonical_key:
                continue
            if has_reservation_scopes:
                connection.exec_driver_sql(
                    "UPDATE financial_reservation_scopes SET scope_key = ? WHERE scope_key = ?",
                    (canonical_key, scope_key),
                )
            connection.exec_driver_sql(
                "UPDATE financial_scoped_budgets SET scope_key = ? WHERE scope_key = ?",
                (canonical_key, scope_key),
            )


def upgrade_model_record_schema(target_engine):
    """Add nullable model fields to existing SQLite databases safely."""

    inspector = inspect(target_engine)
    if "models" not in inspector.get_table_names():
        return

    existing_columns = {
        column["name"]
        for column in inspector.get_columns("models")
    }
    missing_columns = {
        "api_endpoint": "VARCHAR(2048)",
        "cost_per_million_input_tokens": "FLOAT",
        "cost_per_million_output_tokens": "FLOAT",
        "capability_evidence_metadata": "TEXT NOT NULL DEFAULT '{}'",
    }

    with target_engine.begin() as connection:
        for column_name, column_type in missing_columns.items():
            if column_name not in existing_columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE models ADD COLUMN {column_name} {column_type}"
                )
