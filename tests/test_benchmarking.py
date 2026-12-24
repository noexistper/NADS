import asyncio

from app.benchmarking.benchmark_engine import BenchmarkEngine
from app.benchmarking.benchmark_scorer import BenchmarkScorer
from app.benchmarking.benchmark_tasks import BENCHMARK_TASKS


def test_exact_numeric_benchmark_score():
    test = BENCHMARK_TASKS["reasoning"]["prompts"][0]

    result = BenchmarkScorer().score(
        test,
        "The original price was 150 GBP because 120 / 0.8 = 150.",
    )

    assert result["score"] == 1.0
    assert result["passed"] is True
    assert result["details"]["expected"] == 150


def test_rubric_benchmark_reports_partial_score():
    test = BENCHMARK_TASKS["summarisation"]["prompts"][0]

    result = BenchmarkScorer().score(
        test,
        "AI can automate tasks and support decisions, but it needs human oversight.",
    )

    assert result["score"] == 0.5
    assert result["passed"] is False
    assert sum(item["matched"] for item in result["details"]["criteria"]) == 3


def test_execution_metrics_score_only_reported_finite_measurements():
    scorer = BenchmarkScorer()
    execution = {
        "success": True,
        "execution_time_ms": 80,
        "usage": {"prompt_tokens": 12, "completion_tokens": 7},
        "metadata": {"cost": {"amount": 0.0004, "basis": "pricing_estimate"}},
    }
    cases = [
        {"evaluation_method": "latency_slo", "maximum_execution_time_ms": 100},
        {"evaluation_method": "token_budget", "maximum_input_tokens": 20, "maximum_output_tokens": 10},
        {"evaluation_method": "cost_ceiling", "maximum_cost": 0.001},
    ]
    assert all(scorer.score(case, None, execution=execution)["passed"] for case in cases)
    execution["metadata"]["cost"] = {"amount": None, "basis": "unknown"}
    assert not scorer.score(cases[-1], None, execution=execution)["passed"]


def test_benchmark_engine_runs_resource_and_cost_acceptance_cases():
    provider_manager = MockBenchmarkProviderManager()
    tasks = {"operational-profile": {
        "name": "Operational profile", "capability": "custom.profile.v1", "prompts": [
            {"id": "latency", "prompt": "measure", "weight": 1,
             "evaluation_method": "latency_slo", "maximum_execution_time_ms": 10},
            {"id": "tokens", "prompt": "measure", "weight": 1,
             "evaluation_method": "token_budget", "maximum_input_tokens": 20,
             "maximum_output_tokens": 10},
            {"id": "cost", "prompt": "measure", "weight": 1,
             "evaluation_method": "cost_ceiling", "maximum_cost": 0.001},
        ],
    }}
    result = asyncio.run(BenchmarkEngine(provider_manager, task_loader=lambda: tasks).run_benchmark(
        provider="private-gateway", model_id="unseen-profile-model", categories=["operational-profile"],
    ))
    assert result["passed_tests"] == 3
    assert result["score_percent"] == 100


def test_code_contract_checks_examples_without_executing_generated_code(tmp_path):
    test = BENCHMARK_TASKS["coding"]["prompts"][0]
    side_effect_path = tmp_path / "should-not-exist"
    source = (
        "from pathlib import Path\n"
        f"Path({str(side_effect_path)!r}).touch()\n"
        "def is_even(n):\n"
        "    return n % 2 == 0\n"
    )

    result = BenchmarkScorer().score(test, source)

    assert result["score"] == 1.0
    assert result["passed"] is True
    assert result["details"]["cases_checked"] == 10
    assert side_effect_path.exists() is False


class MockBenchmarkProviderManager:
    def __init__(self):
        self.calls = []

    async def generate(self, provider, model_id, prompt, **kwargs):
        self.calls.append((provider, model_id, prompt, kwargs))
        if "120 GBP" in prompt:
            response = "The original price is 150 GBP."
        else:
            response = (
                "We cannot conclude that some roses fade. The premises do "
                "not establish that any roses fade quickly."
            )
        return {
            "success": True,
            "response": response,
            "execution_time_ms": 5.0,
            "usage": {"prompt_tokens": 12, "completion_tokens": 7},
            "metadata": {"cost": {"currency": "USD", "amount": 0.0004, "basis": "pricing_estimate", "source": "fixture"}},
        }


def test_benchmark_engine_scores_and_aggregates_without_history():
    provider_manager = MockBenchmarkProviderManager()
    engine = BenchmarkEngine(provider_manager)

    result = asyncio.run(engine.run_benchmark(
        provider="ollama",
        model_id="ollama:test-model",
        categories=["reasoning", "reasoning"],
        budget_scope_id="project-benchmark-r3",
    ))

    assert result["total_tests"] == 2
    assert result["successful_tests"] == 2
    assert result["passed_tests"] == 2
    assert result["failed_tests"] == 0
    assert result["scored_failed_tests"] == 0
    assert result["score_percent"] == 100.0
    assert result["category_scores"] == {"reasoning": 100.0}
    assert result["token_usage"] == {"input_tokens": 24, "output_tokens": 14, "reported_for_tests": 2, "total_tests": 2}
    assert result["cost_accounting"]["amount"] == 0.0008
    assert result["cost_accounting"]["basis"] == "pricing_estimate"
    assert len(provider_manager.calls) == 2
    assert all(call[3]["record_history"] is False for call in provider_manager.calls)
    assert all(call[3]["budget_scope_id"] == "project-benchmark-r3" for call in provider_manager.calls)


def test_benchmark_engine_rejects_empty_and_unknown_categories():
    engine = BenchmarkEngine(MockBenchmarkProviderManager())

    for categories, expected_message in (
        ([], "At least one benchmark category"),
        (["not-a-category"], "Unknown benchmark categories"),
    ):
        try:
            asyncio.run(engine.run_benchmark(
                provider="ollama",
                model_id="test-model",
                categories=categories,
            ))
        except ValueError as error:
            assert expected_message in str(error)
        else:
            raise AssertionError("Expected invalid benchmark categories to fail")


def test_benchmark_engine_runs_open_vocabulary_custom_category():
    provider_manager = MockBenchmarkProviderManager()
    tasks = {
        "spatial-reasoning-v2": {
            "name": "Private spatial reasoning probe",
            "capability": "spatial_reasoning_v2",
            "prompts": [{
                "id": "private_probe_1", "prompt": "120 GBP", "weight": 1.0,
                "evaluation_method": "exact_numeric", "expected_answer": "150",
            }],
        },
    }
    result = asyncio.run(BenchmarkEngine(provider_manager, task_loader=lambda: tasks).run_benchmark(
        provider="lab-gateway-x", model_id="unpublished-model-r17",
        categories=["spatial-reasoning-v2"],
    ))
    assert result["provider"] == "lab-gateway-x"
    assert result["model_id"] == "unpublished-model-r17"
    assert result["category_scores"] == {"spatial-reasoning-v2": 100.0}
    assert result["results"][0]["passed"] is True
