from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, Integer, JSON, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


def utc_now():
    return datetime.now(timezone.utc)


class FinancialPolicy(Base):
    __tablename__ = "financial_policies"

    policy_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    external_execution_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_spend_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    spent_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    reserved_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class FinancialPolicyEvent(Base):
    __tablename__ = "financial_policy_events"

    event_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    actor_role: Mapped[str] = mapped_column(String(30), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class FinancialReservation(Base):
    __tablename__ = "financial_reservations"

    reservation_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    model_id: Mapped[str] = mapped_column(String(512), nullable=False)
    project_id: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    actual_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_basis: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FinancialScopedBudget(Base):
    """Persistent provider, model, or project budget enforced with reservations."""

    __tablename__ = "financial_scoped_budgets"

    scope_key: Mapped[str] = mapped_column(String(600), primary_key=True)
    scope_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    scope_id: Mapped[str] = mapped_column(String(512), nullable=False)
    max_spend_usd: Mapped[float] = mapped_column(Float, nullable=False)
    spent_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    reserved_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    period: Mapped[str] = mapped_column(String(12), nullable=False, default="lifetime", server_default="lifetime")
    window_key: Mapped[str] = mapped_column(String(10), nullable=False, default="all", server_default="all")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class FinancialReservationScope(Base):
    __tablename__ = "financial_reservation_scopes"

    reservation_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(600), primary_key=True)
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False)


class WorkflowProject(Base):
    __tablename__ = "workflow_projects"

    project_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(80), index=True)
    name: Mapped[str] = mapped_column(String(160))
    objective: Mapped[str] = mapped_column(String(20000))
    policy: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
