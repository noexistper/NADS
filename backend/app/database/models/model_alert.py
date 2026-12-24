
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)

from app.database.connection import Base


def utc_now():
    return datetime.now(timezone.utc)


class ModelAlert(Base):

    __tablename__ = "model_alerts"

    id = Column(Integer, primary_key=True, index=True)

    event_id = Column(
        Integer,
        ForeignKey("model_change_events.id"),
        nullable=False,
        unique=True,
        index=True,
    )

    model_id = Column(
        String(500),
        nullable=False,
        index=True,
    )

    provider = Column(
        String(100),
        nullable=False,
        index=True,
    )

    importance = Column(
        String(30),
        nullable=False,
        index=True,
    )

    importance_score = Column(
        Integer,
        nullable=False,
    )

    title = Column(
        String(300),
        nullable=False,
    )

    message = Column(
        Text,
        nullable=False,
    )

    status = Column(
        String(30),
        nullable=False,
        default="unread",
        index=True,
    )

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    acknowledged_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )
