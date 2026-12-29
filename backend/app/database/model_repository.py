
import json
import logging

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, func
from pydantic import ValidationError

from app.database.connection import SessionLocal, create_database
from app.database.models.model_record import StoredModel
from app.schemas.model import ModelRecord


logger = logging.getLogger(__name__)


class ModelRepository:
    """
    Persistent storage for the NADS universal model registry.

    Uses model_id as the unique identity of each model.
    Supports model registration, retrieval, comparison and updates.
    """

    def __init__(self):
        self._database_initialized = False

    def _ensure_database(self):
        if not self._database_initialized:

            from app.database.models.model_record import StoredModel
            from app.database.models.discovery_history import DiscoveryHistory

            create_database()
            self._database_initialized = True

    def save_many(
        self,
        models: list[ModelRecord],
    ) -> dict[str, Any]:

        self._ensure_database()

        inserted = 0
        updated = 0

        db = SessionLocal()

        try:
            seen = set()
            for model in models:
                if model.model_id in seen:
                    raise ValueError("A batch cannot contain duplicate deployment IDs.")
                seen.add(model.model_id)

                data = model.model_dump(mode="json")

                existing = db.scalar(
                    select(StoredModel).where(
                        StoredModel.model_id == model.model_id
                    )
                )

                values = {
                    "name": data["name"],
                    "provider": data["provider"],
                    "provider_type": data["provider_type"],
                    "status": data["status"],
                    "capabilities": json.dumps(data["capabilities"]),
                    "metadata_json": json.dumps(data["metadata"]),
                    "provider_metadata": json.dumps(data["provider_metadata"]),
                    "capability_evidence": json.dumps(data["capability_evidence"]),
                    "capability_evidence_metadata": json.dumps(data["capability_evidence_details"]),
                    "tags": json.dumps(data["tags"]),
                    "api_endpoint": data["api_endpoint"],
                    "cost_per_million_input_tokens": data[
                        "cost_per_million_input_tokens"
                    ],
                    "cost_per_million_output_tokens": data[
                        "cost_per_million_output_tokens"
                    ],
                    "last_updated_at": datetime.now(timezone.utc),
                    "is_active": True,
                }

                if existing:
                    if existing.provider.casefold() != model.provider.casefold():
                        raise ValueError("That deployment ID belongs to a different provider.")
                    for key, value in values.items():
                        setattr(existing, key, value)

                    updated += 1

                else:
                    record = StoredModel(
                        model_id=data["model_id"],
                        first_discovered_at=datetime.now(timezone.utc),
                        **values,
                    )

                    db.add(record)
                    inserted += 1

            db.commit()

            return {
                "inserted": inserted,
                "updated": updated,
                "processed": inserted + updated,
                "total": self.count(),
            }

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()

    def get(self, model_id: str) -> dict | None:

        self._ensure_database()

        with SessionLocal() as db:
            record = db.scalar(
                select(StoredModel).where(
                    StoredModel.model_id == model_id
                )
            )

            return self._safe_serialize(record) if record else None

    def deactivate(self, model_id: str, provider: str | None = None) -> bool:
        """Retire a model from active inventory while preserving its database record."""
        self._ensure_database()
        with SessionLocal() as db:
            statement = select(StoredModel).where(StoredModel.model_id == model_id)
            if provider is not None:
                statement = statement.where(StoredModel.provider == provider)
            record = db.scalar(statement)
            if record is None or not record.is_active:
                return False
            record.is_active = False
            record.last_updated_at = datetime.now(timezone.utc)
            db.commit()
            return True

    def list_all(
        self,
        provider: str | None = None,
        limit: int = 100,
    ) -> list[dict]:

        self._ensure_database()

        with SessionLocal() as db:

            statement = select(StoredModel).where(
                StoredModel.is_active.is_(True)
            )

            if provider:
                statement = statement.where(
                    StoredModel.provider == provider
                )

            statement = statement.order_by(
                StoredModel.name
            ).limit(limit)

            records = db.scalars(statement).all()
            models = []
            for record in records:
                serialized = self._safe_serialize(record)
                if serialized is not None:
                    models.append(serialized)
            return models

    def list_inactive(
        self,
        provider: str | None = None,
        limit: int = 100,
    ) -> list[dict]:
        """Return retired registry records for explicit operator recovery."""
        if not 1 <= limit <= 1000:
            raise ValueError("Inactive model limit must be between 1 and 1000.")
        self._ensure_database()
        with SessionLocal() as db:
            statement = select(StoredModel).where(StoredModel.is_active.is_(False))
            if provider:
                statement = statement.where(StoredModel.provider == provider)
            records = db.scalars(
                statement.order_by(StoredModel.last_updated_at.desc()).limit(limit)
            ).all()
            return [
                serialized for record in records
                if (serialized := self._safe_serialize(record)) is not None
            ]

    def load_active_models(self) -> list[ModelRecord]:
        """Load persisted active inventory as validated runtime records."""

        self._ensure_database()

        with SessionLocal() as db:
            records = db.scalars(
                select(StoredModel)
                .where(StoredModel.is_active.is_(True))
                .order_by(StoredModel.name)
            ).all()

            models = []
            for record in records:
                serialized = self._safe_serialize(record)
                if serialized is None:
                    continue
                try:
                    models.append(ModelRecord.model_validate(serialized))
                except (ValidationError, ValueError, TypeError) as error:
                    logger.warning(
                        "Skipping invalid persisted model %s (%s).",
                        record.model_id,
                        type(error).__name__,
                    )

            return models

    def deactivate_missing_for_provider(
        self,
        provider: str,
        seen_model_ids: set[str],
    ) -> list[str]:
        """Mark active provider models absent from a complete inventory."""

        self._ensure_database()
        seen_model_ids = set(seen_model_ids)

        with SessionLocal() as db:
            statement = select(StoredModel).where(
                StoredModel.provider == provider,
                StoredModel.is_active.is_(True),
            )

            if seen_model_ids:
                statement = statement.where(
                    StoredModel.model_id.not_in(seen_model_ids)
                )

            records = db.scalars(statement).all()
            deactivated_ids = []
            now = datetime.now(timezone.utc)

            for record in records:
                record.is_active = False
                record.last_updated_at = now
                deactivated_ids.append(record.model_id)

            if deactivated_ids:
                db.commit()

            return deactivated_ids

    def get_all_for_comparison(self) -> list[dict]:
        """
        Retrieve active models with all fields required
        by the universal change detector.
        """

        self._ensure_database()

        with SessionLocal() as db:

            records = db.scalars(
                select(StoredModel).where(
                    StoredModel.is_active.is_(True)
                )
            ).all()

            models = []
            for record in records:
                serialized = self._safe_serialize(record)
                if serialized is not None:
                    models.append(serialized)
            return models

    def count(self, include_inactive: bool = False) -> int:

        self._ensure_database()

        with SessionLocal() as db:
            statement = select(func.count()).select_from(StoredModel)
            if not include_inactive:
                statement = statement.where(
                    StoredModel.is_active.is_(True)
                )

            return db.scalar(statement) or 0

    @staticmethod
    def _serialize(record: StoredModel) -> dict:

        return {
            "model_id": record.model_id,
            "name": record.name,
            "provider": record.provider,
            "provider_type": record.provider_type,
            "status": record.status,
            "capabilities": json.loads(record.capabilities),
            "metadata": json.loads(record.metadata_json),
            "provider_metadata": json.loads(record.provider_metadata),
            "capability_evidence": json.loads(record.capability_evidence),
            "capability_evidence_details": json.loads(record.capability_evidence_metadata or "{}"),
            "tags": json.loads(record.tags),
            "api_endpoint": record.api_endpoint,
            "cost_per_million_input_tokens": (
                record.cost_per_million_input_tokens
            ),
            "cost_per_million_output_tokens": (
                record.cost_per_million_output_tokens
            ),
            "first_discovered_at": record.first_discovered_at.isoformat(),
            "last_updated_at": record.last_updated_at.isoformat(),
            "is_active": record.is_active,
        }

    @staticmethod
    def _safe_serialize(record: StoredModel) -> dict | None:
        try:
            serialized = ModelRepository._serialize(record)
            ModelRecord.model_validate(serialized)
            return serialized
        except Exception as error:
            logger.warning(
                "Skipping malformed persisted model %s (%s).",
                record.model_id,
                type(error).__name__,
            )
            return None


model_repository = ModelRepository()
