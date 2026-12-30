from typing import Any

from sqlalchemy import desc, select

from app.database.connection import SessionLocal, create_database
from app.database.models.benchmark_run import BenchmarkRun
from app.security.api_key import get_current_principal_id


class BenchmarkRepository:
    """Persistent storage and comparison for completed benchmark runs."""

    def __init__(self):
        self._database_initialized = False

    def _ensure_database(self) -> None:
        if not self._database_initialized:
            create_database()
            self._database_initialized = True

    def create(self, run: dict[str, Any]) -> dict[str, Any]:
        self._ensure_database()
        record = BenchmarkRun(
            benchmark_id=run["benchmark_id"],
            provider=run["provider"],
            model_id=run["model_id"],
            owner_id=run.get("owner_id") or get_current_principal_id(),
            score_percent=run.get("score_percent"),
            total_tests=run["total_tests"],
            successful_tests=run["successful_tests"],
            failed_tests=run["failed_tests"],
            passed_tests=run["passed_tests"],
            scored_failed_tests=run["scored_failed_tests"],
            duration_ms=run["duration_ms"],
            scoring_method=run["scoring_method"],
            category_scores=run["category_scores"],
            results=run["results"],
            started_at=run["started_at"],
            completed_at=run["completed_at"],
        )

        with SessionLocal() as db:
            db.add(record)
            db.commit()
            db.refresh(record)
            return self._serialize(record)

    def get(self, benchmark_id: str) -> dict[str, Any] | None:
        self._ensure_database()
        with SessionLocal() as db:
            record = db.scalar(
                select(BenchmarkRun).where(
                    BenchmarkRun.benchmark_id == benchmark_id
                )
            )
            return self._serialize(record) if record else None

    def owner_id(self, benchmark_id: str) -> str | None:
        self._ensure_database()
        with SessionLocal() as db:
            record = db.scalar(select(BenchmarkRun).where(BenchmarkRun.benchmark_id == benchmark_id))
            return record.owner_id if record else None

    def list_all(
        self,
        limit: int = 50,
        provider: str | None = None,
        model_id: str | None = None,
        owner_id: str | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure_database()
        statement = select(BenchmarkRun)
        if provider:
            statement = statement.where(BenchmarkRun.provider == provider)
        if model_id:
            statement = statement.where(BenchmarkRun.model_id == model_id)
        if owner_id is not None:
            statement = statement.where(BenchmarkRun.owner_id == owner_id)
        statement = statement.order_by(
            desc(BenchmarkRun.completed_at)
        ).limit(limit)

        with SessionLocal() as db:
            return [
                self._serialize(record)
                for record in db.scalars(statement).all()
            ]

    def compare(
        self,
        model_ids: list[str],
        category: str | None = None,
        owner_id: str | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure_database()
        unique_model_ids = list(dict.fromkeys(model_ids))
        if not unique_model_ids:
            return []

        statement = select(BenchmarkRun).where(
            BenchmarkRun.model_id.in_(unique_model_ids)
        )
        if owner_id is not None:
            statement = statement.where(BenchmarkRun.owner_id == owner_id)
        with SessionLocal() as db:
            runs = [
                self._serialize(record)
                for record in db.scalars(statement).all()
            ]

        comparison = []

        for model_id in unique_model_ids:
            model_runs = [run for run in runs if run["model_id"] == model_id]
            score_runs = [
                run
                for run in model_runs
                if category is None or category in run["category_scores"]
            ]
            scores = [
                (
                    run["category_scores"].get(category)
                    if category is not None
                    else run["score_percent"]
                )
                for run in score_runs
                if (
                    run["category_scores"].get(category)
                    if category is not None
                    else run["score_percent"]
                ) is not None
            ]
            category_results = [
                result
                for run in score_runs
                for result in run["results"]
                if category is None or result.get("category") == category
            ]
            comparison.append({
                "model_id": model_id,
                "category": category,
                "benchmark_runs": len(score_runs),
                "average_score_percent": (
                    round(sum(scores) / len(scores), 2) if scores else None
                ),
                "best_score_percent": max(scores) if scores else None,
                "total_tests": (
                    len(category_results)
                    if category is not None
                    else sum(run["total_tests"] for run in score_runs)
                ),
                "passed_tests": (
                    sum(1 for result in category_results if result["passed"])
                    if category is not None
                    else sum(run["passed_tests"] for run in score_runs)
                ),
                "average_duration_ms": (
                    round(
                        sum(run["duration_ms"] for run in score_runs)
                        / len(score_runs),
                        2,
                    )
                    if score_runs else None
                ),
            })

        return comparison

    def execution_evidence(
        self,
        model_id: str,
        owner_id: str | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Return category-level evidence derived only from persisted benchmark runs."""
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000.")
        runs = self.list_all(limit=limit, model_id=model_id, owner_id=owner_id)
        grouped: dict[str, dict[str, Any]] = {}
        for run in runs:
            categories = run.get("category_scores") or {}
            for category, score in categories.items():
                entry = grouped.setdefault(category, {
                    "scores": [], "durations": [], "benchmark_runs": 0,
                    "total_tests": 0, "passed_tests": 0,
                })
                entry["benchmark_runs"] += 1
                if isinstance(score, (int, float)) and not isinstance(score, bool):
                    entry["scores"].append(float(score))
                matching = [item for item in run.get("results", [])
                            if item.get("category") == category]
                entry["total_tests"] += len(matching)
                entry["passed_tests"] += sum(1 for item in matching if item.get("passed") is True)
                for item in matching:
                    duration = item.get("execution_time_ms")
                    if isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration >= 0:
                        entry["durations"].append(float(duration))
        return [{
            "category": category,
            "benchmark_runs": entry["benchmark_runs"],
            "average_score_percent": round(sum(entry["scores"]) / len(entry["scores"]), 2)
            if entry["scores"] else None,
            "total_tests": entry["total_tests"],
            "passed_tests": entry["passed_tests"],
            "average_duration_ms": round(sum(entry["durations"]) / len(entry["durations"]), 2)
            if entry["durations"] else None,
        } for category, entry in sorted(grouped.items()) if entry["total_tests"] > 0]

    def trend(
        self,
        model_id: str,
        category: str,
        limit: int = 20,
        owner_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise ValueError("Trend limit must be between 1 and 100.")
        recent_runs = self.list_all(limit=500, model_id=model_id, owner_id=owner_id)
        matching_runs = []
        for run in reversed(recent_runs):
            category_scores = run.get("category_scores") or {}
            if category not in category_scores:
                continue
            category_results = [
                result
                for result in run.get("results", [])
                if result.get("category") == category
            ]
            matching_runs.append({
                "benchmark_id": run["benchmark_id"],
                "provider": run["provider"],
                "model_id": run["model_id"],
                "category": category,
                "score_percent": category_scores[category],
                "total_tests": len(category_results),
                "passed_tests": sum(
                    1 for result in category_results if result.get("passed")
                ),
                "completed_at": run["completed_at"],
            })
        return matching_runs[-limit:]

    @staticmethod
    def _serialize(record: BenchmarkRun) -> dict[str, Any]:
        results = record.results or []
        token_rows = [
            result for result in results
            if result.get("prompt_tokens") is not None or result.get("completion_tokens") is not None
        ]
        cost_rows = [
            result["metadata"]["cost"] for result in results
            if isinstance(result.get("metadata"), dict)
            and isinstance(result["metadata"].get("cost"), dict)
        ]
        known_costs = [
            row for row in cost_rows
            if row.get("currency") == "USD" and row.get("basis") != "unknown" and isinstance(row.get("amount"), (int, float)) and not isinstance(row.get("amount"), bool)
        ]
        cost_bases = sorted({str(row.get("basis", "unknown")) for row in cost_rows})
        return {
            "benchmark_id": record.benchmark_id,
            "provider": record.provider,
            "model_id": record.model_id,
            "score_percent": record.score_percent,
            "total_tests": record.total_tests,
            "successful_tests": record.successful_tests,
            "failed_tests": record.failed_tests,
            "passed_tests": record.passed_tests,
            "scored_failed_tests": record.scored_failed_tests,
            "duration_ms": record.duration_ms,
            "scoring_method": record.scoring_method,
            "category_scores": record.category_scores,
            "results": results,
            "token_usage": {
                "input_tokens": sum(result.get("prompt_tokens") or 0 for result in token_rows) if token_rows else None,
                "output_tokens": sum(result.get("completion_tokens") or 0 for result in token_rows) if token_rows else None,
                "reported_for_tests": len(token_rows),
                "total_tests": len(results),
            },
            "cost_accounting": {
                "currency": "USD",
                "amount": round(sum(float(row["amount"]) for row in known_costs), 12) if known_costs else None,
                "basis": "mixed" if len(cost_bases) > 1 else cost_bases[0] if cost_bases else "unknown",
                "bases_observed": cost_bases,
                "reported_for_tests": len(cost_rows),
                "known_amount_tests": len(known_costs),
                "total_tests": len(results),
            },
            "started_at": record.started_at,
            "completed_at": record.completed_at,
        }


benchmark_repository = BenchmarkRepository()
