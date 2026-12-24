
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    JSON,
    String,
    Text,
)

from app.database.connection import Base


def utc_now():
    return datetime.now(timezone.utc)


class DiscoveryHistory(Base):

    __tablename__ = "discovery_history"

    id = Column(Integer, primary_key=True, index=True)

    run_id = Column(String(100), unique=True, nullable=False, index=True)

    trigger_type = Column(
        String(30),
        nullable=False,
        default="manual",
    )

    query = Column(String(500), nullable=False)

    started_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    completed_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    duration_seconds = Column(Float, nullable=True)

    status = Column(
        String(30),
        nullable=False,
        default="running",
    )

    models_discovered = Column(Integer, default=0, nullable=False)

    models_inserted = Column(Integer, default=0, nullable=False)

    models_updated = Column(Integer, default=0, nullable=False)

    github_repositories = Column(Integer, default=0, nullable=False)

    source_summary = Column(JSON, nullable=True)

    errors = Column(JSON, nullable=True)

    error_message = Column(Text, nullable=True)

    is_successful = Column(Boolean, default=False, nullable=False)
