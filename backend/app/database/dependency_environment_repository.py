from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select

from app.database.connection import SessionLocal
from app.database.models.dependency_environment import DependencyEnvironment


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DependencyEnvironmentRepository:
    def __init__(self, session_factory=SessionLocal):
        self.sessions = session_factory

    @staticmethod
    def _serialize(environment: DependencyEnvironment) -> dict:
        return {
            "environment_id": environment.environment_id,
            "workspace_id": environment.workspace_id,
            "manifest_sha256": environment.manifest_sha256,
            "dependencies": environment.dependencies,
            "source": environment.source,
            "status": environment.status,
            "volume_name": environment.volume_name,
            "lock": environment.lock,
            "lock_sha256": environment.lock_sha256,
            "approved_at": environment.approved_at,
            "created_at": environment.created_at,
            "updated_at": environment.updated_at,
            "error": environment.error,
        }

    def create(self, workspace_id: str, manifest_sha256: str, dependencies: list[dict], source: str) -> dict:
        now = _now()
        environment_id = uuid4().hex
        environment = DependencyEnvironment(
            environment_id=environment_id,
            workspace_id=workspace_id,
            manifest_sha256=manifest_sha256,
            dependencies=dependencies,
            source=source,
            status="pending_approval",
            volume_name=f"nads-deps-{environment_id}",
            created_at=now,
            updated_at=now,
        )
        with self.sessions.begin() as db:
            db.add(environment)
            db.flush()
            return self._serialize(environment)

    def get(self, environment_id: str) -> dict | None:
        with self.sessions() as db:
            environment = db.get(DependencyEnvironment, environment_id)
            return self._serialize(environment) if environment else None

    def list_for_workspace(self, workspace_id: str, limit: int = 20) -> list[dict]:
        query = (
            select(DependencyEnvironment)
            .where(DependencyEnvironment.workspace_id == workspace_id)
            .order_by(DependencyEnvironment.created_at.desc(), DependencyEnvironment.environment_id.desc())
            .limit(max(1, min(limit, 100)))
        )
        with self.sessions() as db:
            return [self._serialize(item) for item in db.scalars(query)]

    def begin_approval(self, environment_id: str) -> tuple[dict | None, str | None]:
        with self.sessions.begin() as db:
            environment = db.get(DependencyEnvironment, environment_id)
            if environment is None:
                return None, "Dependency environment request not found."
            if environment.status != "pending_approval":
                return self._serialize(environment), "Dependency environment request is no longer awaiting approval."
            now = _now()
            environment.status = "acquiring"
            environment.approved_at = now
            environment.updated_at = now
            environment.error = None
            return self._serialize(environment), None

    def finish_acquisition(self, environment_id: str, lock: list[dict], lock_sha256: str) -> dict | None:
        with self.sessions.begin() as db:
            environment = db.get(DependencyEnvironment, environment_id)
            if environment is None or environment.status != "acquiring":
                return None
            environment.status = "ready"
            environment.lock = lock
            environment.lock_sha256 = lock_sha256
            environment.updated_at = _now()
            environment.error = None
            return self._serialize(environment)

    def fail_acquisition(self, environment_id: str, error: str) -> None:
        with self.sessions.begin() as db:
            environment = db.get(DependencyEnvironment, environment_id)
            if environment is None or environment.status != "acquiring":
                return
            environment.status = "failed"
            environment.error = error[:250]
            environment.updated_at = _now()


dependency_environment_repository = DependencyEnvironmentRepository()

