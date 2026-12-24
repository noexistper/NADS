from sqlalchemy import select

from app.database.connection import SessionLocal, create_database
from app.database.models.benchmark_definition import BenchmarkDefinition


class BenchmarkDefinitionRepository:
    """Operator-managed, data-only benchmark definitions."""

    def __init__(self, session_factory=SessionLocal, initializer=create_database):
        self.sessions = session_factory
        self.initializer = initializer
        self._initialized = False

    def _ensure(self):
        if not self._initialized:
            self.initializer()
            self._initialized = True

    def upsert(self, category: str, definition: dict, created_by: str):
        self._ensure()
        with self.sessions() as db:
            row = db.get(BenchmarkDefinition, category)
            if row is None:
                row = BenchmarkDefinition(category=category, definition=definition, created_by=created_by)
                db.add(row)
            else:
                row.definition = definition
                row.created_by = created_by
            db.commit()
            return {"category": row.category, **row.definition, "created_by": row.created_by}

    def get(self, category: str) -> dict | None:
        self._ensure()
        with self.sessions() as db:
            row = db.get(BenchmarkDefinition, category)
            return {"category": row.category, **row.definition} if row else None

    def list_all(self) -> dict[str, dict]:
        self._ensure()
        with self.sessions() as db:
            return {row.category: row.definition for row in db.scalars(select(BenchmarkDefinition)).all()}


benchmark_definition_repository = BenchmarkDefinitionRepository()
