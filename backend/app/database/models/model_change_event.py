
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    String,
    Text,
    JSON,
)

from app.database.connection import Base

def utc_now():
    return datetime.now(timezone.utc)

class ModelChangeEvent(Base):

    __tablename__ = "model_change_events"

    id = Column(Integer, primary_key=True, index=True)

    model_id = Column(String(500), nullable=False, index=True)

    provider = Column(String(100), nullable=False, index=True)

    change_type = Column(String(50), nullable=False, index=True)

    field_name = Column(String(200), nullable=True)

    previous_value = Column(JSON, nullable=True)

    new_value = Column(JSON, nullable=True)

    discovery_run_id = Column(String(100), nullable=True, index=True)

    description = Column(Text, nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )