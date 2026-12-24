from pathlib import Path

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.pool import StaticPool

from app.database.connection import (
    DATABASE_PATH,
    DATABASE_URL,
    upgrade_collaboration_run_schema,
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
        assert columns["api_endpoint"]["nullable"] is True
        assert columns["cost_per_million_input_tokens"]["nullable"] is True
        assert columns["cost_per_million_output_tokens"]["nullable"] is True
    finally:
        engine.dispose()


def test_collaboration_project_scope_migration_is_additive_and_idempotent():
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
                "SELECT run_id, budget_scope_id FROM collaboration_runs WHERE run_id = 'run-a'"
            ).one()
        assert row == ("run-a", None)
        assert "budget_scope_id" in {
            column["name"] for column in inspect(engine).get_columns("collaboration_runs")
        }
    finally:
        engine.dispose()
