
import uuid

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, func

from app.database.connection import SessionLocal, create_database
from app.database.models.discovery_history import DiscoveryHistory


class DiscoveryHistoryRepository:

    def __init__(self):
        self._database_initialized = False

    def _ensure_database(self):
        if not self._database_initialized:
            create_database()
            self._database_initialized = True

    @staticmethod
    def _ensure_utc(value: datetime) -> datetime:
        """
        Ensure datetime values are timezone-aware UTC.

        SQLite may return naive datetime values even when
        DateTime(timezone=True) is configured.
        """

        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)

        return value.astimezone(timezone.utc)

    def create_run(
        self,
        query: str,
        trigger_type: str = "manual",
    ) -> str:

        self._ensure_database()

        run_id = str(uuid.uuid4())

        with SessionLocal() as db:
            record = DiscoveryHistory(
                run_id=run_id,
                query=query,
                trigger_type=trigger_type,
                started_at=datetime.now(timezone.utc),
                status="running",
                is_successful=False,
            )

            db.add(record)
            db.commit()

        return run_id

    def complete_run(
        self,
        run_id: str,
        result: dict[str, Any],
        started_at: datetime,
    ) -> dict:

        self._ensure_database()

        completed_at = datetime.now(timezone.utc)

        # Normalize timestamps before calculating duration.
        started_at = self._ensure_utc(started_at)

        duration = (
            completed_at - started_at
        ).total_seconds()

        persistence = result.get("persistence", {})
        source_summary = result.get("source_summary", {})

        with SessionLocal() as db:

            record = db.scalar(
                select(DiscoveryHistory).where(
                    DiscoveryHistory.run_id == run_id
                )
            )

            if record is None:
                raise ValueError(
                    f"Discovery run not found: {run_id}"
                )

            record.completed_at = completed_at
            record.duration_seconds = duration
            record.status = "completed"

            record.models_discovered = result.get(
                "models_processed", 0
            )

            record.models_inserted = persistence.get(
                "inserted", 0
            )

            record.models_updated = persistence.get(
                "updated", 0
            )

            record.github_repositories = source_summary.get(
                "github_repositories", 0
            )

            record.source_summary = source_summary

            errors = {
                "discovery": result.get("discovery_errors", {}),
                "normalization": result.get("normalization_errors", {}),
            }

            optional_errors = {
                "change_events": result.get("change_event_error"),
                "alerts": result.get("alert_error"),
            }
            errors.update({
                key: value
                for key, value in optional_errors.items()
                if value
            })

            record.errors = errors

            record.is_successful = not any(
                errors.values()
            )

            db.commit()
            db.refresh(record)

            return self._serialize(record)

    def fail_run(
        self,
        run_id: str,
        error_message: str,
    ) -> dict | None:

        self._ensure_database()

        with SessionLocal() as db:

            record = db.scalar(
                select(DiscoveryHistory).where(
                    DiscoveryHistory.run_id == run_id
                )
            )

            if record is None:
                return None

            completed_at = datetime.now(timezone.utc)

            record.completed_at = completed_at
            record.status = "failed"
            record.error_message = error_message
            record.is_successful = False

            if record.started_at:
                start = self._ensure_utc(record.started_at)

                record.duration_seconds = (
                    completed_at - start
                ).total_seconds()

            db.commit()
            db.refresh(record)

            return self._serialize(record)

    def get(self, run_id: str) -> dict | None:

        self._ensure_database()

        with SessionLocal() as db:

            record = db.scalar(
                select(DiscoveryHistory).where(
                    DiscoveryHistory.run_id == run_id
                )
            )

            return (
                self._serialize(record)
                if record else None
            )

    def list_all(
        self,
        limit: int = 50,
    ) -> list[dict]:

        self._ensure_database()

        with SessionLocal() as db:

            statement = (
                select(DiscoveryHistory)
                .order_by(DiscoveryHistory.started_at.desc())
                .limit(limit)
            )

            records = db.scalars(statement).all()

            return [
                self._serialize(record)
                for record in records
            ]

    def count(self) -> int:

        self._ensure_database()

        with SessionLocal() as db:

            return db.scalar(
                select(func.count()).select_from(
                    DiscoveryHistory
                )
            ) or 0

    @staticmethod
    def _serialize(record: DiscoveryHistory) -> dict:

        return {
            "run_id": record.run_id,
            "trigger_type": record.trigger_type,
            "query": record.query,
            "started_at": record.started_at.isoformat()
            if record.started_at else None,
            "completed_at": record.completed_at.isoformat()
            if record.completed_at else None,
            "duration_seconds": record.duration_seconds,
            "status": record.status,
            "models_discovered": record.models_discovered,
            "models_inserted": record.models_inserted,
            "models_updated": record.models_updated,
            "github_repositories": record.github_repositories,
            "source_summary": record.source_summary,
            "errors": record.errors,
            "error_message": record.error_message,
            "is_successful": record.is_successful,
        }


discovery_history_repository = DiscoveryHistoryRepository()
