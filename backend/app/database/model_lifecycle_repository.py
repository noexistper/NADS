import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database.connection import SessionLocal, create_database
from app.database.models.model_lifecycle_event import ModelLifecycleEvent


class ModelLifecycleRepository:
    """Append lifecycle state changes without recording repeated identical polls."""

    def __init__(self, session_factory: sessionmaker = SessionLocal):
        self.sessions = session_factory
        self._initialized = False

    def record_observation(self, model_id: str, snapshot: dict, principal_id: str | None = None) -> dict:
        stable_snapshot = {key: value for key, value in snapshot.items() if key != "snapshot_at"}
        serialized = json.dumps(stable_snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        fingerprint = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        if not self._initialized:
            create_database()
            self._initialized = True
        with self.sessions() as db:
            previous = db.scalar(
                select(ModelLifecycleEvent)
                .where(ModelLifecycleEvent.model_id == model_id)
                .where(ModelLifecycleEvent.principal_id == principal_id)
                .order_by(ModelLifecycleEvent.event_id.desc())
                .limit(1)
            )
            if previous is not None and previous.fingerprint == fingerprint:
                return {"event_id": previous.event_id, "changed": False}
            event = ModelLifecycleEvent(
                model_id=model_id,
                principal_id=principal_id,
                observed_at=datetime.now(timezone.utc),
                fingerprint=fingerprint,
                snapshot=stable_snapshot,
            )
            db.add(event)
            db.commit()
            db.refresh(event)
            return {"event_id": event.event_id, "changed": True}

    def list_for_model(
        self, model_id: str, limit: int = 50, before_id: int | None = None,
        principal_id: str | None = None,
    ) -> list[dict]:
        if not self._initialized:
            create_database()
            self._initialized = True
        statement = select(ModelLifecycleEvent).where(ModelLifecycleEvent.model_id == model_id)
        if principal_id is not None:
            statement = statement.where(ModelLifecycleEvent.principal_id == principal_id)
        if before_id is not None:
            statement = statement.where(ModelLifecycleEvent.event_id < before_id)
        statement = statement.order_by(ModelLifecycleEvent.event_id.desc()).limit(limit)
        with self.sessions() as db:
            rows = db.scalars(statement).all()
            return [
                {
                    "event_id": row.event_id,
                    "model_id": row.model_id,
                    "observed_at": row.observed_at.replace(tzinfo=timezone.utc).isoformat()
                    if row.observed_at.tzinfo is None else row.observed_at.isoformat(),
                    "snapshot": row.snapshot,
                }
                for row in rows
            ]


model_lifecycle_repository = ModelLifecycleRepository()
