from datetime import datetime, timezone
from threading import RLock

from sqlalchemy import select

from app.database.connection import SessionLocal, create_database
from app.database.models.model_selection_policy import ModelSelectionPolicy, ModelSelectionPolicyEvent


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

    def get_policy(self):
        self._ensure()
        with self.sessions() as db:
            row = db.get(ModelSelectionPolicy, "global")
            if row is None:
                return {
                    "selection_mode": "authorized_auto",
                    "allowed_provider_names": [], "preferred_model_ids": [],
                    "pinned_model_ids": [], "excluded_model_ids": [], "local_only": False,
                    "updated_at": None,
                }
            return self._snapshot(row)

    def update_policy(self, *, values: dict, actor_role: str):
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
            row = db.get(ModelSelectionPolicy, "global")
            if row is None:
                row = ModelSelectionPolicy(policy_id="global")
                db.add(row)
                db.flush()
            for key, value in values.items():
                setattr(row, key, value)
            row.updated_at = datetime.now(timezone.utc)
            snapshot = self._snapshot(row)
            db.add(ModelSelectionPolicyEvent(
                policy_id="global", actor_role=actor_role,
                action="selection_policy_updated", snapshot=snapshot,
            ))
            db.flush()
            return snapshot

    def permission_reason(self, *, provider_name: str, model_id: str, execution_scope: str) -> str | None:
        policy = self.get_policy()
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

    def list_history(self, limit=100):
        self._ensure()
        with self.sessions() as db:
            rows = db.scalars(
                select(ModelSelectionPolicyEvent)
                .order_by(ModelSelectionPolicyEvent.event_id.desc()).limit(limit)
            ).all()
            return [{
                "event_id": row.event_id, "actor_role": row.actor_role,
                "action": row.action, "snapshot": row.snapshot,
                "created_at": row.created_at.replace(tzinfo=timezone.utc).isoformat()
                if row.created_at.tzinfo is None else row.created_at.isoformat(),
            } for row in rows]


model_selection_policy_repository = ModelSelectionPolicyRepository()
