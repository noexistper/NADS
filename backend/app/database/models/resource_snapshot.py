from sqlalchemy import JSON, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class ResourceSnapshot(Base):
    __tablename__ = "resource_snapshots"
    __table_args__ = (Index("ix_resource_snapshots_sampled_at", "sampled_at"),)

    snapshot_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    sampled_at: Mapped[str] = mapped_column(String(40), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)


class RuntimePolicy(Base):
    """Per-provider admission limits and explicitly dedicated idle-unload targets."""
    __tablename__ = "runtime_policies"

    provider: Mapped[str] = mapped_column(String(100), primary_key=True)
    settings: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(80), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


class ModelActivity(Base):
    __tablename__ = "runtime_activity"

    provider: Mapped[str] = mapped_column(String(100), primary_key=True)
    model: Mapped[str] = mapped_column(String(512), primary_key=True)
    finished_at: Mapped[str] = mapped_column(String(40), nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)


class RuntimeWindow(Base):
    __tablename__ = "runtime_request_windows"

    provider: Mapped[str] = mapped_column(String(100), primary_key=True)
    timestamps: Mapped[list] = mapped_column(JSON, nullable=False)
