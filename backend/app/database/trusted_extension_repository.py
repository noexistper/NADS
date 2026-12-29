from datetime import datetime, timezone
import re

from sqlalchemy import desc, select

from app.database.connection import SessionLocal, create_database
from app.database.models.trusted_extension import TrustedExtension
from app.database.models.trusted_extension_event import TrustedExtensionEvent


class TrustedExtensionRepository:
    """Persistent allowlist for code already installed by a trusted operator."""

    def __init__(self, session_factory=SessionLocal, initializer=create_database):
        self.sessions = session_factory
        self.initializer = initializer
        self._initialized = False

    def _ensure(self):
        if not self._initialized:
            self.initializer()
            self._initialized = True

    @staticmethod
    def _serialize(row):
        return {
            "extension_id": row.extension_id, "kind": row.kind, "version": row.version,
            "package_sha256": row.package_sha256, "provider_name": row.provider_name,
            "protocol": row.protocol, "operations": row.operations,
            "metadata": row.metadata_json, "state": row.state,
            "submitted_by": row.submitted_by, "reviewed_by": row.reviewed_by,
            "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat(),
        }

    def submit(self, manifest: dict, actor_id: str) -> dict:
        self._ensure()
        extension_id = manifest["extension_id"]
        with self.sessions() as db:
            existing = db.get(TrustedExtension, extension_id)
            if existing:
                if existing.package_sha256 == manifest["package_sha256"] and existing.version == manifest["version"]:
                    return self._serialize(existing)
                raise ValueError("Extension identity is already assigned to another version or digest.")
            row = TrustedExtension(
                extension_id=extension_id, kind=manifest["kind"], version=manifest["version"],
                package_sha256=manifest["package_sha256"], provider_name=manifest.get("provider_name"),
                protocol=manifest["protocol"], operations=manifest["operations"],
                metadata_json=manifest.get("metadata", {}), state="pending", submitted_by=actor_id,
            )
            db.add(row)
            db.add(TrustedExtensionEvent(
                extension_id=extension_id, action="submitted", actor_id=actor_id,
                package_sha256=manifest["package_sha256"],
            ))
            db.commit()
            db.refresh(row)
            return self._serialize(row)

    def review(self, extension_id: str, package_sha256: str, actor_id: str, *, trust: bool) -> dict | None:
        self._ensure()
        if not re.fullmatch(r"[0-9a-f]{64}", package_sha256):
            raise ValueError("A lowercase SHA-256 digest is required.")
        with self.sessions() as db:
            row = db.get(TrustedExtension, extension_id)
            if row is None:
                return None
            if row.package_sha256 != package_sha256:
                raise ValueError("Reviewed digest does not match the submitted extension.")
            if row.state == "revoked" and trust:
                raise ValueError("A revoked extension must be submitted as a new version for review.")
            row.state = "trusted" if trust else "revoked"
            row.reviewed_by = actor_id
            row.updated_at = datetime.now(timezone.utc)
            db.add(TrustedExtensionEvent(
                extension_id=extension_id, action=row.state, actor_id=actor_id,
                package_sha256=package_sha256,
            ))
            db.commit()
            db.refresh(row)
            return self._serialize(row)

    def get(self, extension_id: str) -> dict | None:
        self._ensure()
        with self.sessions() as db:
            row = db.get(TrustedExtension, extension_id)
            return self._serialize(row) if row else None

    def for_provider(self, provider_name: str) -> list[dict]:
        """Return operator-reviewed provider identities used to fence direct registration."""
        self._ensure()
        with self.sessions() as db:
            rows = db.scalars(select(TrustedExtension).where(
                TrustedExtension.provider_name.is_not(None),
            )).all()
            return [self._serialize(row) for row in rows
                    if row.provider_name.casefold() == provider_name.casefold()]

    def list_all(self) -> list[dict]:
        self._ensure()
        with self.sessions() as db:
            return [self._serialize(row) for row in db.scalars(select(TrustedExtension).order_by(TrustedExtension.extension_id)).all()]

    def history(self, extension_id: str, limit: int = 100) -> list[dict]:
        self._ensure()
        with self.sessions() as db:
            return [{
                "event_id": row.event_id, "extension_id": row.extension_id,
                "action": row.action, "actor_id": row.actor_id,
                "package_sha256": row.package_sha256, "created_at": row.created_at.isoformat(),
            } for row in db.scalars(
                select(TrustedExtensionEvent).where(
                    TrustedExtensionEvent.extension_id == extension_id,
                ).order_by(desc(TrustedExtensionEvent.event_id)).limit(limit)
            ).all()]


trusted_extension_repository = TrustedExtensionRepository()
