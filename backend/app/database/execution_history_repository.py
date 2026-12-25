
from typing import Any, Callable, List

from sqlalchemy import case, desc, func
from sqlalchemy.orm import Session

from app.database.connection import SessionLocal, create_database
from app.database.models.execution_history import ExecutionHistory
from app.database.models.execution_metering import ExecutionMetering


class ExecutionHistoryRepository:
    """
    Database operations and performance analytics
    for AI execution history.
    """

    def __init__(self, db: Session):
        self.db = db

    def create(
        self,
        provider: str,
        model_id: str,
        success: bool,
        prompt: str,
        response: str | None = None,
        error: str | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        total_tokens: int | None = None,
        execution_time_ms: float | None = None,
        finish_reason: str | None = None,
        execution_metadata: dict | None = None,
        principal_id: str | None = None,
    ) -> ExecutionHistory:

        execution = ExecutionHistory(
            provider=provider,
            model_id=model_id,
            principal_id=principal_id,
            success=success,
            prompt=prompt,
            response=response,
            error=error,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            execution_time_ms=execution_time_ms,
            finish_reason=finish_reason,
            execution_metadata=execution_metadata,
        )

        self.db.add(execution)
        self.db.commit()
        self.db.refresh(execution)

        return execution

    def get_by_id(
        self,
        execution_id: int,
        principal_id: str | None = None,
    ) -> ExecutionHistory | None:

        query = self.db.query(ExecutionHistory).filter(ExecutionHistory.id == execution_id)
        if principal_id is not None:
            query = query.filter(ExecutionHistory.principal_id == principal_id)
        return query.first()

    def list(
        self,
        limit: int = 50,
        offset: int = 0,
        provider: str | None = None,
        model_id: str | None = None,
        success: bool | None = None,
        principal_id: str | None = None,
    ) -> list[ExecutionHistory]:

        query = self.db.query(ExecutionHistory)
        if principal_id is not None:
            query = query.filter(ExecutionHistory.principal_id == principal_id)

        if provider is not None:
            query = query.filter(
                ExecutionHistory.provider == provider
            )

        if model_id is not None:
            query = query.filter(
                ExecutionHistory.model_id == model_id
            )

        if success is not None:
            query = query.filter(
                ExecutionHistory.success == success
            )

        return (
            query
            .order_by(desc(ExecutionHistory.created_at))
            .offset(offset)
            .limit(limit)
            .all()
        )

    def count(
        self,
        provider: str | None = None,
        model_id: str | None = None,
        success: bool | None = None,
        principal_id: str | None = None,
    ) -> int:

        query = self.db.query(func.count(ExecutionHistory.id))
        if principal_id is not None:
            query = query.filter(ExecutionHistory.principal_id == principal_id)

        if provider is not None:
            query = query.filter(
                ExecutionHistory.provider == provider
            )

        if model_id is not None:
            query = query.filter(
                ExecutionHistory.model_id == model_id
            )

        if success is not None:
            query = query.filter(
                ExecutionHistory.success == success
            )

        return query.scalar() or 0

    def get_statistics(self, principal_id: str | None = None) -> dict:

        total = self.count(principal_id=principal_id)
        successful = self.count(success=True, principal_id=principal_id)
        failed = self.count(success=False, principal_id=principal_id)

        average_query = self.db.query(func.avg(ExecutionHistory.execution_time_ms))
        token_query = self.db.query(func.sum(ExecutionHistory.total_tokens))
        if principal_id is not None:
            average_query = average_query.filter(ExecutionHistory.principal_id == principal_id)
            token_query = token_query.filter(ExecutionHistory.principal_id == principal_id)
        average_time = average_query.filter(
            ExecutionHistory.execution_time_ms.isnot(None)
        ).scalar()

        total_tokens = token_query.filter(
            ExecutionHistory.total_tokens.isnot(None)
        ).scalar()

        return {
            "total_executions": total,
            "successful_executions": successful,
            "failed_executions": failed,
            "success_rate": (
                round((successful / total) * 100, 2)
                if total else 0
            ),
            "average_execution_time_ms": (
                round(average_time, 2)
                if average_time is not None else None
            ),
            "total_tokens": total_tokens or 0,
        }

    def get_cost_summary(
        self, limit: int = 10_000, provider: str | None = None, model_id: str | None = None,
        principal_id: str | None = None,
    ) -> dict[str, Any]:
        query = self.db.query(ExecutionHistory)
        if principal_id is not None:
            query = query.filter(ExecutionHistory.principal_id == principal_id)
        if provider is not None:
            query = query.filter(ExecutionHistory.provider == provider)
        if model_id is not None:
            query = query.filter(ExecutionHistory.model_id == model_id)
        metering_query = self.db.query(ExecutionMetering)
        if principal_id is not None:
            metering_query = metering_query.filter(ExecutionMetering.principal_id == principal_id)
        if provider is not None:
            metering_query = metering_query.filter(ExecutionMetering.provider == provider)
        if model_id is not None:
            metering_query = metering_query.filter(ExecutionMetering.model_id == model_id)
        total_records = query.count() + metering_query.count()
        events = [
            (row.created_at, "history", row)
            for row in query.order_by(desc(ExecutionHistory.created_at)).limit(limit).all()
        ] + [
            (row.created_at, "metering", row)
            for row in metering_query.order_by(desc(ExecutionMetering.created_at)).limit(limit).all()
        ]
        events.sort(key=lambda item: item[0].isoformat(), reverse=True)
        events = events[:limit]
        totals = {"provider_reported": 0.0, "pricing_estimate": 0.0, "known_local_api_fee": 0.0}
        counts = {"provider_reported": 0, "pricing_estimate": 0, "known_local_api_fee": 0, "unknown": 0}
        token_usage = {
            "input_tokens": 0, "output_tokens": 0, "total_tokens": 0,
            "recorded_executions": 0, "unknown_executions": 0,
            "input_token_records": 0, "output_token_records": 0, "total_token_records": 0,
            "input_token_unknown": 0, "output_token_unknown": 0, "total_token_unknown": 0,
        }
        for _, event_type, record in events:
            if event_type == "history":
                metadata = record.execution_metadata or {}
                authorization = metadata.get("authorization") or {}
                if record.prompt.startswith("[authorization denied]") and authorization.get("approved") is False:
                    continue
                usage_values = (record.prompt_tokens, record.completion_tokens, record.total_tokens)
                cost = metadata.get("cost") or {}
                basis = cost.get("basis", "unknown")
                amount = cost.get("amount")
            else:
                usage_values = (record.prompt_tokens, record.completion_tokens, record.total_tokens)
                basis = record.cost_basis or "unknown"
                amount = record.cost_amount_usd
            usage_keys = ("input_tokens", "output_tokens", "total_tokens")
            record_keys = ("input_token_records", "output_token_records", "total_token_records")
            unknown_keys = ("input_token_unknown", "output_token_unknown", "total_token_unknown")
            if any(isinstance(value, int) and not isinstance(value, bool) and value >= 0 for value in usage_values):
                token_usage["recorded_executions"] += 1
                for key, record_key, unknown_key, value in zip(usage_keys, record_keys, unknown_keys, usage_values):
                    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                        token_usage[key] += value
                        token_usage[record_key] += 1
                    else:
                        token_usage[unknown_key] += 1
            else:
                token_usage["unknown_executions"] += 1
                for unknown_key in unknown_keys:
                    token_usage[unknown_key] += 1
            if basis in totals and isinstance(amount, (int, float)) and not isinstance(amount, bool):
                totals[basis] += float(amount)
                counts[basis] += 1
            else:
                counts["unknown"] += 1
        return {
            "currency": "USD",
            "recorded_rows": len(events),
            "total_matching_rows": total_records,
            "truncated": total_records > len(events),
            "limit": limit,
            "totals": totals,
            "counts": counts,
            "token_usage": token_usage,
            "note": "Totals combine only recorded evidence; provider-reported and rate-based estimated amounts remain separate.",
        }

    def get_model_performance(
        self,
        provider: str | None = None,
        principal_id: str | None = None,
    ) -> List[dict]:
        """
        Calculate measured performance for each provider/model pair.
        """

        query = self.db.query(
            ExecutionHistory.provider,
            ExecutionHistory.model_id,
            func.count(ExecutionHistory.id).label("total_executions"),
            func.sum(
                case(
                    (ExecutionHistory.success.is_(True), 1),
                    else_=0,
                )
            ).label("successful_executions"),
            func.sum(
                case(
                    (ExecutionHistory.success.is_(False), 1),
                    else_=0,
                )
            ).label("failed_executions"),
            func.avg(
                ExecutionHistory.execution_time_ms
            ).label("average_execution_time_ms"),
            func.min(
                ExecutionHistory.execution_time_ms
            ).label("fastest_execution_ms"),
            func.max(
                ExecutionHistory.execution_time_ms
            ).label("slowest_execution_ms"),
            func.avg(
                ExecutionHistory.total_tokens
            ).label("average_tokens"),
            func.sum(
                ExecutionHistory.total_tokens
            ).label("total_tokens"),
        )

        if principal_id is not None:
            query = query.filter(ExecutionHistory.principal_id == principal_id)
        if provider is not None:
            query = query.filter(
                ExecutionHistory.provider == provider
            )

        rows = (
            query
            .group_by(
                ExecutionHistory.provider,
                ExecutionHistory.model_id,
            )
            .order_by(
                func.avg(ExecutionHistory.execution_time_ms).asc()
            )
            .all()
        )

        results = []

        for row in rows:
            total = row.total_executions or 0
            successful = row.successful_executions or 0
            failed = row.failed_executions or 0

            results.append({
                "provider": row.provider,
                "model_id": row.model_id,
                "total_executions": total,
                "successful_executions": successful,
                "failed_executions": failed,
                "success_rate": (
                    round((successful / total) * 100, 2)
                    if total else 0
                ),
                "average_execution_time_ms": (
                    round(row.average_execution_time_ms, 2)
                    if row.average_execution_time_ms is not None
                    else None
                ),
                "fastest_execution_ms": (
                    round(row.fastest_execution_ms, 2)
                    if row.fastest_execution_ms is not None
                    else None
                ),
                "slowest_execution_ms": (
                    round(row.slowest_execution_ms, 2)
                    if row.slowest_execution_ms is not None
                    else None
                ),
                "average_tokens": (
                    round(row.average_tokens, 2)
                    if row.average_tokens is not None
                    else None
                ),
                "total_tokens": row.total_tokens or 0,
                "performance_confidence": (
                    "limited" if total < 5 else
                    "moderate" if total < 20 else
                    "strong"
                ),
            })

        return results

    def compare_models(
        self,
        model_ids: List[str],
        principal_id: str | None = None,
    ) -> List[dict]:
        """
        Compare selected models using recorded execution data.
        """

        results = []

        for model_id in model_ids:
            query = self.db.query(
                ExecutionHistory.provider,
                ExecutionHistory.model_id,
                func.count(ExecutionHistory.id).label("total_executions"),
                func.sum(
                    case(
                        (ExecutionHistory.success.is_(True), 1),
                        else_=0,
                    )
                ).label("successful_executions"),
                func.avg(
                    ExecutionHistory.execution_time_ms
                ).label("average_execution_time_ms"),
                func.avg(
                    ExecutionHistory.total_tokens
                ).label("average_tokens"),
            ).filter(
                ExecutionHistory.model_id == model_id
            )

            if principal_id is not None:
                query = query.filter(ExecutionHistory.principal_id == principal_id)
            query = query.group_by(
                ExecutionHistory.provider,
                ExecutionHistory.model_id,
            )
            rows = query.all()

            for row in rows:
                total = row.total_executions or 0
                successful = row.successful_executions or 0

                results.append({
                    "provider": row.provider,
                    "model_id": row.model_id,
                    "total_executions": total,
                    "successful_executions": successful,
                    "success_rate": (
                        round((successful / total) * 100, 2)
                        if total else 0
                    ),
                    "average_execution_time_ms": (
                        round(row.average_execution_time_ms, 2)
                        if row.average_execution_time_ms is not None
                        else None
                    ),
                    "average_tokens": (
                        round(row.average_tokens, 2)
                        if row.average_tokens is not None
                        else None
                    ),
                    "performance_confidence": (
                        "limited" if total < 5 else
                        "moderate" if total < 20 else
                        "strong"
                    ),
                })

        return results


