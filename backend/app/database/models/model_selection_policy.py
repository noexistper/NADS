from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


def utc_now():
    return datetime.now(timezone.utc)


class ModelSelectionPolicy(Base):
    __tablename__ = "model_selection_policies"

    policy_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    selection_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="authorized_auto")
    allowed_provider_names: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    preferred_model_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    pinned_model_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    excluded_model_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    local_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ModelSelectionPolicyEvent(Base):
    __tablename__ = "model_selection_policy_events"

    event_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_id: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    actor_role: Mapped[str] = mapped_column(String(30), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
