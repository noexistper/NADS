import math

from sqlalchemy.orm import Session

from app.database.models.execution_metering import ExecutionMetering


class UsageMeteringRepository:
    """Stores bounded, content-free provider execution accounting evidence."""

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def _token(value):
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

    def create(self, *, provider, model_id, operation, principal_id, project_id, success,
               usage, execution_time_ms, cost):
        amount = cost.get("amount") if isinstance(cost, dict) else None
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(amount):
            amount = None
        if amount is not None and amount < 0:
            amount = None
        basis = cost.get("basis") if isinstance(cost, dict) else None
        normalized_project_id = (
            project_id.strip() if isinstance(project_id, str) and 0 < len(project_id.strip()) <= 512 else None
        )
        row = ExecutionMetering(
            provider=str(provider)[:100], model_id=str(model_id)[:512], operation=str(operation)[:48],
            principal_id=principal_id, project_id=normalized_project_id, success=bool(success),
            prompt_tokens=self._token(getattr(usage, "prompt_tokens", None)),
            completion_tokens=self._token(getattr(usage, "completion_tokens", None)),
            total_tokens=self._token(getattr(usage, "total_tokens", None)),
            execution_time_ms=(execution_time_ms if isinstance(execution_time_ms, (int, float))
                               and not isinstance(execution_time_ms, bool)
                               and math.isfinite(execution_time_ms) and execution_time_ms >= 0 else None),
            cost_basis=str(basis)[:40] if isinstance(basis, str) else None,
            cost_amount_usd=float(amount) if amount is not None else None,
        )
        self.db.add(row)
        self.db.commit()
        return row.event_id
