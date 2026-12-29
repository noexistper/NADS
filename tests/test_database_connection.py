import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.pool import StaticPool

from app.database.connection import (
    DATABASE_PATH,
    DATABASE_URL,
    upgrade_collaboration_run_schema,
    upgrade_benchmark_run_schema,
    upgrade_execution_history_schema,
    upgrade_model_lifecycle_schema,
    upgrade_model_record_schema,
)


def test_database_path_is_anchored_to_backend_directory(monkeypatch, tmp_path):
    expected_path = (
        Path(__file__).resolve().parents[1] / "backend" / "nads.db"
    ).resolve()
    monkeypatch.chdir(tmp_path)

    configured_path = Path(make_url(DATABASE_URL).database).resolve()

    assert DATABASE_PATH == expected_path
    assert configured_path == expected_path


def test_database_and_workspace_roots_can_be_isolated_by_environment(tmp_path):
    backend = Path(__file__).resolve().parents[1] / "backend"
    database_path = tmp_path / "isolated" / "nads.db"
    workspace_root = tmp_path / "isolated-workspaces"
    script = """
import asyncio
from pathlib import Path
from fastapi.testclient import TestClient
from app.database.connection import DATABASE_PATH
from app import main
from app.workspaces.service import WorkspaceService

assert DATABASE_PATH == Path(__import__('os').environ['NADS_DATABASE_PATH']).resolve()

async def no_discovery():
    return None

main.discovery_scheduler.start = no_discovery
main.discovery_scheduler.stop = no_discovery
with TestClient(main.app) as client:
    assert client.get('/health').status_code == 200
    assert client.get('/dashboard').status_code == 200
assert main.workspace_service.root == Path(__import__('os').environ['NADS_WORKSPACE_ROOT']).resolve()
workspace = WorkspaceService().create('isolated startup check')
assert (main.workspace_service.root / workspace['workspace_id']).is_dir()
"""
    environment = os.environ.copy()
    environment.update(
        {
            "NADS_DATABASE_PATH": str(database_path),
            "NADS_WORKSPACE_ROOT": str(workspace_root),
            "PYTHON_DOTENV_DISABLED": "1",
        }
    )

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=backend,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert database_path.is_file()
    assert list(workspace_root.iterdir())


def test_model_schema_upgrade_only_adds_missing_nullable_columns():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE models (id INTEGER PRIMARY KEY, model_id TEXT)"
            )
            connection.exec_driver_sql(
                "INSERT INTO models (id, model_id) VALUES (1, 'legacy:retained-model')"
            )

        upgrade_model_record_schema(engine)
        upgrade_model_record_schema(engine)

        columns = {
            column["name"]: column
            for column in inspect(engine).get_columns("models")
        }

        assert {"id", "model_id"}.issubset(columns)
        assert "api_endpoint" in columns
        assert "cost_per_million_input_tokens" in columns
        assert "cost_per_million_output_tokens" in columns
        assert "capability_evidence_metadata" in columns
        with engine.connect() as connection:
            assert connection.exec_driver_sql(
                "SELECT model_id, capability_evidence_metadata FROM models WHERE id=1"
            ).one() == ("legacy:retained-model", "{}")
        assert columns["api_endpoint"]["nullable"] is True
        assert columns["cost_per_million_input_tokens"]["nullable"] is True
        assert columns["cost_per_million_output_tokens"]["nullable"] is True
    finally:
        engine.dispose()


def test_collaboration_project_and_owner_migration_is_additive_and_idempotent():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE collaboration_runs ("
                "id INTEGER PRIMARY KEY, run_id VARCHAR(32), status VARCHAR(20), "
                "task TEXT, agent_count INTEGER, agents JSON, results JSON, "
                "synthesis JSON, started_at VARCHAR(40), completed_at VARCHAR(40))"
            )
            connection.exec_driver_sql(
                "INSERT INTO collaboration_runs (run_id, status, task, agent_count, agents, results, started_at) "
                "VALUES ('run-a', 'completed', 'test', 0, '[]', '[]', '2026-12-24T00:00:00Z')"
            )
        upgrade_collaboration_run_schema(engine)
        upgrade_collaboration_run_schema(engine)
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT run_id, budget_scope_id, owner_id, task_dependencies "
                "FROM collaboration_runs WHERE run_id = 'run-a'"
            ).one()
        assert row == ("run-a", None, None, "{}")
        columns = {
            column["name"] for column in inspect(engine).get_columns("collaboration_runs")
        }
        assert {"budget_scope_id", "owner_id", "task_dependencies"} <= columns
    finally:
        engine.dispose()


def test_benchmark_owner_migration_is_additive_and_idempotent():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE benchmark_runs (id INTEGER PRIMARY KEY, benchmark_id VARCHAR(100), "
                "provider VARCHAR(100), model_id VARCHAR(512))"
            )
            connection.exec_driver_sql(
                "INSERT INTO benchmark_runs (benchmark_id, provider, model_id) "
                "VALUES ('bench-old', 'private-provider', 'unknown-r3')"
            )
        upgrade_benchmark_run_schema(engine)
        upgrade_benchmark_run_schema(engine)
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT benchmark_id, owner_id FROM benchmark_runs WHERE benchmark_id='bench-old'"
            ).one()
        assert row == ("bench-old", None)
        assert "owner_id" in {column["name"] for column in inspect(engine).get_columns("benchmark_runs")}
    finally:
        engine.dispose()


def test_execution_history_owner_migration_preserves_existing_rows():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE execution_history (id INTEGER PRIMARY KEY, provider TEXT NOT NULL, "
                "model_id TEXT NOT NULL, success BOOLEAN NOT NULL, prompt TEXT NOT NULL)"
            )
            connection.exec_driver_sql(
                "INSERT INTO execution_history (id, provider, model_id, success, prompt) "
                "VALUES (1, 'local-lab', 'private-model', 1, 'existing prompt')"
            )

        upgrade_execution_history_schema(engine)
        upgrade_execution_history_schema(engine)

        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT id, prompt, principal_id FROM execution_history WHERE id = 1"
            ).one()
        columns = {column["name"] for column in inspect(engine).get_columns("execution_history")}
        assert row == (1, "existing prompt", None)
        assert "principal_id" in columns
        indexes = {index["name"] for index in inspect(engine).get_indexes("execution_history")}
        assert "ix_execution_history_principal_id" in indexes
    finally:
        engine.dispose()


def test_model_lifecycle_owner_migration_preserves_legacy_observations():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE model_lifecycle_events (event_id INTEGER PRIMARY KEY, model_id VARCHAR(512) NOT NULL, "
                "observed_at DATETIME NOT NULL, fingerprint VARCHAR(64) NOT NULL, snapshot JSON NOT NULL)"
            )
            connection.exec_driver_sql(
                "INSERT INTO model_lifecycle_events (event_id, model_id, observed_at, fingerprint, snapshot) "
                "VALUES (1, 'legacy:model', '2026-12-25 00:00:00', 'digest', '{}')"
            )
        upgrade_model_lifecycle_schema(engine)
        upgrade_model_lifecycle_schema(engine)
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT model_id, principal_id FROM model_lifecycle_events WHERE event_id=1"
            ).one()
        assert row == ("legacy:model", None)
        columns = {column["name"] for column in inspect(engine).get_columns("model_lifecycle_events")}
        assert "principal_id" in columns
    finally:
        engine.dispose()