class ExecutionHistoryEvidenceReader:
    """Read a bounded set of recent executions for internal model selection."""

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
        initializer: Callable[[], None] = create_database,
    ):
        self._session_factory = session_factory
        self._initializer = initializer
        self._database_initialized = False

    def _ensure_database(self) -> None:
        if not self._database_initialized:
            self._initializer()
            self._database_initialized = True

    def recent_for_models(
        self,
        model_ids: list[str],
        per_model_limit: int = 100,
    ) -> list[dict[str, Any]]:
        if not 1 <= per_model_limit <= 100:
            raise ValueError("per_model_limit must be between 1 and 100.")
        unique_model_ids = list(dict.fromkeys(model_ids))
        if not unique_model_ids:
            return []

        self._ensure_database()
        from app.security.api_key import get_current_principal_id
        owner = get_current_principal_id()
        records: list[dict[str, Any]] = []
        with self._session_factory() as db:
            for model_id in unique_model_ids:
                provider, separator, short_id = model_id.partition(":")
                matching = ExecutionHistory.model_id == model_id
                if separator and short_id:
                    matching = (
                        (ExecutionHistory.provider == provider)
                        & ExecutionHistory.model_id.in_([model_id, short_id])
                    )
                rows = (
                    db.query(
                        ExecutionHistory.model_id,
                        ExecutionHistory.prompt,
                        ExecutionHistory.success,
                        ExecutionHistory.execution_time_ms,
                    )
                    .filter(matching)
                    .filter(ExecutionHistory.principal_id == owner if owner else True)
                    .order_by(desc(ExecutionHistory.created_at), desc(ExecutionHistory.id))
                    .limit(per_model_limit)
                    .all()
                )
                records.extend({
                    "model_id": model_id,
                    "prompt": row.prompt,
                    "success": row.success,
                    "execution_time_ms": row.execution_time_ms,
                } for row in rows)
        return records


execution_history_evidence_reader = ExecutionHistoryEvidenceReader()
