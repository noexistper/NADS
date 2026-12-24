
from datetime import datetime, timezone
import math
import hashlib
import json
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
        task_loader: Any = None,
    ):
        self.provider_manager = provider_manager
        self.scorer = scorer or BenchmarkScorer()
        self.task_loader = task_loader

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
        media_dispatch=None,
    ) -> dict[str, Any]:

        tasks = dict(BENCHMARK_TASKS)
        if self.task_loader is not None:
            tasks.update(self.task_loader())
        selected_categories = list(dict.fromkeys(
            categories if categories is not None
            else (key for key, task in tasks.items() if not task.get("operation"))
        ))

        if not selected_categories:
            raise ValueError("At least one benchmark category is required.")

        unknown_categories = [
            category
            for category in selected_categories
            if category not in tasks
        ]

        if unknown_categories:
            raise ValueError(
                f"Unknown benchmark categories: {unknown_categories}"
            )

        if len(selected_categories) > 20 or sum(len(tasks[k]["prompts"]) for k in selected_categories) > 100:
            raise ValueError("Select up to 20 categories and 100 total cases per run.")
        for key in selected_categories:
            if tasks[key].get("operation") and media_dispatch is None:
                raise ValueError("Media benchmarks require an explicit workspace and sharing approval.")
        benchmark_id = f"bench_{uuid4().hex}"

        started_at = datetime.now(timezone.utc)
        results = []

        for category in selected_categories:
            task = tasks[category]

            for test in task["prompts"]:
                test_result = {
                    "test_id": test["id"],
                    "category": category,
                    "test_name": task["name"],
                    "capability": task.get("capability"),
                    "operation": task.get("operation", "generation"),
                    "definition_sha256": hashlib.sha256(json.dumps(
                        task, sort_keys=True, separators=(",", ":"), allow_nan=False,
                    ).encode()).hexdigest(),
                    "evaluation_method": test["evaluation_method"],
                    "weight": test["weight"],
                    "success": False,
                    "response": None,
                    "execution_time_ms": None,
                    "prompt_tokens": None,
                    "completion_tokens": None,
                    "metadata": {},
                    "score": 0.0,
                    "passed": False,
                    "evaluation": None,
                    "error": None,
                }

                try:
                    if task.get("operation"):
                        execution = await media_dispatch(test)
                        test_result["metadata"]["measurement"] = execution["measurement"]
                    else:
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
                    metadata = self._get_value(execution, "metadata", {})
                    if isinstance(metadata, dict) and isinstance(metadata.get("cost"), dict):
                        cost = metadata["cost"]
                        if cost.get("basis") in {"provider_reported", "pricing_estimate", "known_local_api_fee", "unknown"}:
                            amount = cost.get("amount")
                            if amount is None or (
                                isinstance(amount, (int, float)) and not isinstance(amount, bool)
                                and math.isfinite(float(amount)) and amount >= 0
                            ):
                                test_result["metadata"]["cost"] = {
                                    "currency": str(cost.get("currency", "USD"))[:12],
                                    "amount": amount,
                                    "basis": cost["basis"],
                                    "source": str(cost.get("source", "unknown"))[:120],
                                }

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
                            execution=execution,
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
                    if task.get("operation"):
                        # The owner can inspect the result via the scoped artifact endpoint.
                        test_result["response"] = None

                except PermissionError:
                    raise
                except Exception:
                    test_result.update(success=False, response=None, error="Benchmark execution failed.")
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

        token_rows = [
            result for result in results
            if result["prompt_tokens"] is not None or result["completion_tokens"] is not None
        ]
        cost_rows = [result["metadata"]["cost"] for result in results if "cost" in result["metadata"]]
        known_costs = [
            row for row in cost_rows
            if row.get("currency") == "USD" and row.get("basis") != "unknown" and isinstance(row.get("amount"), (int, float)) and not isinstance(row.get("amount"), bool)
        ]
        cost_bases = sorted({row["basis"] for row in cost_rows})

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
            "token_usage": {
                "input_tokens": sum(result["prompt_tokens"] or 0 for result in token_rows) if token_rows else None,
                "output_tokens": sum(result["completion_tokens"] or 0 for result in token_rows) if token_rows else None,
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
            "duration_ms": (completed_at - started_at).total_seconds() * 1000,
            "scoring_method": "deterministic_reference_v1",
            "results": results,
        }
