import logging
import math
from typing import Any, Callable

from app.intelligence.model_allocator import model_allocator
from app.intelligence.task_analyzer import task_analyzer
from app.database.benchmark_repository import benchmark_repository
from app.database.execution_history_repository import (
    execution_history_evidence_reader,
)
from app.providers import provider_manager


UNSUPPORTED_MODALITY_CATEGORIES = {
    "image_analysis",
    "text_extraction",
    "audio_analysis",
    "image_generation",
    "video_generation",
    "embeddings",
}

AGENT_ROLES = (
    "independent analyst",
    "critical reviewer",
    "implementation planner",
    "risk reviewer",
)
logger = logging.getLogger(__name__)


class AgentSelector:
    """Choose distinct runnable models using confirmed task capabilities."""

    def __init__(
        self,
        allocator: Any,
        analyzer: Any,
        providers: Any,
        benchmarks: Any,
        execution_history: Any = None,
        availability: Callable[[str], bool | None] | None = None,
    ):
        self.allocator = allocator
        self.analyzer = analyzer
        self.providers = providers
        self.benchmarks = benchmarks
        self.execution_history = execution_history
        self.availability = availability

    def select(
        self,
        task: str,
        count: int = 2,
        provider_type: str | None = None,
        min_context_length: int | None = None,
        roles: list[str] | None = None,
        required_capabilities: list[str] | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        selected_roles = roles if roles is not None else list(AGENT_ROLES[:count])
        if not 2 <= count <= len(AGENT_ROLES) or len(selected_roles) != count:
            raise ValueError("Automatic agent count must be between 2 and 4.")
        if any(not role.strip() or len(role) > 100 for role in selected_roles):
            raise ValueError("Agent roles must contain 1 to 100 characters.")
        if len({role.casefold() for role in selected_roles}) != len(selected_roles):
            raise ValueError("Agent roles must be unique.")

        analysis = self.analyzer.analyze(task)
        unsupported = sorted(
            UNSUPPORTED_MODALITY_CATEGORIES.intersection(
                analysis["task_categories"]
            )
        )
        if unsupported:
            return {
                "status": "unsupported_task",
                "task_analysis": analysis,
                "unsupported_categories": unsupported,
                "agents": [],
            }

        all_required = list(analysis["required_capabilities"])
        for capability in required_capabilities or []:
            normalized = capability.strip().lower()
            if not normalized or len(normalized) > 80:
                raise ValueError("Capability names must contain 1 to 80 characters.")
            if normalized not in all_required:
                all_required.append(normalized)

        allocation = self.allocator.allocate(
            required_capabilities=all_required,
            provider_type=provider_type,
            min_context_length=min_context_length,
            include_candidates=True,
            project_id=project_id,
        )
        candidates = allocation.get("candidates", [])
        rejected_models = list(allocation.get("rejected_models", []))
        runnable_candidates = []
        availability_by_provider: dict[str, bool | None] = {}
        for candidate in candidates:
            provider = candidate["provider"]
            if self.providers.get_provider(provider) is None:
                rejected_models.append({
                    "model_id": candidate["model_id"],
                    "reason": "Provider is not registered for execution.",
                })
                continue
            if self.availability is not None and provider not in availability_by_provider:
                availability_by_provider[provider] = self.availability(provider)
            if availability_by_provider.get(provider) is False:
                rejected_models.append({
                    "model_id": candidate["model_id"],
                    "reason": "A recent health check found the provider unavailable.",
                })
                continue
            runnable_candidates.append(candidate)

        benchmark_categories = self._evidence_categories(analysis)
        categories_to_compare = benchmark_categories or [None]

        benchmark_results = []
        if runnable_candidates:
            try:
                candidate_ids = [
                    candidate["model_id"] for candidate in runnable_candidates
                ]
                from app.security.api_key import get_current_principal_id
                owner = get_current_principal_id()
                for category in categories_to_compare:
                    benchmark_results.extend(
                        self.benchmarks.compare(
                            candidate_ids,
                            category=category, **({"owner_id": owner} if owner else {}),
                        )
                    )
            except Exception as error:
                benchmark_results = []
                logger.warning(
                    "Benchmark evidence unavailable during agent selection: %s",
                    error,
                )

        benchmark_values: dict[str, dict[str, Any]] = {}
        for result in benchmark_results:
            score = result.get("average_score_percent")
            run_count = result.get("benchmark_runs", 0)
            if score is None or not run_count:
                continue
            entry = benchmark_values.setdefault(
                result["model_id"],
                {"weighted_score": 0.0, "benchmark_runs": 0},
            )
            entry["weighted_score"] += score * run_count
            entry["benchmark_runs"] += run_count

        benchmark_by_model = {
            model_id: {
                "benchmark_runs": evidence["benchmark_runs"],
                "average_score_percent": round(
                    evidence["weighted_score"] / evidence["benchmark_runs"],
                    2,
                ),
                "categories": benchmark_categories,
            }
            for model_id, evidence in benchmark_values.items()
        }

        history_rows: dict[str, list[dict[str, Any]]] = {}
        if self.execution_history is not None and benchmark_categories:
            try:
                candidate_ids = [
                    candidate["model_id"] for candidate in runnable_candidates
                ]
                recent_records = self.execution_history.recent_for_models(
                    candidate_ids
                )
                for record in recent_records:
                    prompt = record.get("prompt")
                    if not isinstance(prompt, str) or not prompt:
                        continue
                    historical_analysis = self.analyzer.analyze(prompt[:20_000])
                    historical_categories = set(
                        self._evidence_categories(historical_analysis)
                    )
                    if not historical_categories.intersection(benchmark_categories):
                        continue
                    history_rows.setdefault(record["model_id"], []).append(record)
            except Exception as error:
                logger.warning(
                    "Execution history unavailable during agent selection: %s",
                    error,
                )
                history_rows = {}

        history_by_model = {}
        for candidate in runnable_candidates:
            model_id = candidate["model_id"]
            records = history_rows.get(model_id, [])
            successful_records = [record for record in records if record["success"]]
            execution_times = [
                record["execution_time_ms"]
                for record in successful_records
                if isinstance(record.get("execution_time_ms"), (int, float))
                and math.isfinite(record["execution_time_ms"])
                and record["execution_time_ms"] >= 0
            ]
            successful_count = len(successful_records)
            record_count = len(records)
            history_by_model[model_id] = {
                "matched_executions": record_count,
                "successful_executions": successful_count,
                "success_rate_percent": (
                    round(successful_count / record_count * 100, 2)
                    if record_count else None
                ),
                "selection_score_percent": (
                    round((successful_count + 2) / (record_count + 4) * 100, 2)
                    if record_count >= 3 else None
                ),
                "average_execution_time_ms": (
                    round(sum(execution_times) / len(execution_times), 2)
                    if execution_times else None
                ),
                "categories": benchmark_categories,
            }

        def rank(candidate: dict) -> tuple:
            model_id = candidate["model_id"]
            benchmark = benchmark_by_model.get(model_id, {}).get("average_score_percent")
            history = history_by_model[model_id]
            success = history["selection_score_percent"]
            latency = history["average_execution_time_ms"]
            price = self._combined_price(candidate)
            return (
                benchmark is not None,
                benchmark or 0,
                success if success is not None else 50,
                availability_by_provider.get(candidate["provider"]) is True,
                candidate["evaluation"]["scores"]["confirmed_capabilities"],
                -price if price is not None else -math.inf,
                -latency if latency is not None else -math.inf,
                candidate["context_length"] or 0,
            )

        runnable_candidates.sort(key=rank, reverse=True)

        selected_agents = []
        for role, selected_model in zip(selected_roles, runnable_candidates):
            benchmark_evidence = benchmark_by_model.get(
                selected_model["model_id"],
                {
                    "benchmark_runs": 0,
                    "average_score_percent": None,
                    "categories": benchmark_categories,
                },
            )
            history_evidence = history_by_model.get(
                selected_model["model_id"],
                {
                    "matched_executions": 0,
                    "successful_executions": 0,
                    "success_rate_percent": None,
                    "selection_score_percent": None,
                    "average_execution_time_ms": None,
                    "categories": benchmark_categories,
                },
            )
            selected_agents.append({
                "role": role,
                "provider": selected_model["provider"],
                "model": selected_model["model_id"],
                "selection_method": "capability_and_benchmark_ranking",
                "allocation_evidence": {
                    "provider_type": selected_model["provider_type"],
                    "context_length": selected_model["context_length"],
                    "evaluation": selected_model["evaluation"],
                    "reasons": selected_model["reasons"],
                    "benchmark": benchmark_evidence,
                    "execution_history": history_evidence,
                    "recent_provider_available": availability_by_provider.get(
                        selected_model["provider"]
                    ),
                    "combined_price_per_million": self._combined_price(selected_model),
                },
            })

        if len(selected_agents) != count:
            return {
                "status": "insufficient_models",
                "task_analysis": analysis,
                "required_count": count,
                "selected_count": len(selected_agents),
                "agents": selected_agents,
                "rejected_models": rejected_models,
            }

        return {
            "status": "selected",
            "task_analysis": analysis,
            "agents": selected_agents,
            "rejected_models": rejected_models,
        }

    @staticmethod
    def _combined_price(candidate: dict) -> float | None:
        rates = candidate["evaluation"].get("cost_assessment", {})
        input_cost = rates.get("input_cost")
        output_cost = rates.get("output_cost")
        if all(
            isinstance(rate, (int, float)) and math.isfinite(rate) and rate >= 0
            for rate in (input_cost, output_cost)
        ):
            combined = input_cost + output_cost
            return combined if math.isfinite(combined) else None
        return None

    @staticmethod
    def _evidence_categories(analysis: dict[str, Any]) -> list[str]:
        categories = []
        if "reasoning" in analysis["task_categories"]:
            categories.append("reasoning")
        if "coding" in analysis["task_categories"]:
            categories.append("coding")
        if "summary" in analysis["expected_outputs"]:
            categories.append("summarisation")
        return categories


agent_selector = AgentSelector(
    allocator=model_allocator,
    analyzer=task_analyzer,
    providers=provider_manager,
    benchmarks=benchmark_repository,
    execution_history=execution_history_evidence_reader,
    availability=provider_manager.recent_availability,
)
