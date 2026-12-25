from datetime import datetime, timezone
from threading import RLock

from sqlalchemy import select

from app.database.connection import SessionLocal, create_database
from app.database.models.model_selection_policy import ModelSelectionPolicy, ModelSelectionPolicyEvent
from app.database.models.financial_policy import WorkflowProject
from app.security.api_key import get_current_principal_id


class ModelSelectionPolicyRepository:
    def __init__(self, session_factory=SessionLocal, initializer=create_database):
        self.sessions = session_factory
        self.initializer = initializer
        self._initialized = False
        self._lock = RLock()

    def _ensure(self):
        if not self._initialized:
            self.initializer()
            self._initialized = True

    @staticmethod
    def _snapshot(row):
        return {
            "selection_mode": row.selection_mode,
            "allowed_provider_names": list(row.allowed_provider_names or []),
            "preferred_model_ids": list(row.preferred_model_ids or []),
            "pinned_model_ids": list(row.pinned_model_ids or []),
            "excluded_model_ids": list(row.excluded_model_ids or []),
            "local_only": bool(row.local_only),
            "updated_at": row.updated_at.replace(tzinfo=timezone.utc).isoformat()
            if row.updated_at.tzinfo is None else row.updated_at.isoformat(),
        }

    @staticmethod
    def _policy_id(owner_id: str | None) -> str:
        return f"user:{owner_id}" if owner_id else "global"

    @staticmethod
    def _project_policy_id(project_id: str) -> str:
        return f"project:{project_id}"

    @staticmethod
    def _authorize_project(db, project_id: str, owner_id: str | None) -> None:
        project = db.get(WorkflowProject, project_id)
        if project is None or (owner_id is not None and project.owner_id != owner_id):
            raise PermissionError("Project model-selection policy access denied.")

    def get_policy(self, owner_id: str | None = None, project_id: str | None = None):
        self._ensure()
        with self.sessions() as db:
            if project_id is not None:
                self._authorize_project(db, project_id, owner_id)
                row = db.get(ModelSelectionPolicy, self._project_policy_id(project_id))
                if row is not None:
                    return self._snapshot(row)
            row = db.get(ModelSelectionPolicy, self._policy_id(owner_id))
            if row is None and owner_id is not None:
                row = db.get(ModelSelectionPolicy, "global")
            if row is None:
                return {
                    "selection_mode": "authorized_auto",
                    "allowed_provider_names": [], "preferred_model_ids": [],
                    "pinned_model_ids": [], "excluded_model_ids": [], "local_only": False,
                    "updated_at": None,
                }
            return self._snapshot(row)

    def update_policy(
        self, *, values: dict, actor_role: str, owner_id: str | None = None,
        project_id: str | None = None,
    ):
        self._ensure()
        allowed = {
            "selection_mode", "allowed_provider_names", "preferred_model_ids",
            "pinned_model_ids", "excluded_model_ids", "local_only",
        }
        if set(values) != allowed or values["selection_mode"] not in {
            "manual", "recommend_then_confirm", "authorized_auto",
        }:
            raise ValueError("Model selection policy is invalid.")
        with self._lock, self.sessions.begin() as db:
            if project_id is not None:
                self._authorize_project(db, project_id, owner_id)
                policy_id = self._project_policy_id(project_id)
            else:
                policy_id = self._policy_id(owner_id)
            row = db.get(ModelSelectionPolicy, policy_id)
            if row is None:
                row = ModelSelectionPolicy(policy_id=policy_id)
                db.add(row)
                db.flush()
            for key, value in values.items():
                setattr(row, key, value)
            row.updated_at = datetime.now(timezone.utc)
            snapshot = self._snapshot(row)
            db.add(ModelSelectionPolicyEvent(
                policy_id=policy_id, actor_role=actor_role,
                action="selection_policy_updated", snapshot=snapshot,
            ))
            db.flush()
            return snapshot

    def permission_reason(
        self, *, provider_name: str, model_id: str, execution_scope: str,
        project_id: str | None = None,
    ) -> str | None:
        policy = self.get_policy(get_current_principal_id(), project_id=project_id)
        provider = provider_name.strip().casefold()
        allowed = {item.casefold() for item in policy["allowed_provider_names"]}
        if allowed and provider not in allowed:
            return "Provider is outside the saved model-selection policy."
        if policy["local_only"] and execution_scope != "local":
            return "The saved model-selection policy permits local execution only."
        model = model_id.strip()
        if model and model != "unknown":
            if model in policy["excluded_model_ids"]:
                return "Model is excluded by the saved model-selection policy."
            pinned = set(policy["pinned_model_ids"])
            if pinned and model not in pinned:
                return "Model is outside the pinned model selection."
        return None

    def list_history(self, limit=100, owner_id: str | None = None, project_id: str | None = None):
        self._ensure()
        with self.sessions() as db:
            statement = select(ModelSelectionPolicyEvent)
            policy_ids = ["global"]
            if owner_id is not None:
                policy_ids.append(self._policy_id(owner_id))
            if project_id is not None:
                self._authorize_project(db, project_id, owner_id)
                policy_ids.append(self._project_policy_id(project_id))
            if owner_id is not None or project_id is not None:
                statement = statement.where(ModelSelectionPolicyEvent.policy_id.in_(policy_ids))
            rows = db.scalars(
                statement
                .order_by(ModelSelectionPolicyEvent.event_id.desc()).limit(limit)
            ).all()
            return [{
                "event_id": row.event_id, "actor_role": row.actor_role,
                "action": row.action, "snapshot": row.snapshot,
                "created_at": row.created_at.replace(tzinfo=timezone.utc).isoformat()
                if row.created_at.tzinfo is None else row.created_at.isoformat(),
            } for row in rows]


model_selection_policy_repository = ModelSelectionPolicyRepository()
