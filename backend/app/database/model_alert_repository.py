
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select, func, desc

from app.database.connection import SessionLocal, create_database
from app.database.models.model_alert import ModelAlert


class ModelAlertRepository:

    def _ensure_database(self):
        create_database()

    def create_alert(
        self,
        event_id: int,
        model_id: str,
        provider: str,
        importance: str,
        importance_score: int,
        title: str,
        message: str,
    ) -> dict[str, Any]:

        self._ensure_database()

        with SessionLocal() as db:
            existing = db.execute(
                select(ModelAlert).where(
                    ModelAlert.event_id == event_id
                )
            ).scalar_one_or_none()

            if existing:
                return {
                    "created": False,
                    "reason": "Alert already exists.",
                    "alert": self._serialize(existing),
                }

            record = ModelAlert(
                event_id=event_id,
                model_id=model_id,
                provider=provider,
                importance=importance,
                importance_score=importance_score,
                title=title,
                message=message,
                status="unread",
                created_at=datetime.now(timezone.utc),
            )

            db.add(record)
            db.commit()
            db.refresh(record)

            return {
                "created": True,
                "reason": None,
                "alert": self._serialize(record),
            }

    def get(self, alert_id: int) -> Optional[dict[str, Any]]:

        self._ensure_database()

        with SessionLocal() as db:
            record = db.get(ModelAlert, alert_id)

            if not record:
                return None

            return self._serialize(record)

    def get_by_event(self, event_id: int) -> Optional[dict[str, Any]]:

        self._ensure_database()

        with SessionLocal() as db:
            record = db.execute(
                select(ModelAlert).where(
                    ModelAlert.event_id == event_id
                )
            ).scalar_one_or_none()

            if not record:
                return None

            return self._serialize(record)

    def list_all(
        self,
        importance: Optional[str] = None,
        status: Optional[str] = None,
        provider: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:

        self._ensure_database()

        with SessionLocal() as db:
            query = select(ModelAlert)

            if importance:
                query = query.where(
                    ModelAlert.importance == importance
                )

            if status:
                query = query.where(
                    ModelAlert.status == status
                )

            if provider:
                query = query.where(
                    ModelAlert.provider == provider
                )

            query = query.order_by(
                desc(ModelAlert.created_at),
                desc(ModelAlert.id),
            ).offset(offset).limit(limit)

            records = db.execute(query).scalars().all()

            return [
                self._serialize(record)
                for record in records
            ]

    def update_status(
        self,
        alert_id: int,
        status: str,
    ) -> Optional[dict[str, Any]]:

        allowed_statuses = {
            "unread",
            "read",
            "acknowledged",
        }

        if status not in allowed_statuses:
            raise ValueError("Invalid alert status.")

        self._ensure_database()

        with SessionLocal() as db:
            record = db.get(ModelAlert, alert_id)

            if not record:
                return None

            record.status = status

            if status == "acknowledged":
                record.acknowledged_at = datetime.now(timezone.utc)

            else:
                record.acknowledged_at = None

            db.commit()
            db.refresh(record)

            return self._serialize(record)

    def count(
        self,
        importance: Optional[str] = None,
        status: Optional[str] = None,
    ) -> int:

        self._ensure_database()

        with SessionLocal() as db:
            query = select(func.count()).select_from(ModelAlert)

            if importance:
                query = query.where(
                    ModelAlert.importance == importance
                )

            if status:
                query = query.where(
                    ModelAlert.status == status
                )

            return db.execute(query).scalar_one()

    @staticmethod
    def _serialize(record: ModelAlert) -> dict[str, Any]:

        return {
            "id": record.id,
            "event_id": record.event_id,
            "model_id": record.model_id,
            "provider": record.provider,
            "importance": record.importance,
            "importance_score": record.importance_score,
            "title": record.title,
            "message": record.message,
            "status": record.status,
            "created_at": (
                record.created_at.isoformat()
                if record.created_at
                else None
            ),
            "acknowledged_at": (
                record.acknowledged_at.isoformat()
                if record.acknowledged_at
                else None
            ),
        }


model_alert_repository = ModelAlertRepository()
