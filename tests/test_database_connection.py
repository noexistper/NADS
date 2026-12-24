from pathlib import Path

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.pool import StaticPool

from app.database.connection import (
    DATABASE_PATH,
    DATABASE_URL,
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
