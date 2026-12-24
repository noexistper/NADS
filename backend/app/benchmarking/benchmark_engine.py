
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

from app.benchmarking.benchmark_tasks import BENCHMARK_TASKS
from app.benchmarking.benchmark_scorer import BenchmarkScorer

class BenchmarkEngine:
    """
    Executes controlled benchmark tasks against AI models.

    Generation, deterministic scoring, and aggregate metrics are run as one
    repeatable operation. Benchmark inference does not duplicate execution
    history records.
    """

    def __init__(
        self,
        provider_manager: Any,
        scorer: BenchmarkScorer | None = None,
    ):
        self.provider_manager = provider_manager
        self.scorer = scorer or BenchmarkScorer()

    @staticmethod
    def _get_value(
        result: Any,
        key: str,
        default: Any = None,
    ) -> Any:
        if isinstance(result, dict):
            return result.get(key, default)

        return getattr(result, key, default)

    async def run_benchmark(
        self,
        provider: str,
        model_id: str,
        categories: Optional[list[str]] = None,
        paid_execution_authorized: bool = False,
        budget_scope_id: str | None = None,
    ) -> dict[str, Any]:

        selected_categories = list(dict.fromkeys(
            categories if categories is not None
            else BENCHMARK_TASKS.keys()
        ))

        if not selected_categories:
            raise ValueError("At least one benchmark category is required.")

        unknown_categories = [
            category
            for category in selected_categories
            if category not in BENCHMARK_TASKS
        ]

        if unknown_categories:
            raise ValueError(
                f"Unknown benchmark categories: {unknown_categories}"
            )

        benchmark_id = f"bench_{uuid4().hex}"

        started_at = datetime.now(timezone.utc)
        results = []

        for category in selected_categories:
            task = BENCHMARK_TASKS[category]

            for test in task["prompts"]:
                test_result = {
                    "test_id": test["id"],
                    "category": category,
                    "test_name": task["name"],
                    "evaluation_method": test["evaluation_method"],
                    "weight": test["weight"],
                    "success": False,
                    "response": None,
                    "execution_time_ms": None,
                    "prompt_tokens": None,
                    "completion_tokens": None,
                    "score": 0.0,
                    "passed": False,
                    "evaluation": None,
                    "error": None,
                }

                try:
                    execution = await self.provider_manager.generate(
                        provider,
                        model_id,
                        test["prompt"],
                        record_history=False,
                        **({"budget_scope_id": budget_scope_id} if budget_scope_id else {}),
                        **({"paid_execution_authorized": True} if paid_execution_authorized else {}),
                    )

                    test_result["success"] = bool(
                        self._get_value(execution, "success", False)
                    )

                    test_result["response"] = self._get_value(
                        execution,
                        "response",
                    )

                    test_result["execution_time_ms"] = (
                        self._get_value(
                            execution,
                            "execution_time_ms",
                        )
                    )

                    test_result["error"] = self._get_value(
                        execution,
                        "error",
                    )

                    usage = self._get_value(execution, "usage", {})
                    test_result["prompt_tokens"] = self._get_value(
                        usage,
                        "prompt_tokens",
                    )
                    test_result["completion_tokens"] = self._get_value(
                        usage,
                        "completion_tokens",
                    )

                    if test_result["success"]:
                        evaluation = self.scorer.score(
                            test,
                            test_result["response"],
                        )
                    else:
                        evaluation = {
                            "score": 0.0,
                            "passed": False,
                            "details": {
                                "reason": test_result["error"]
                                or "inference_failed",
                            },
                        }

                    test_result["score"] = evaluation["score"]
                    test_result["passed"] = evaluation["passed"]
                    test_result["evaluation"] = evaluation["details"]

                except Exception as exc:
                    test_result["error"] = str(exc)
                    test_result["evaluation"] = {
                        "reason": "benchmark_execution_error",
                    }

                results.append(test_result)

        completed_at = datetime.now(timezone.utc)

        successful_tests = sum(
            1 for result in results if result["success"]
        )
        passed_tests = sum(1 for result in results if result["passed"])

        total_weight = sum(result["weight"] for result in results)
        score_percent = (
            round(
                sum(result["score"] * result["weight"] for result in results)
                / total_weight
                * 100,
                2,
            )
            if total_weight else None
        )

        category_scores = {}
        for category in selected_categories:
            category_results = [
                result for result in results
                if result["category"] == category
            ]
            category_weight = sum(
                result["weight"] for result in category_results
            )
            category_scores[category] = round(
                sum(
                    result["score"] * result["weight"]
                    for result in category_results
                )
                / category_weight
                * 100,
                2,
            ) if category_weight else None

        return {
            "benchmark_id": benchmark_id,
            "provider": provider,
            "model_id": model_id,
            "started_at": started_at.isoformat(),
            "completed_at": completed_at.isoformat(),
            "total_tests": len(results),
            "successful_tests": successful_tests,
            "failed_tests": len(results) - successful_tests,
            "passed_tests": passed_tests,
            "scored_failed_tests": len(results) - passed_tests,
            "score_percent": score_percent,
            "category_scores": category_scores,
            "duration_ms": (completed_at - started_at).total_seconds() * 1000,
            "scoring_method": "deterministic_reference_v1",
            "results": results,
        }
