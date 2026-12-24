
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select, func, desc

from app.database.connection import SessionLocal, create_database
from app.database.models.model_change_event import ModelChangeEvent


class ModelChangeRepository:

    def _ensure_database(self):
        create_database()

    def save_many(
        self,
        events: list[dict[str, Any]]
    ) -> dict[str, int]:

        self._ensure_database()

        if not events:
            return {
                "inserted": 0,
                "total": self.count(),
            }

        inserted = 0

        with SessionLocal() as db:
            try:
                for event in events:
                    record = ModelChangeEvent(
                        model_id=event["model_id"],
                        provider=event["provider"],
                        change_type=event["change_type"],
                        field_name=event.get("field_name"),
                        previous_value=event.get("previous_value"),
                        new_value=event.get("new_value"),
                        discovery_run_id=event.get("discovery_run_id"),
                        description=event.get("description"),
                        created_at=datetime.now(timezone.utc),
                    )

                    db.add(record)
                    inserted += 1

                db.commit()

            except Exception:
                db.rollback()
                raise

        return {
            "inserted": inserted,
            "total": self.count(),
        }

    def list_all(
        self,
        model_id: Optional[str] = None,
        provider: Optional[str] = None,
        change_type: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:

        self._ensure_database()

        with SessionLocal() as db:
            query = select(ModelChangeEvent)

            if model_id:
                query = query.where(
                    ModelChangeEvent.model_id == model_id
                )

            if provider:
                query = query.where(
                    ModelChangeEvent.provider == provider
                )

            if change_type:
                query = query.where(
                    ModelChangeEvent.change_type == change_type
                )

            query = query.order_by(
                desc(ModelChangeEvent.created_at),
                desc(ModelChangeEvent.id),
            ).offset(offset).limit(limit)

            records = db.execute(query).scalars().all()

            return [
                self._serialize(record)
                for record in records
            ]

    def get(self, event_id: int) -> Optional[dict[str, Any]]:

        self._ensure_database()

        with SessionLocal() as db:
            record = db.get(ModelChangeEvent, event_id)

            if not record:
                return None

            return self._serialize(record)

    def list_by_run_id(
        self,
        discovery_run_id: str,
    ) -> list[dict[str, Any]]:

        self._ensure_database()

        with SessionLocal() as db:
            query = (
                select(ModelChangeEvent)
                .where(
                    ModelChangeEvent.discovery_run_id
                    == discovery_run_id
                )
                .order_by(ModelChangeEvent.id.asc())
            )

            records = db.execute(query).scalars().all()

            return [
                self._serialize(record)
                for record in records
            ]

    def count(
        self,
        model_id: Optional[str] = None,
        provider: Optional[str] = None,
        change_type: Optional[str] = None,
    ) -> int:

        self._ensure_database()

        with SessionLocal() as db:
            query = select(func.count()).select_from(
                ModelChangeEvent
            )

            if model_id:
                query = query.where(
                    ModelChangeEvent.model_id == model_id
                )

            if provider:
                query = query.where(
                    ModelChangeEvent.provider == provider
                )

            if change_type:
                query = query.where(
                    ModelChangeEvent.change_type == change_type
                )

            return db.execute(query).scalar_one()

    @staticmethod
    def _serialize(record: ModelChangeEvent) -> dict[str, Any]:

        return {
            "id": record.id,
            "model_id": record.model_id,
            "provider": record.provider,
            "change_type": record.change_type,
            "field_name": record.field_name,
            "previous_value": record.previous_value,
            "new_value": record.new_value,
            "discovery_run_id": record.discovery_run_id,
            "description": record.description,
            "created_at": (
                record.created_at.isoformat()
                if record.created_at
                else None
            ),
        }


model_change_repository = ModelChangeRepository()
