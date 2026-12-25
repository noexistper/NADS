from datetime import datetime, timezone
from contextlib import contextmanager
import json
import math
import re
from threading import RLock
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database.connection import SessionLocal, create_database
from app.database.models.financial_policy import (
    FinancialPolicy, FinancialPolicyEvent, FinancialReservation,
    FinancialScopedBudget, FinancialReservationScope, WorkflowProject,
)


def managed_project(project_id):
    return bool(project_id and re.fullmatch("project_[a-f0-9]{32}", project_id))


class FinancialPolicyError(PermissionError):
    pass


class FinancialPolicyRepository:
    """Persist external-call policy, budget totals, reservations and policy history."""

    def __init__(self, session_factory: sessionmaker = SessionLocal, initializer=create_database, clock=None):
        self.sessions = session_factory
        self.initializer = initializer
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._initialized = False
        self._lock = RLock()

    def _now(self) -> datetime:
        value = self.clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _ensure(self):
        if not self._initialized:
            self.initializer()
            self._initialized = True

    @contextmanager
    def _write_transaction(self):
        """Serialize budget mutations across SQLite connections and workers."""
        with self._lock, self.sessions() as db:
            if db.get_bind().dialect.name == "sqlite":
                # SQLite's deferred transaction can let two workers read the same
                # remaining budget before either obtains the write lock.
                db.connection().exec_driver_sql("BEGIN IMMEDIATE")
                try:
                    yield db
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            else:
                with db.begin():
                    yield db

    @staticmethod
    def _snapshot(row: FinancialPolicy) -> dict:
        return {
            "external_execution_enabled": bool(row.external_execution_enabled),
            "max_spend_usd": row.max_spend_usd,
            "spent_usd": row.spent_usd,
            "reserved_usd": row.reserved_usd,
            "remaining_usd": max(0.0, row.max_spend_usd - row.spent_usd - row.reserved_usd),
            "budget_exceeded": row.spent_usd + row.reserved_usd > row.max_spend_usd,
            "overrun_usd": max(0.0, row.spent_usd + row.reserved_usd - row.max_spend_usd),
            "updated_at": row.updated_at.replace(tzinfo=timezone.utc).isoformat()
            if row.updated_at.tzinfo is None else row.updated_at.isoformat(),
        }

    def get_policy(self) -> dict:
        self._ensure()
        with self.sessions() as db:
            row = db.get(FinancialPolicy, "global")
            if row is None:
                return {
                    "external_execution_enabled": False,
                    "max_spend_usd": 0.0,
                    "spent_usd": 0.0,
                    "reserved_usd": 0.0,
                    "remaining_usd": 0.0,
                    "updated_at": None,
                }
            return self._snapshot(row)

    def update_policy(self, *, enabled: bool, max_spend_usd: float, actor_role: str) -> dict:
        self._ensure()
        if (
            not isinstance(enabled, bool)
            or isinstance(max_spend_usd, bool)
            or not isinstance(max_spend_usd, (int, float))
            or not math.isfinite(float(max_spend_usd))
            or max_spend_usd < 0
            or max_spend_usd > 1_000_000
        ):
            raise ValueError("Financial policy values are invalid.")
        with self._write_transaction() as db:
            row = db.get(FinancialPolicy, "global")
            if row is None:
                row = FinancialPolicy(policy_id="global")
                db.add(row)
                db.flush()
            if enabled and max_spend_usd < row.spent_usd + row.reserved_usd:
                raise ValueError("Budget cannot be reduced below spent and reserved funds.")
            row.external_execution_enabled = enabled
            row.max_spend_usd = max(float(max_spend_usd), row.spent_usd + row.reserved_usd)
            row.updated_at = datetime.now(timezone.utc)
            snapshot = self._snapshot(row)
            db.add(FinancialPolicyEvent(
                policy_id="global", actor_role=actor_role, action="policy_updated", snapshot=snapshot,
            ))
            db.flush()
            return snapshot

    @staticmethod
    def _scope_key(scope_type: str, scope_id: str, period: str = "lifetime", now: datetime | None = None) -> str:
        if scope_type == "provider":
            scope_id = scope_id.strip().lower()
        if period == "lifetime":
            return f"{scope_type}:{scope_id}"
        now = now or datetime.now(timezone.utc)
        window = now.strftime("%Y-%m-%d" if period == "daily" else "%Y-%m")
        return json.dumps(
            ["window", scope_type, scope_id, period, window],
            ensure_ascii=False,
            separators=(",", ":"),
        )

    @staticmethod
    def _scope_snapshot(row: FinancialScopedBudget) -> dict:
        return {
            "scope_type": row.scope_type,
            "scope_id": row.scope_id,
            "period": row.period,
            "window_key": row.window_key,
            "max_spend_usd": row.max_spend_usd,
            "spent_usd": row.spent_usd,
            "reserved_usd": row.reserved_usd,
            "remaining_usd": max(0.0, row.max_spend_usd - row.spent_usd - row.reserved_usd),
            "updated_at": row.updated_at.replace(tzinfo=timezone.utc).isoformat()
            if row.updated_at.tzinfo is None else row.updated_at.isoformat(),
        }

    def list_budgets(self, *, user_id: str | None = None, include_all_users: bool = True) -> list[dict]:
        self._ensure()
        with self.sessions() as db:
            rows = db.scalars(select(FinancialScopedBudget).order_by(
                FinancialScopedBudget.scope_type, FinancialScopedBudget.scope_id,
            )).all()
            if not include_all_users:
                owned = set(db.scalars(select(WorkflowProject.project_id).where(WorkflowProject.owner_id == user_id)))
                rows = [row for row in rows if (row.scope_type != "user" or row.scope_id == user_id)
                        and (row.scope_type != "project" or row.scope_id in owned)]
            return [self._scope_snapshot(row) for row in rows]

    def configure_budget(
        self, *, scope_type: str, scope_id: str, max_spend_usd: float,
        actor_role: str, period: str = "lifetime",
    ) -> dict:
        self._ensure()
        scope_type = scope_type.strip().lower() if isinstance(scope_type, str) else ""
        scope_id = scope_id.strip() if isinstance(scope_id, str) else ""
        if scope_type == "provider":
            scope_id = scope_id.lower()
        if scope_type not in {"provider", "model", "project", "user"} or not scope_id or len(scope_id) > 512:
            raise ValueError("Budget scope must be provider, model, project, or user with a bounded identifier.")
        period = period.strip().lower() if isinstance(period, str) else ""
        if period not in {"lifetime", "daily", "monthly"}:
            raise ValueError("Budget period must be lifetime, daily, or monthly.")
        if isinstance(max_spend_usd, bool) or not isinstance(max_spend_usd, (int, float)) \
                or not math.isfinite(float(max_spend_usd)) or not 0 < max_spend_usd <= 1_000_000:
            raise ValueError("Scoped budget must be finite, positive, and at most 1,000,000 USD.")
        now = self._now()
        key = self._scope_key(scope_type, scope_id, period, now)
        window_key = "all" if period == "lifetime" else now.strftime(
            "%Y-%m-%d" if period == "daily" else "%Y-%m"
        )
        with self._write_transaction() as db:
            if scope_type == "project" and managed_project(scope_id):
                from app.security.api_key import get_current_principal_id
                project = db.get(WorkflowProject, scope_id)
                if project is None or (actor_role != "admin" and project.owner_id != get_current_principal_id()):
                    raise ValueError("Project budget access denied.")
            row = db.get(FinancialScopedBudget, key)
            if row is None:
                row = FinancialScopedBudget(scope_key=key, scope_type=scope_type, scope_id=scope_id,
                                            max_spend_usd=float(max_spend_usd), period=period,
                                            window_key=window_key)
                db.add(row)
                db.flush()
            elif max_spend_usd < row.spent_usd + row.reserved_usd:
                raise ValueError("Budget cannot be reduced below spent and reserved funds.")
            else:
                row.max_spend_usd = float(max_spend_usd)
                row.updated_at = datetime.now(timezone.utc)
            snapshot = self._scope_snapshot(row)
            db.add(FinancialPolicyEvent(
                policy_id="global", actor_role=actor_role, action="scoped_budget_updated",
                snapshot=snapshot,
            ))
            db.flush()
            return snapshot

    @staticmethod
    def _project_snapshot(row):
        return {"project_id": row.project_id, "name": row.name, "objective": row.objective,
                "policy": row.policy, "created_at": row.created_at.isoformat()}

    def save_project(self, owner_id, name, objective, policy, project_id=None):
        self._ensure()
        with self._write_transaction() as db:
            if project_id:
                row = db.get(WorkflowProject, project_id)
                if not row or row.owner_id != owner_id:
                    raise FinancialPolicyError("Project not found.")
                row.name, row.objective, row.policy = name, objective, policy
            else:
                row = WorkflowProject(project_id="project_" + uuid4().hex, owner_id=owner_id,
                                      name=name, objective=objective, policy=policy)
                db.add(row)
            db.flush()
            db.add(FinancialPolicyEvent(policy_id="global", actor_role="owner", action="project_policy_updated",
                                        snapshot={"project_id": row.project_id, "policy": policy,
                                                  "owner_id": owner_id}))
            return self._project_snapshot(row)

    def projects(self, owner_id):
        self._ensure()
        with self.sessions() as db:
            rows = db.scalars(select(WorkflowProject).where(WorkflowProject.owner_id == owner_id)
                              .order_by(WorkflowProject.created_at.desc()))
            return [self._project_snapshot(row) for row in rows]

    @staticmethod
    def _authorize_project(db, project_id, user_id, provider, model_id, external):
        row = db.get(WorkflowProject, project_id)
        if not row or row.owner_id != user_id:
            raise FinancialPolicyError("Project not found for this user.")
        policy = row.policy
        if policy["paused"]:
            raise FinancialPolicyError("This project is paused.")
        if external and policy["local_only"]:
            raise FinancialPolicyError("Project is restricted to local execution.")
        if policy["allowed_providers"] and provider.casefold() not in policy["allowed_providers"]:
            raise FinancialPolicyError("Project provider restriction denied execution.")
        if model_id in policy["excluded_models"]:
            raise FinancialPolicyError("Model is excluded from this project.")

    def authorize_project(self, **kwargs):
        self._ensure()
        with self.sessions() as db:
            self._authorize_project(db, **kwargs)

    def reserve(
        self, *, provider: str, model_id: str, amount_usd: float,
        project_id: str | None = None, user_id: str | None = None,
        additional_project_ids: list[str] | None = None,
    ) -> str:
        self._ensure()
        if (
            isinstance(amount_usd, bool) or not isinstance(amount_usd, (int, float))
            or not math.isfinite(float(amount_usd)) or amount_usd < 0
        ):
            raise FinancialPolicyError("A non-negative cost reservation is required for external execution.")
        with self._write_transaction() as db:
            row = db.get(FinancialPolicy, "global")
            if row is None or not row.external_execution_enabled:
                raise FinancialPolicyError("External execution is disabled by the persistent financial policy.")
            if row.spent_usd + row.reserved_usd + amount_usd > row.max_spend_usd:
                raise FinancialPolicyError("Configured external-provider spending budget is exhausted.")
            if additional_project_ids is None:
                additional_project_ids = []
            if (not isinstance(additional_project_ids, list) or len(additional_project_ids) > 16
                    or any(not isinstance(scope_id, str) or not scope_id or len(scope_id) > 512
                           or scope_id != scope_id.strip() for scope_id in additional_project_ids)):
                raise FinancialPolicyError("Additional financial scopes are invalid.")
            additional_project_ids = list(dict.fromkeys(additional_project_ids))
            project_scopes = list(dict.fromkeys(
                scope_id for scope_id in [project_id, *additional_project_ids] if scope_id
            ))
            for scope_id in project_scopes:
                if managed_project(scope_id):
                    self._authorize_project(db, scope_id, user_id, provider, model_id, True)
            scopes = [("provider", provider), ("model", model_id)]
            scopes.extend(("project", scope_id) for scope_id in project_scopes)
            if user_id:
                if len(user_id) > 512:
                    raise FinancialPolicyError("User budget identity is invalid.")
                scopes.append(("user", user_id))
            scope_keys = []
            now = self._now()
            for scope_type, scope_id in scopes:
                scope_keys.append(self._scope_key(scope_type, scope_id, "lifetime", now))
                for period in ("daily", "monthly"):
                    current_key = self._scope_key(scope_type, scope_id, period, now)
                    active = db.get(FinancialScopedBudget, current_key)
                    if active is None:
                        latest = db.scalars(
                            select(FinancialScopedBudget)
                            .where(
                                FinancialScopedBudget.scope_type == scope_type,
                                FinancialScopedBudget.scope_id == (
                                    scope_id.strip().lower() if scope_type == "provider" else scope_id
                                ),
                                FinancialScopedBudget.period == period,
                            )
                            .order_by(FinancialScopedBudget.window_key.desc())
                            .limit(1)
                        ).first()
                        if latest is not None:
                            window = now.strftime("%Y-%m-%d" if period == "daily" else "%Y-%m")
                            active = FinancialScopedBudget(
                                scope_key=current_key, scope_type=scope_type,
                                scope_id=latest.scope_id, max_spend_usd=latest.max_spend_usd,
                                spent_usd=0.0, reserved_usd=0.0, period=period, window_key=window,
                            )
                            db.add(active)
                    if active is not None:
                        scope_keys.append(current_key)
            db.flush()
            scoped_rows = [db.get(FinancialScopedBudget, key) for key in scope_keys]
            for scoped in scoped_rows:
                if scoped and scoped.spent_usd + scoped.reserved_usd + amount_usd > scoped.max_spend_usd:
                    raise FinancialPolicyError(
                        f"Configured {scoped.scope_type} spending budget is exhausted."
                    )
            reservation_id = uuid4().hex
            row.reserved_usd += float(amount_usd)
            db.add(FinancialReservation(
                reservation_id=reservation_id,
                provider=provider,
                model_id=model_id,
                user_id=user_id,
                project_id=next((scope_id for scope_id in project_scopes if managed_project(scope_id)), project_id),
                amount_usd=float(amount_usd),
                status="reserved",
            ))
            for key, scoped in zip(scope_keys, scoped_rows):
                if scoped:
                    scoped.reserved_usd += float(amount_usd)
                    db.add(FinancialReservationScope(
                        reservation_id=reservation_id, scope_key=key, amount_usd=float(amount_usd),
                    ))
            return reservation_id

    @staticmethod
    def _settle_scopes(db, reservation_id: str, *, amount_usd: float | None, held: bool) -> list[str]:
        over_budget = []
        links = db.scalars(select(FinancialReservationScope).where(
            FinancialReservationScope.reservation_id == reservation_id,
        )).all()
        for link in links:
            scoped = db.get(FinancialScopedBudget, link.scope_key)
            if scoped is None:
                continue
            if held:
                continue
            scoped.reserved_usd = max(0.0, scoped.reserved_usd - link.amount_usd)
            scoped.spent_usd += max(0.0, float(amount_usd or 0.0))
            if scoped.spent_usd + scoped.reserved_usd > scoped.max_spend_usd:
                over_budget.append(f"{scoped.scope_type}:{scoped.scope_id}")
        return over_budget

    def settle(self, reservation_id: str, amount_usd: float | None, basis: str) -> dict:
        self._ensure()
        with self._write_transaction() as db:
            reservation = db.get(FinancialReservation, reservation_id)
            if reservation is None or reservation.status != "reserved":
                raise FinancialPolicyError("Financial reservation is not active.")
            policy = db.get(FinancialPolicy, "global")
            if policy is None:
                raise FinancialPolicyError("Persistent financial policy is missing.")
            policy.reserved_usd = max(0.0, policy.reserved_usd - reservation.amount_usd)
            if amount_usd is None or basis == "unknown":
                # Keep the original reserve held until an operator reconciles it.
                policy.reserved_usd += reservation.amount_usd
                reservation.status = "unknown_held"
                reservation.actual_cost_usd = None
                self._settle_scopes(db, reservation_id, amount_usd=None, held=True)
            else:
                policy.spent_usd += max(0.0, float(amount_usd))
                scoped_over_budget = self._settle_scopes(
                    db, reservation_id, amount_usd=float(amount_usd), held=False,
                )
                reservation.status = (
                    "settled_over_budget"
                    if policy.spent_usd + policy.reserved_usd > policy.max_spend_usd or scoped_over_budget
                    else "settled"
                )
                reservation.actual_cost_usd = float(amount_usd)
            reservation.cost_basis = basis
            reservation.completed_at = datetime.now(timezone.utc)
            return {**self._snapshot(policy), "reservation_status": reservation.status}

    def list_history(self, limit: int = 100) -> list[dict]:
        self._ensure()
        with self.sessions() as db:
            rows = db.scalars(
                select(FinancialPolicyEvent).order_by(FinancialPolicyEvent.event_id.desc()).limit(limit)
            ).all()
            return [
                {
                    "event_id": row.event_id,
                    "actor_role": row.actor_role,
                    "action": row.action,
                    "snapshot": row.snapshot,
                    "created_at": row.created_at.replace(tzinfo=timezone.utc).isoformat()
                    if row.created_at.tzinfo is None else row.created_at.isoformat(),
                }
                for row in rows
            ]

    def list_reservations(
        self, limit: int = 100, *, user_id: str | None = None, include_all_users: bool = True,
    ) -> list[dict]:
        self._ensure()
        with self.sessions() as db:
            query = select(FinancialReservation)
            if not include_all_users:
                query = query.where(FinancialReservation.user_id == user_id)
            rows = db.scalars(
                query
                .order_by(FinancialReservation.created_at.desc())
                .limit(limit)
            ).all()
            return [
                {
                    "reservation_id": row.reservation_id,
                    "provider": row.provider,
                    "model_id": row.model_id,
                    "user_id": row.user_id, "project_id": row.project_id,
                    "reserved_usd": row.amount_usd,
                    "actual_cost_usd": row.actual_cost_usd,
                    "cost_basis": row.cost_basis,
                    "status": row.status,
                    "created_at": row.created_at.replace(tzinfo=timezone.utc).isoformat()
                    if row.created_at.tzinfo is None else row.created_at.isoformat(),
                }
                for row in rows
            ]

    def reconcile(
        self, reservation_id: str, amount_usd: float, basis: str, actor_role: str,
    ) -> dict:
        self._ensure()
        if (
            isinstance(amount_usd, bool) or not isinstance(amount_usd, (int, float))
            or not math.isfinite(float(amount_usd)) or amount_usd < 0
        ):
            raise ValueError("Reconciled cost must be a finite non-negative USD amount.")
        with self._write_transaction() as db:
            reservation = db.get(FinancialReservation, reservation_id)
            from app.security.api_key import get_current_principal_id
            if (reservation and actor_role != "admin" and reservation.user_id is not None
                    and reservation.user_id != get_current_principal_id()):
                raise ValueError("Reservation is not available to this user.")
            if reservation is None or reservation.status not in {"reserved", "unknown_held"}:
                raise ValueError("Reservation is missing or is not awaiting reconciliation.")
            policy = db.get(FinancialPolicy, "global")
            if policy is None:
                raise ValueError("Persistent financial policy is missing.")
            policy.reserved_usd = max(0.0, policy.reserved_usd - reservation.amount_usd)
            policy.spent_usd += float(amount_usd)
            scoped_over_budget = self._settle_scopes(
                db, reservation_id, amount_usd=float(amount_usd), held=False,
            )
            reservation.status = (
                "reconciled_over_budget"
                if policy.spent_usd + policy.reserved_usd > policy.max_spend_usd or scoped_over_budget
                else "reconciled"
            )
            reservation.actual_cost_usd = float(amount_usd)
            reservation.cost_basis = basis
            reservation.completed_at = datetime.now(timezone.utc)
            snapshot = {**self._snapshot(policy), "reservation_id": reservation_id,
                        "reconciled_cost_usd": float(amount_usd), "cost_basis": basis,
                        "scoped_budget_overruns": scoped_over_budget}
            db.add(FinancialPolicyEvent(
                policy_id="global", actor_role=actor_role,
                action="reservation_reconciled", snapshot=snapshot,
            ))
            db.flush()
            return snapshot


financial_policy_repository = FinancialPolicyRepository()
