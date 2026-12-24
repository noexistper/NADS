import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select

from app.database.connection import SessionLocal, create_database
from app.database.models.model_evaluation_event import ModelEvaluationEvent


class ModelEvaluationRepository:
    def __init__(self, session_factory=SessionLocal, initializer=create_database):
        self.sessions = session_factory
        self.initializer = initializer
        self._initialized = False

    def _ensure(self):
        if not self._initialized:
            self.initializer()
            self._initialized = True

    def record(self, model_id: str, evaluation: dict, method: str = "evidence_based") -> dict:
        self._ensure()
        payload = {"model_id": model_id, "method": method, "evaluation": evaluation}
        serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        fingerprint = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        with self.sessions() as db:
            # Recheck the latest snapshot after taking SQLite's write lock so
            # concurrent identical evaluations do not append duplicate events.
            db.connection().exec_driver_sql("BEGIN IMMEDIATE")
            try:
                previous = db.scalar(
                    select(ModelEvaluationEvent)
                    .where(ModelEvaluationEvent.model_id == model_id)
                    .order_by(ModelEvaluationEvent.event_id.desc())
                    .limit(1)
                )
                if previous is not None and previous.fingerprint == fingerprint:
                    db.rollback()
                    return {"event_id": previous.event_id, "changed": False}
                event = ModelEvaluationEvent(
                    model_id=model_id, fingerprint=fingerprint, method=method, evaluation=evaluation,
                    created_at=datetime.now(timezone.utc),
                )
                db.add(event)
                db.commit()
                db.refresh(event)
                return {"event_id": event.event_id, "changed": True}
            except Exception:
                db.rollback()
                raise

    def list_for_model(self, model_id: str, limit: int = 50, before_id: int | None = None) -> list[dict]:
        self._ensure()
        statement = select(ModelEvaluationEvent).where(ModelEvaluationEvent.model_id == model_id)
        if before_id is not None:
            statement = statement.where(ModelEvaluationEvent.event_id < before_id)
        statement = statement.order_by(ModelEvaluationEvent.event_id.desc()).limit(limit)
        with self.sessions() as db:
            rows = db.scalars(statement).all()
            return [{
                "event_id": row.event_id,
                "model_id": row.model_id,
                "method": row.method,
                "evaluation": row.evaluation,
                "created_at": row.created_at.replace(tzinfo=timezone.utc).isoformat()
                if row.created_at.tzinfo is None else row.created_at.isoformat(),
            } for row in rows]


model_evaluation_repository = ModelEvaluationRepository()
