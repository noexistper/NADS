import hashlib
import json
import uuid
from datetime import timezone
from typing import Any

from sqlalchemy import func, select

from app.database.connection import SessionLocal, create_database
from app.database.models.stored_artifact import StoredArtifact
from app.schemas.content import ArtifactReference


MAX_ARTIFACT_BYTES = 10_000_000
MAX_WORKSPACE_ARTIFACT_BYTES = 100_000_000
MAX_PROVENANCE_BYTES = 16_384


class ArtifactIntegrityError(ValueError):
    pass


class ArtifactRepository:
    def __init__(self):
        self._database_initialized = False

    def _ensure_database(self):
        if not self._database_initialized:
            create_database()
            self._database_initialized = True

    def create(
        self,
        workspace_id: str,
        content: bytes,
        media_type: str,
        format: str,
        provenance: dict[str, Any] | None = None,
    ) -> ArtifactReference:
        if not content or len(content) > MAX_ARTIFACT_BYTES:
            raise ValueError(f"Artifact content must be between 1 and {MAX_ARTIFACT_BYTES} bytes.")
        if not isinstance(provenance or {}, dict):
            raise ValueError("Artifact provenance must be a JSON object.")
        try:
            provenance_json = json.dumps(
                provenance or {}, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            )
        except (TypeError, ValueError) as error:
            raise ValueError("Artifact provenance must contain finite JSON values.") from error
        if len(provenance_json.encode("utf-8")) > MAX_PROVENANCE_BYTES:
            raise ValueError(f"Artifact provenance must not exceed {MAX_PROVENANCE_BYTES} bytes.")
        self._ensure_database()
        digest = hashlib.sha256(content).hexdigest()
        artifact_id = f"artifact:{uuid.uuid4().hex}"
        db = SessionLocal()
        try:
            used = db.scalar(
                select(func.coalesce(func.sum(StoredArtifact.byte_length), 0)).where(
                    StoredArtifact.workspace_id == workspace_id
                )
            ) or 0
            if used + len(content) > MAX_WORKSPACE_ARTIFACT_BYTES:
                raise ValueError("Workspace artifact storage limit exceeded.")
            row = StoredArtifact(
                artifact_id=artifact_id,
                workspace_id=workspace_id,
                sha256=digest,
                byte_length=len(content),
                media_type=media_type,
                format=format,
                content=content,
                provenance_json=provenance_json,
            )
            db.add(row)
            db.commit()
            return ArtifactReference(
                artifact_id=artifact_id,
                sha256=digest,
                byte_length=len(content),
                media_type=media_type,
                format=format,
                provenance=provenance or {},
            )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def get(self, workspace_id: str, artifact_id: str) -> dict[str, Any] | None:
        self._ensure_database()
        with SessionLocal() as db:
            row = db.scalar(
                select(StoredArtifact).where(
                    StoredArtifact.workspace_id == workspace_id,
                    StoredArtifact.artifact_id == artifact_id,
                )
            )
            if row is None:
                return None
            digest = hashlib.sha256(row.content).hexdigest()
            if digest != row.sha256 or len(row.content) != row.byte_length:
                raise ArtifactIntegrityError("Stored artifact integrity check failed.")
            return {
                "artifact_id": row.artifact_id,
                "workspace_id": row.workspace_id,
                "sha256": digest,
                "byte_length": row.byte_length,
                "media_type": row.media_type,
                "format": row.format,
                "content": bytes(row.content),
                "provenance": json.loads(row.provenance_json),
                "created_at": row.created_at.replace(tzinfo=timezone.utc).isoformat()
                if row.created_at.tzinfo is None else row.created_at.isoformat(),
            }

    def list_for_workspace(self, workspace_id: str) -> list[dict[str, Any]]:
        self._ensure_database()
        with SessionLocal() as db:
            rows = db.scalars(
                select(StoredArtifact)
                .where(StoredArtifact.workspace_id == workspace_id)
                .order_by(StoredArtifact.created_at, StoredArtifact.artifact_id)
            ).all()
            return [
                {
                    "artifact_id": row.artifact_id,
                    "workspace_id": row.workspace_id,
                    "sha256": row.sha256,
                    "byte_length": row.byte_length,
                    "media_type": row.media_type,
                    "format": row.format,
                    "provenance": json.loads(row.provenance_json),
                    "created_at": row.created_at.replace(tzinfo=timezone.utc).isoformat()
                    if row.created_at.tzinfo is None else row.created_at.isoformat(),
                }
                for row in rows
            ]


artifact_repository = ArtifactRepository()
