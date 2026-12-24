from sqlalchemy import JSON, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class ResourceSnapshot(Base):
    __tablename__ = "resource_snapshots"
    __table_args__ = (Index("ix_resource_snapshots_sampled_at", "sampled_at"),)

    snapshot_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    sampled_at: Mapped[str] = mapped_column(String(40), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
