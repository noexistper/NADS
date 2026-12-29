
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base

def utc_now():
    return datetime.now(timezone.utc)

class StoredModel(Base):

    __tablename__ = "models"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    model_id: Mapped[str] = mapped_column(
        String(512),
        unique=True,
        index=True,
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )

    provider: Mapped[str] = mapped_column(
        String(100),
        index=True,
        nullable=False,
    )

    provider_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    capabilities: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    metadata_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    provider_metadata: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    api_endpoint: Mapped[str | None] = mapped_column(
        String(2048),
        nullable=True,
    )

    cost_per_million_input_tokens: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    cost_per_million_output_tokens: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    capability_evidence: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    capability_evidence_metadata: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="{}",
    )

    tags: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    first_discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    last_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )
