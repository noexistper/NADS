from datetime import datetime, timezone
from contextlib import contextmanager
import math
from threading import RLock
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database.connection import SessionLocal, create_database
from app.database.models.financial_policy import FinancialPolicy, FinancialPolicyEvent, FinancialReservation


class FinancialPolicyError(PermissionError):
    pass


class FinancialPolicyRepository:
    """Persist external-call policy, budget totals, reservations and policy history."""

    def __init__(self, session_factory: sessionmaker = SessionLocal, initializer=create_database):
        self.sessions = session_factory
        self.initializer = initializer
        self._initialized = False
        self._lock = RLock()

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

    def reserve(self, *, provider: str, model_id: str, amount_usd: float) -> str:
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
            reservation_id = uuid4().hex
            row.reserved_usd += float(amount_usd)
            db.add(FinancialReservation(
                reservation_id=reservation_id,
                provider=provider,
                model_id=model_id,
                amount_usd=float(amount_usd),
                status="reserved",
            ))
            return reservation_id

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
            else:
                policy.spent_usd += max(0.0, float(amount_usd))
                reservation.status = (
                    "settled_over_budget"
                    if policy.spent_usd + policy.reserved_usd > policy.max_spend_usd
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

    def list_reservations(self, limit: int = 100) -> list[dict]:
        self._ensure()
        with self.sessions() as db:
            rows = db.scalars(
                select(FinancialReservation)
                .order_by(FinancialReservation.created_at.desc())
                .limit(limit)
            ).all()
            return [
                {
                    "reservation_id": row.reservation_id,
                    "provider": row.provider,
                    "model_id": row.model_id,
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
            if reservation is None or reservation.status not in {"reserved", "unknown_held"}:
                raise ValueError("Reservation is missing or is not awaiting reconciliation.")
            policy = db.get(FinancialPolicy, "global")
            if policy is None:
                raise ValueError("Persistent financial policy is missing.")
            policy.reserved_usd = max(0.0, policy.reserved_usd - reservation.amount_usd)
            policy.spent_usd += float(amount_usd)
            reservation.status = (
                "reconciled_over_budget"
                if policy.spent_usd + policy.reserved_usd > policy.max_spend_usd
                else "reconciled"
            )
            reservation.actual_cost_usd = float(amount_usd)
            reservation.cost_basis = basis
            reservation.completed_at = datetime.now(timezone.utc)
            snapshot = {**self._snapshot(policy), "reservation_id": reservation_id,
                        "reconciled_cost_usd": float(amount_usd), "cost_basis": basis}
            db.add(FinancialPolicyEvent(
                policy_id="global", actor_role=actor_role,
                action="reservation_reconciled", snapshot=snapshot,
            ))
            db.flush()
            return snapshot


financial_policy_repository = FinancialPolicyRepository()
