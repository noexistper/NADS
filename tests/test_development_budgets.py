import asyncio

import pytest
from pydantic import ValidationError

from app.api.workspaces import DevelopmentBudgetRequest
from app.orchestration.development_task_executor import DevelopmentTaskExecutor
from app.orchestration.development_scheduler import DevelopmentTaskScheduler
from app.workspaces.repair import propose_tested_repair


def test_budget_request_is_bounded_and_external_scope_requires_explicit_policy():
    budget = DevelopmentBudgetRequest(project_token_limit=12000, task_token_limit=4000,
                                      execution_timeout_seconds=180, max_spend_usd=0)
    assert budget.provider_policy == "local_only"
    assert budget.execution_timeout_seconds == 180
    assert DevelopmentBudgetRequest(provider_policy="authorized_provider").provider_policy == "authorized_provider"
    with pytest.raises(ValidationError):
        DevelopmentBudgetRequest(provider_policy="cloud")
    with pytest.raises(ValidationError):
        DevelopmentBudgetRequest(execution_timeout_seconds=901)


def test_executor_output_allocation_respects_remaining_token_budget():
    payload = {"allocation": {"context_length": 4096, "estimated_context": 700},
               "budgets": {"task_token_limit": 1500}, "budget_tokens_used": 500}
    assert DevelopmentTaskExecutor._output_budget(payload, 1800) == 300


def test_project_token_usage_counts_planning_and_completed_task_usage_once():
    session = {"tasks": [
        {"execution": {"budgets": {"planning_usage": {"total_tokens": 300}}},
         "result": {"usage": {"total_tokens": 500}}},
        {"execution": {"budgets": {"planning_usage": {"total_tokens": 300}}},
         "result": {"usage": {"total_tokens": 200}}},
    ]}
    assert DevelopmentTaskScheduler._session_token_usage(session) == 1000


def test_repair_stops_before_provider_call_when_token_budget_is_exhausted():
    class Runner:
        async def run(self, _payload, _config):
            return {"status": "failed", "exit_code": 1, "output": "test failed"}

    class Providers:
        calls = 0

        async def generate(self, **_kwargs):
            self.calls += 1
            raise AssertionError("Exhausted repair budget must not call a model.")

    providers = Providers()
    report = asyncio.run(propose_tested_repair(
        runner=Runner(), service=object(), providers=providers, workspace_id="a" * 32,
        payload=b'{"main.py":"' + b"x" * 1000 + b'"}', config_directory="temporary",
        path="main.py", provider="ollama", model="qwen3.5:9b", max_attempts=2,
        max_total_tokens=256,
    ))
    assert report["status"] == "repair_not_validated"
    assert report["attempts"] == [{"attempt": 1, "status": "token_budget_exhausted"}]
    assert providers.calls == 0
    assert report["usage"]["api_cost_usd"] == 0.0

