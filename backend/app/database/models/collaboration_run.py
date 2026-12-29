from sqlalchemy import Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class CollaborationRun(Base):
    __tablename__ = "collaboration_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        String(32), unique=True, index=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    task: Mapped[str] = mapped_column(Text, nullable=False)
    budget_scope_id: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    owner_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    agent_count: Mapped[int] = mapped_column(Integer, nullable=False)
    agents: Mapped[list] = mapped_column(JSON, nullable=False)
    task_dependencies: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    results: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    synthesis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    started_at: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    completed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
