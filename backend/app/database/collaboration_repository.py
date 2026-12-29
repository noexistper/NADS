from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.database.connection import SessionLocal, create_database
from app.database.models.collaboration_run import CollaborationRun
from app.security.api_key import get_current_principal_id


class CollaborationRepository:
    """Persistent audit records for completed and active collaborations."""

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
        initializer: Callable[[], None] = create_database,
    ):
        self._session_factory = session_factory
        self._initializer = initializer
        self._database_initialized = False

    def _ensure_database(self) -> None:
        if not self._database_initialized:
            self._initializer()
            self._database_initialized = True

    def create(self, run: dict[str, Any]) -> dict[str, Any]:
        self._ensure_database()
        record = CollaborationRun(
            run_id=run["run_id"],
            status=run["status"],
            task=run["task"],
            budget_scope_id=run.get("budget_scope_id"),
            owner_id=run.get("owner_id") or get_current_principal_id(),
            agent_count=run["agent_count"],
            agents=run["agents"],
            task_dependencies=run.get("task_dependencies") or {},
            results=run.get("results", []),
            synthesis=run.get("synthesis"),
            started_at=run["started_at"],
            completed_at=run.get("completed_at"),
        )
        with self._session_factory() as db:
            db.add(record)
            db.commit()
            db.refresh(record)
            return self._serialize(record)

    def update(self, run_id: str, **updates: Any) -> dict[str, Any] | None:
        self._ensure_database()
        allowed = {"status", "agents", "task_dependencies", "results", "synthesis", "completed_at"}
        unknown = set(updates) - allowed
        if unknown:
            raise ValueError(f"Unsupported collaboration fields: {sorted(unknown)}")

        with self._session_factory() as db:
            record = db.scalar(
                select(CollaborationRun).where(CollaborationRun.run_id == run_id)
            )
            if record is None:
                return None
            for field, value in updates.items():
                setattr(record, field, value)
            db.commit()
            db.refresh(record)
            return self._serialize(record)

    def get(self, run_id: str) -> dict[str, Any] | None:
        self._ensure_database()
        with self._session_factory() as db:
            record = db.scalar(
                select(CollaborationRun).where(CollaborationRun.run_id == run_id)
            )
            return self._serialize(record) if record else None

    def owner_id(self, run_id: str) -> str | None:
        self._ensure_database()
        with self._session_factory() as db:
            record = db.scalar(
                select(CollaborationRun).where(CollaborationRun.run_id == run_id)
            )
            return record.owner_id if record else None

    def list_all(
        self,
        limit: int = 50,
        status: str | None = None,
        offset: int = 0,
        owner_id: str | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure_database()
        statement = select(CollaborationRun)
        if status is not None:
            statement = statement.where(CollaborationRun.status == status)
        if owner_id is not None:
            statement = statement.where(
                (CollaborationRun.owner_id == owner_id) | (CollaborationRun.owner_id.is_(None))
            )
        statement = statement.order_by(
            desc(CollaborationRun.started_at)
        ).offset(offset).limit(limit)
        with self._session_factory() as db:
            return [
                self._serialize(record)
                for record in db.scalars(statement).all()
            ]

    def recover_running(self) -> int:
        """Mark runs left active by a prior process as interrupted."""
        self._ensure_database()
        with self._session_factory() as db:
            records = db.scalars(
                select(CollaborationRun).where(
                    CollaborationRun.status == "running"
                )
            ).all()
            if not records:
                return 0

            interrupted_at = datetime.now(timezone.utc).isoformat()
            for record in records:
                record.status = "interrupted"
                record.completed_at = interrupted_at
            db.commit()
            return len(records)

    @staticmethod
    def _serialize(record: CollaborationRun) -> dict[str, Any]:
        return {
            "run_id": record.run_id,
            "status": record.status,
            "task": record.task,
            "budget_scope_id": record.budget_scope_id,
            "agent_count": record.agent_count,
            "agents": record.agents,
            "task_dependencies": record.task_dependencies or {},
            "results": record.results,
            "synthesis": record.synthesis,
            "started_at": record.started_at,
            "completed_at": record.completed_at,
        }


collaboration_repository = CollaborationRepository()
