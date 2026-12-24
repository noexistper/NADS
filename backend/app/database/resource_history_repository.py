from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import select

from app.database.connection import SessionLocal
from app.database.models.resource_snapshot import ResourceSnapshot


class ResourceHistoryRepository:
    def __init__(self, session_factory=SessionLocal):
        self.sessions = session_factory

    def add(self, snapshot: dict) -> dict:
        sampled_at = datetime.fromisoformat(snapshot["sampled_at"])
        with self.sessions() as db:
            previous = db.scalar(
                select(ResourceSnapshot).order_by(ResourceSnapshot.sampled_at.desc()).limit(1)
            )
            if previous is not None:
                previous_at = datetime.fromisoformat(previous.sampled_at)
                if sampled_at - previous_at < timedelta(seconds=60):
                    return snapshot
        item = ResourceSnapshot(
            snapshot_id=uuid4().hex,
            sampled_at=snapshot["sampled_at"],
            data=snapshot,
        )
        with self.sessions.begin() as db:
            db.add(item)
        return snapshot

    def list_recent(self, limit: int = 100) -> list[dict]:
        with self.sessions() as db:
            rows = db.scalars(
                select(ResourceSnapshot).order_by(ResourceSnapshot.sampled_at.desc()).limit(limit)
            )
            return [item.data for item in rows]


resource_history_repository = ResourceHistoryRepository()
