from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.connection import Base
from app.database.model_lifecycle_repository import ModelLifecycleRepository


def test_lifecycle_repository_persists_only_state_transitions():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    repository = ModelLifecycleRepository(sessions)
    repository._initialized = True
    try:
        first = repository.record_observation("private:model-r17", {
            "model_id": "private:model-r17",
            "snapshot_at": "2026-12-24T12:00:00+00:00",
            "runtime_availability": {"state": "available"},
        })
        repeated = repository.record_observation("private:model-r17", {
            "model_id": "private:model-r17",
            "snapshot_at": "2026-12-24T12:01:00+00:00",
            "runtime_availability": {"state": "available"},
        })
        changed = repository.record_observation("private:model-r17", {
            "model_id": "private:model-r17",
            "snapshot_at": "2026-12-24T12:02:00+00:00",
            "runtime_availability": {"state": "unavailable"},
        })

        assert first == {"event_id": 1, "changed": True}
        assert repeated == {"event_id": 1, "changed": False}
        assert changed == {"event_id": 2, "changed": True}
        events = repository.list_for_model("private:model-r17")
        assert [item["event_id"] for item in events] == [2, 1]
        assert events[0]["snapshot"]["runtime_availability"]["state"] == "unavailable"
    finally:
        engine.dispose()
