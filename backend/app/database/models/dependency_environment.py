from sqlalchemy import JSON, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class DependencyEnvironment(Base):
    __tablename__ = "dependency_environments"
    __table_args__ = (Index("ix_dependency_environments_workspace", "workspace_id", "created_at"),)

    environment_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    dependencies: Mapped[list] = mapped_column(JSON, nullable=False)
    source: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    volume_name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    lock: Mapped[list | None] = mapped_column(JSON)
    lock_sha256: Mapped[str | None] = mapped_column(String(64))
    approved_at: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    error: Mapped[str | None] = mapped_column(String(250))

