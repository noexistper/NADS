from sqlalchemy import Float, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class BenchmarkRun(Base):
    __tablename__ = "benchmark_runs"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )
    benchmark_id: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        index=True,
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    owner_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    score_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_tests: Mapped[int] = mapped_column(Integer, nullable=False)
    successful_tests: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_tests: Mapped[int] = mapped_column(Integer, nullable=False)
    passed_tests: Mapped[int] = mapped_column(Integer, nullable=False)
    scored_failed_tests: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False)
    scoring_method: Mapped[str] = mapped_column(String(100), nullable=False)
    category_scores: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    results: Mapped[list] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    started_at: Mapped[str] = mapped_column(String(40), nullable=False)
    completed_at: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
