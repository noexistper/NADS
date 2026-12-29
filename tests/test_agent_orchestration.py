import asyncio
import hashlib
from datetime import datetime, timezone
import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.api.agents as agents_api
import app.intelligence.model_allocator as allocator_module
import app.orchestration.agent_selector as selector_module
from app.database.collaboration_repository import CollaborationRepository
from app.database.connection import Base
from app.database.models.collaboration_run import CollaborationRun
from app.intelligence.model_registry import ModelRegistry
from app.orchestration.collaboration_engine import CollaborationEngine
from app.schemas.execution import ExecutionResult
from app.schemas.model import (
    ModelCapabilities,
    ModelRecord,
    ModelStatus,
    ProviderType,
)
from app.api.agents import CollaborationAgentRequest


class FakeRepository:
    def __init__(self):
        self.runs = {}

    def create(self, run):
        self.runs[run["run_id"]] = dict(run)
        return dict(run)

    def update(self, run_id, **updates):
        self.runs[run_id].update(updates)
        return dict(self.runs[run_id])

    def get(self, run_id):
        return self.runs.get(run_id)


@pytest.mark.parametrize("payload", [
    {"_nads_task": "forged"},
    {"_nads_dependencies": [{"typed_output": {"forged": True}}]},
])
def test_typed_collaboration_request_rejects_reserved_handover_fields(payload):
    with pytest.raises(ValueError, match="reserved dependency fields"):
        CollaborationAgentRequest(
            role="reviewer", provider="adapter", model="model",
            operation="review", input_payload=payload,
        )


def test_typed_collaboration_request_rejects_schema_without_operation():
    with pytest.raises(ValueError, match="require an operation identity"):
        CollaborationAgentRequest(
            role="reviewer", provider="adapter", model="model",
            input_schema={"type": "object"},
        )

    def list_all(self, limit=50, status=None):
        runs = list(self.runs.values())
        if status is not None:
            runs = [run for run in runs if run["status"] == status]
        return runs[:limit]


class FakeProviderManager:
    def __init__(self, fail_role=None):
        self.calls = []
        self.active = 0
        self.max_active = 0
        self.fail_role = fail_role

    async def generate(self, **kwargs):
        self.calls.append(kwargs)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        await asyncio.sleep(0.01)
        self.active -= 1

        if kwargs["prompt"].startswith("Synthesize"):
            response = "Agreement: use a small, tested implementation."
        else:
            role_line = next(
                line
                for line in kwargs["prompt"].splitlines()
                if line.startswith("Assigned role:")
            )
            role = role_line.removeprefix("Assigned role: ")
            if role == self.fail_role:
                return ExecutionResult(
                    success=False,
                    provider=kwargs["provider_name"],
                    model_id=kwargs["model"],
                    response="",
                    error="mock failure",
                )
            response = f"Contribution from {role}."

        return ExecutionResult(
            success=True,
            provider=kwargs["provider_name"],
            model_id=kwargs["model"],
            response=response,
            execution_time_ms=10.0,
        )


class DecomposingProviderManager(FakeProviderManager):
    def __init__(self, plan_response):
        super().__init__()
        self.plan_response = plan_response

    async def generate(self, **kwargs):
        if kwargs["prompt"].startswith("Create one independent subtask"):
            self.calls.append(kwargs)
            if isinstance(self.plan_response, Exception):
                raise self.plan_response
            return ExecutionResult(
                success=True,
                provider=kwargs["provider_name"],
                model_id=kwargs["model"],
                response=self.plan_response,
            )
        return await super().generate(**kwargs)


def create_client():
    app = FastAPI()
    app.include_router(agents_api.router)
    return TestClient(app)


def test_collaboration_runs_agents_concurrently_and_persists_synthesis():
    repository = FakeRepository()
    provider_manager = FakeProviderManager()
    engine = CollaborationEngine(provider_manager, repository)

    result = asyncio.run(engine.run(
        task="Design an offline notes tool.",
        agents=[
            {"role": "architect", "provider": "ollama", "model": "model-a"},
            {"role": "reviewer", "provider": "openai", "model": "model-b"},
        ],
        synthesizer_provider="ollama",
        synthesizer_model="model-c",
        record_history=False,
    ))

    assert result["status"] == "completed"
    assert len(result["results"]) == 2
    assert result["synthesis"]["response"].startswith("Agreement:")
    assert provider_manager.max_active == 2
    assert len(provider_manager.calls) == 3
    assert all(call["record_history"] is False for call in provider_manager.calls)
    assert repository.get(result["run_id"])["completed_at"] is not None


def test_dependency_aware_collaboration_hands_off_prerequisite_results_by_role():
    repository = FakeRepository()
    provider_manager = FakeProviderManager()
    engine = CollaborationEngine(provider_manager, repository)
    dependencies = {"reviewer": ["architect"], "tester": ["architect"]}

    result = asyncio.run(engine.run(
        task="Assess a proposed workflow.",
        agents=[
            {"role": "architect", "provider": "private-a", "model": "unknown-r1"},
            {"role": "reviewer", "provider": "private-b", "model": "unknown-r2"},
            {"role": "tester", "provider": "private-c", "model": "unknown-r3"},
        ],
        synthesizer_provider="private-a",
        synthesizer_model="unknown-r4",
        task_dependencies=dependencies,
        record_history=False,
    ))

    assert result["status"] == "completed"
    assert repository.get(result["run_id"])["task_dependencies"] == {
        "architect": [], "reviewer": ["architect"], "tester": ["architect"],
    }
    roles = [
        next(line.removeprefix("Assigned role: ") for line in call["prompt"].splitlines()
             if line.startswith("Assigned role:"))
        for call in provider_manager.calls if not call["prompt"].startswith("Synthesize")
    ]
    assert roles[0] == "architect"
    assert set(roles[1:]) == {"reviewer", "tester"}
    for call in provider_manager.calls:
        if "Assigned role: reviewer" in call["prompt"] or "Assigned role: tester" in call["prompt"]:
            assert "Dependency handover" in call["prompt"]
            assert "Contribution from architect." in call["prompt"]


def test_failed_dependency_blocks_downstream_stage_and_cycle_is_rejected():
    agents = [
        {"role": "architect", "provider": "private-a", "model": "unknown-r1"},
        {"role": "reviewer", "provider": "private-b", "model": "unknown-r2"},
    ]
    repository = FakeRepository()
    provider_manager = FakeProviderManager(fail_role="architect")
    engine = CollaborationEngine(provider_manager, repository)

    result = asyncio.run(engine.run(
        task="Review this plan.", agents=agents,
        synthesizer_provider="private-a", synthesizer_model="unknown-r3",
        task_dependencies={"reviewer": ["architect"]}, record_history=False,
    ))
    reviewer_result = next(item for item in result["results"] if item["role"] == "reviewer")
    assert reviewer_result["success"] is False
    assert reviewer_result["dependency_state"] == "blocked"
    assert "Assigned role: reviewer" not in "\n".join(call["prompt"] for call in provider_manager.calls)

    with pytest.raises(ValueError, match="cycle"):
        asyncio.run(engine.run(
            task="Review this plan.", agents=agents,
            synthesizer_provider="private-a", synthesizer_model="unknown-r3",
            task_dependencies={"architect": ["reviewer"], "reviewer": ["architect"]},
            record_history=False,
        ))


def test_collaboration_dependency_graph_and_finished_roles_survive_database_reopen(tmp_path):
    database_path = tmp_path / "role-dag.db"
    first_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    Base.metadata.create_all(first_engine)
    first_sessions = sessionmaker(bind=first_engine, expire_on_commit=False)
    first_repository = CollaborationRepository(first_sessions, initializer=lambda: None)
    calls = []
    failure_remaining = {"reviewer": 1}

    class Provider:
        def authorize_execution(self, provider, approved):
            assert approved is False

        async def generate(self, **kwargs):
            calls.append(kwargs)
            return ExecutionResult(
                success=True, provider=kwargs["provider_name"], model_id=kwargs["model"],
                response="Agreement after durable typed role handover.",
            )

        async def execute_operation(self, **kwargs):
            calls.append(kwargs)
            if kwargs["operation"] == "build_route":
                return ExecutionResult(
                    success=True, provider=kwargs["provider_name"], model_id=kwargs["model"],
                    response='{"route":["harbor","ridge"]}',
                    metadata={"typed_output": {"route": ["harbor", "ridge"]}},
                )
            role = "reviewer"
            if failure_remaining.get(role, 0):
                failure_remaining[role] -= 1
                return ExecutionResult(success=False, provider=kwargs["provider_name"],
                                       model_id=kwargs["model"], response="", error="synthetic interruption")
            return ExecutionResult(
                success=True, provider=kwargs["provider_name"], model_id=kwargs["model"],
                response='{"accepted":true}', metadata={"typed_output": {"accepted": True}},
            )

    provider = Provider()
    agents = [
        {"role": "architect", "provider": "private-plan", "model": "plan-model",
         "operation": "build_route", "input_payload": {"start": "harbor"},
         "output_schema": {"type": "object", "required": ["route"],
                           "properties": {"route": {"type": "array", "items": {"type": "string"}}}}},
        {"role": "reviewer", "provider": "private-review", "model": "review-model",
         "operation": "check_route", "input_payload": {"task": "inspect"},
         "input_schema": {"type": "object", "required": ["_nads_dependencies"],
                          "properties": {"_nads_dependencies": {"type": "array"}}},
         "output_schema": {"type": "object", "required": ["accepted"],
                           "properties": {"accepted": {"type": "boolean"}}}},
    ]
    dependencies = {"reviewer": ["architect"]}
    first_result = asyncio.run(CollaborationEngine(provider, first_repository).run(
        task="Evaluate the resilient workflow.", agents=agents,
        synthesizer_provider="private-plan", synthesizer_model="plan-model",
        task_dependencies=dependencies, record_history=False, run_id="durable-role-dag",
    ))
    assert first_result["status"] == "partial"
    assert first_result["task_dependencies"] == {"architect": [], "reviewer": ["architect"]}
    first_engine.dispose()

    reopened_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    reopened_sessions = sessionmaker(bind=reopened_engine, expire_on_commit=False)
    reopened_repository = CollaborationRepository(reopened_sessions, initializer=lambda: None)
    persisted = reopened_repository.get("durable-role-dag")
    assert persisted["task_dependencies"] == {"architect": [], "reviewer": ["architect"]}
    resumed = asyncio.run(CollaborationEngine(provider, reopened_repository).run(
        task="Evaluate the resilient workflow.", agents=agents,
        synthesizer_provider="private-plan", synthesizer_model="plan-model",
        task_dependencies=dependencies, record_history=False, run_id="durable-role-dag",
    ))
    assert resumed["status"] == "completed"
    assert sum(call.get("operation") == "build_route" for call in calls) == 1
    assert sum(call.get("operation") == "check_route" for call in calls) == 2
    review_call = next(call for call in reversed(calls) if call.get("operation") == "check_route")
    assert review_call["input_payload"]["_nads_dependencies"] == [{
        "role": "architect", "provider": "private-plan", "model": "plan-model",
        "typed_output": {"route": ["harbor", "ridge"]},
    }]
    reopened_engine.dispose()


def test_recommendation_returns_confirmable_team_without_starting_inference(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "agents-test-key")
    selection_calls = []

    class FakeSelector:
        def select(self, **kwargs):
            selection_calls.append(kwargs)
            return {
                "status": "selected",
                "task_analysis": {"required_capabilities": ["reasoning"]},
                "agents": [
                    {"role": "analyst", "provider": "private-a", "model": "model-r"},
                    {"role": "critic", "provider": "private-b", "model": "model-s"},
                ],
                "rejected_models": [],
            }

    monkeypatch.setattr(agents_api, "agent_selector", FakeSelector())
    response = create_client().post(
        "/api/v1/agents/recommend",
        headers={"Authorization": "Bearer agents-test-key"},
        json={
            "task": "Review the research options and identify a robust plan.",
            "agent_count": 2,
            "required_capabilities": ["robotics_navigation"],
            "agent_roles": ["analyst", "critic"],
        },
    )

    assert response.status_code == 200
    assert response.json()["selection_mode"] == "recommend_then_confirm"
    assert response.json()["confirmation_required"] is True
    assert response.json()["execution_started"] is False
    assert response.json()["provider_calls_made"] == 0
    assert selection_calls[0]["required_capabilities"] == ["robotics_navigation"]


def test_collaboration_records_partial_agent_failure_without_losing_successes():
    repository = FakeRepository()
    engine = CollaborationEngine(
        FakeProviderManager(fail_role="reviewer"),
        repository,
    )

    result = asyncio.run(engine.run(
        task="Review this design.",
        agents=[
            {"role": "architect", "provider": "ollama", "model": "model-a"},
            {"role": "reviewer", "provider": "openai", "model": "model-b"},
        ],
        synthesizer_provider="ollama",
        synthesizer_model="model-c",
    ))

    assert result["status"] == "partial"
    assert [item["success"] for item in result["results"]] == [True, False]
    assert result["synthesis"]["success"] is True


def test_interrupted_collaboration_resume_reuses_completed_agent_stage():
    repository = FakeRepository()

    class InterruptibleProviderManager:
        def __init__(self):
            self.calls = []
            self.architect_done = asyncio.Event()
            self.reviewer_started = asyncio.Event()
            self.allow_reviewer = False

        async def generate(self, **kwargs):
            prompt = kwargs["prompt"]
            self.calls.append(prompt)
            if "Assigned role: architect" in prompt:
                self.architect_done.set()
                return ExecutionResult(
                    success=True, provider=kwargs["provider_name"], model_id=kwargs["model"],
                    response="Completed architecture contribution.",
                )
            if "Assigned role: reviewer" in prompt:
                self.reviewer_started.set()
                while not self.allow_reviewer:
                    await asyncio.sleep(0)
                return ExecutionResult(
                    success=True, provider=kwargs["provider_name"], model_id=kwargs["model"],
                    response="Completed review contribution.",
                )
            return ExecutionResult(
                success=True, provider=kwargs["provider_name"], model_id=kwargs["model"],
                response="Synthesis completed.",
            )

    providers = InterruptibleProviderManager()
    engine = CollaborationEngine(providers, repository)
    args = {
        "run_id": "recoverable-collaboration-r4",
        "task": "Assess a small offline research workflow.",
        "agents": [
            {"role": "architect", "provider": "private-a", "model": "model-r1"},
            {"role": "reviewer", "provider": "private-b", "model": "model-r2"},
        ],
        "synthesizer_provider": "private-a",
        "synthesizer_model": "model-r3",
    }

    async def interrupt_then_resume():
        active = asyncio.create_task(engine.run(**args))
        await providers.architect_done.wait()
        await providers.reviewer_started.wait()
        await asyncio.sleep(0)
        active.cancel()
        try:
            await active
        except asyncio.CancelledError:
            pass
        assert [item["stage_index"] for item in repository.get(args["run_id"])["results"]] == [0]
        args["agents"][1] = {
            "role": "reviewer", "provider": "private-c", "model": "replacement-r4",
        }
        providers.allow_reviewer = True
        return await engine.run(**args)

    result = asyncio.run(interrupt_then_resume())
    assert result["status"] == "completed"
    assert [item["stage_index"] for item in result["results"]] == [0, 1]
    assert sum("Assigned role: architect" in prompt for prompt in providers.calls) == 1
    assert sum("Assigned role: reviewer" in prompt for prompt in providers.calls) == 2
    assert any("replacement-r4" in prompt for prompt in providers.calls)
    assert sum(prompt.startswith("Synthesize") for prompt in providers.calls) == 1


def test_collaboration_resume_cannot_replace_a_completed_stage():
    repository = FakeRepository()
    agents = [
        {"role": "architect", "provider": "private-a", "model": "model-r1"},
        {"role": "reviewer", "provider": "private-b", "model": "model-r2"},
    ]
    repository.create({
        "run_id": "completed-stage-r5", "status": "interrupted",
        "task": "Review a workflow.", "budget_scope_id": None,
        "agent_count": 2, "agents": agents,
        "results": [{
            **agents[0], "stage_index": 0, "success": True,
            "response": "Architecture evidence retained.",
        }],
        "synthesis": None, "started_at": "2026-12-24T00:00:00+00:00",
        "completed_at": "2026-12-24T00:01:00+00:00",
    })
    engine = CollaborationEngine(FakeProviderManager(), repository)
    agents[0] = {"role": "architect", "provider": "private-c", "model": "replacement-r5"}

    try:
        asyncio.run(engine.run(
            run_id="completed-stage-r5", task="Review a workflow.", agents=agents,
            synthesizer_provider="private-a", synthesizer_model="model-r3",
        ))
    except ValueError as error:
        assert "completed collaboration stage cannot be reassigned" in str(error)
    else:
        raise AssertionError("A completed stage must not be replaced on resume.")


def test_collaboration_decomposes_and_persists_role_specific_subtasks():
    repository = FakeRepository()
    provider_manager = DecomposingProviderManager(
        '```json\n{"tasks":['
        '{"task":"Map the system boundaries."},'
        '{"task":"Identify reliability risks."}]}'
        '\n```'
    )
    engine = CollaborationEngine(provider_manager, repository)

    result = asyncio.run(engine.run(
        task="Review this service architecture.",
        agents=[
            {"role": "architect", "provider": "ollama", "model": "model-a"},
            {"role": "reviewer", "provider": "openai", "model": "model-b"},
        ],
        synthesizer_provider="ollama",
        synthesizer_model="model-c",
        record_history=False,
        decompose_task=True,
        paid_execution_authorized=True,
        budget_scope_id="finance-project-r7",
    ))

    assert result["status"] == "completed"
    assert [agent["delegation_status"] for agent in result["agents"]] == [
        "planned",
        "planned",
    ]
    assert [agent["delegated_task"] for agent in result["agents"]] == [
        "Map the system boundaries.",
        "Identify reliability risks.",
    ]
    agent_calls = [
        call for call in provider_manager.calls
        if call["prompt"].startswith("Work independently")
    ]
    assert "Map the system boundaries." in agent_calls[0]["prompt"]
    assert "Identify reliability risks." in agent_calls[1]["prompt"]
    assert len(provider_manager.calls) == 4
    assert all(call["record_history"] is False for call in provider_manager.calls)
    assert all(call["budget_scope_id"] == "finance-project-r7" for call in provider_manager.calls)
    assert all(call["paid_execution_authorized"] is True for call in provider_manager.calls)
    assert repository.get(result["run_id"])["budget_scope_id"] == "finance-project-r7"
    synthesis_call = next(
        call for call in provider_manager.calls
        if call["prompt"].startswith("Synthesize")
    )
    assert "delegated_task" in synthesis_call["prompt"]
    assert repository.get(result["run_id"])["agents"] == result["agents"]


def test_invalid_decomposition_falls_back_to_shared_original_task():
    repository = FakeRepository()
    provider_manager = DecomposingProviderManager('{"tasks": []}')
    engine = CollaborationEngine(provider_manager, repository)

    result = asyncio.run(engine.run(
        task="Review this service architecture.",
        agents=[
            {"role": "architect", "provider": "ollama", "model": "model-a"},
            {"role": "reviewer", "provider": "openai", "model": "model-b"},
        ],
        synthesizer_provider="ollama",
        synthesizer_model="model-c",
        decompose_task=True,
    ))

    assert result["status"] == "completed"
    assert all(agent["delegation_status"] == "fallback" for agent in result["agents"])
    agent_calls = [
        call for call in provider_manager.calls
        if call["prompt"].startswith("Work independently")
    ]
    assert all("Review this service architecture." in call["prompt"] for call in agent_calls)
    assert all("delegated_task" not in agent for agent in result["agents"])


def test_decomposition_provider_error_falls_back_without_stopping_collaboration():
    repository = FakeRepository()
    provider_manager = DecomposingProviderManager(RuntimeError("planner failed"))
    engine = CollaborationEngine(provider_manager, repository)

    result = asyncio.run(engine.run(
        task="Review this service architecture.",
        agents=[
            {"role": "architect", "provider": "ollama", "model": "model-a"},
            {"role": "reviewer", "provider": "openai", "model": "model-b"},
        ],
        synthesizer_provider="ollama",
        synthesizer_model="model-c",
        decompose_task=True,
    ))

    assert result["status"] == "completed"
    assert all(agent["delegation_status"] == "fallback" for agent in result["agents"])
    assert len(result["results"]) == 2


def test_collaboration_api_is_key_gated_and_checks_registered_providers(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "agents-test-key")
    calls = []

    class FakeEngine:
        async def run(self, **kwargs):
            calls.append(kwargs)
            return {
                "run_id": "a" * 32,
                "status": "completed",
                "results": [],
            }

    monkeypatch.setattr(agents_api, "collaboration_engine", FakeEngine())
    monkeypatch.setattr(
        agents_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider in {"ollama", "openai"} else None,
    )
    client = create_client()
    payload = {
        "task": "Review the API design.",
        "budget_scope_id": "api-project-r7",
        "agents": [
            {"role": "architect", "provider": "ollama", "model": "a"},
            {"role": "reviewer", "provider": "openai", "model": "b"},
        ],
        "synthesizer_provider": "ollama",
        "synthesizer_model": "c",
        "record_history": False,
        "decompose_task": True,
    }

    unauthorized = client.post("/api/v1/agents/collaborate", json=payload)
    response = client.post(
        "/api/v1/agents/collaborate",
        headers={"Authorization": "Bearer agents-test-key"},
        json=payload,
    )

    assert unauthorized.status_code == 401
    assert response.status_code == 200
    assert calls[0]["record_history"] is False
    assert calls[0]["decompose_task"] is True
    assert calls[0]["budget_scope_id"] == "api-project-r7"
    assert len(calls[0]["agents"]) == 2

    mismatched_roles = client.post(
        "/api/v1/agents/collaborate",
        headers={"Authorization": "Bearer agents-test-key"},
        json={
            "task": "Review the API design.",
            "agent_roles": ["architect", "reviewer", "tester"],
        },
    )
    assert mismatched_roles.status_code == 422

    payload["synthesizer_provider"] = "missing"
    unknown = client.post(
        "/api/v1/agents/collaborate",
        headers={"Authorization": "Bearer agents-test-key"},
        json=payload,
    )
    assert unknown.status_code == 404


def test_agent_selector_uses_distinct_models_and_records_allocation_evidence(
    monkeypatch,
):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(
            model_id="test:model-a",
            name="Model A",
            provider="ollama",
            provider_type=ProviderType.LOCAL,
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(reasoning=True),
        ),
        ModelRecord(
            model_id="test:model-b",
            name="Model B",
            provider="openai",
            provider_type=ProviderType.CLOUD,
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(reasoning=True),
        ),
    ])
    monkeypatch.setattr(allocator_module, "model_registry", registry)
    allocator = allocator_module.ModelAllocator()
    monkeypatch.setattr(
        selector_module.provider_manager,
        "get_provider",
        lambda provider: object() if provider in {"ollama", "openai"} else None,
    )

    class FakeBenchmarks:
        def compare(self, model_ids, category=None):
            return [
                {
                    "model_id": model_id,
                    "benchmark_runs": 1,
                    "average_score_percent": (
                        90.0 if model_id.endswith("b") else 30.0
                    ),
                }
                for model_id in model_ids
            ]

    selector = selector_module.AgentSelector(
        allocator=allocator,
        analyzer=selector_module.task_analyzer,
        providers=selector_module.provider_manager,
        benchmarks=FakeBenchmarks(),
    )

    result = selector.select(
        "Compare these two design approaches.",
        count=2,
        roles=["architecture reviewer", "security analyst"],
    )

    assert result["status"] == "selected"
    assert len({agent["model"] for agent in result["agents"]}) == 2
    assert all(
        agent["selection_method"] == "capability_and_benchmark_ranking"
        for agent in result["agents"]
    )
    assert all("evaluation" in agent["allocation_evidence"] for agent in result["agents"])
    assert result["agents"][0]["model"] == "test:model-b"
    assert [agent["role"] for agent in result["agents"]] == [
        "architecture reviewer",
        "security analyst",
    ]


def test_agent_selector_forms_team_from_unknown_models_and_custom_capability(
    monkeypatch,
):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(
            model_id="private-a:foundation-r17",
            name="Private Navigation R17",
            provider="private-a",
            provider_type="remote-research-runtime",
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(robotics_navigation=True),
            capability_evidence={"robotics_navigation": "verified"},
        ),
        ModelRecord(
            model_id="private-b:spatial-predictor-4",
            name="Spatial Predictor 4",
            provider="private-b",
            provider_type="edge-inference-network",
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(robotics_navigation=True),
            capability_evidence={"robotics_navigation": "declared"},
        ),
    ])
    monkeypatch.setattr(allocator_module, "model_registry", registry)

    class FakeAnalyzer:
        def analyze(self, _task):
            return {
                "required_capabilities": [],
                "task_categories": [],
                "expected_outputs": [],
            }

    class FakeProviders:
        def get_provider(self, provider):
            return object() if provider in {"private-a", "private-b"} else None

    class FakeBenchmarks:
        def compare(self, _model_ids, category=None):
            return []

    selector = selector_module.AgentSelector(
        allocator=allocator_module.ModelAllocator(),
        analyzer=FakeAnalyzer(),
        providers=FakeProviders(),
        benchmarks=FakeBenchmarks(),
    )

    result = selector.select(
        "Coordinate the rover through the mapped terrain.",
        count=2,
        roles=["route planner", "trajectory reviewer"],
        required_capabilities=["robotics_navigation"],
    )

    assert result["status"] == "selected"
    assert {agent["model"] for agent in result["agents"]} == {
        "private-a:foundation-r17",
        "private-b:spatial-predictor-4",
    }
    assert {agent["provider"] for agent in result["agents"]} == {
        "private-a",
        "private-b",
    }


def test_agent_selector_uses_category_matched_execution_history(monkeypatch):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(
            model_id="test:model-a",
            name="Model A",
            provider="ollama",
            provider_type=ProviderType.LOCAL,
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(reasoning=True),
        ),
        ModelRecord(
            model_id="test:model-b",
            name="Model B",
            provider="openai",
            provider_type=ProviderType.CLOUD,
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(reasoning=True),
        ),
    ])
    monkeypatch.setattr(allocator_module, "model_registry", registry)

    class EmptyBenchmarks:
        def compare(self, model_ids, category=None):
            return [
                {
                    "model_id": model_id,
                    "benchmark_runs": 0,
                    "average_score_percent": None,
                }
                for model_id in model_ids
            ]

    class FakeExecutionHistory:
        def recent_for_models(self, model_ids):
            return [
                {
                    "model_id": model_id,
                    "prompt": "Compare these two design approaches.",
                    "success": model_id.endswith("a"),
                    "execution_time_ms": 20.0,
                }
                for model_id in model_ids
                for _ in range(3)
            ]

    monkeypatch.setattr(
        selector_module.provider_manager,
        "get_provider",
        lambda provider: object(),
    )
    selector = selector_module.AgentSelector(
        allocator=allocator_module.ModelAllocator(),
        analyzer=selector_module.task_analyzer,
        providers=selector_module.provider_manager,
        benchmarks=EmptyBenchmarks(),
        execution_history=FakeExecutionHistory(),
    )

    result = selector.select("Compare these two design approaches.", count=2)

    assert result["agents"][0]["model"] == "test:model-a"
    evidence = result["agents"][0]["allocation_evidence"]["execution_history"]
    assert evidence["categories"] == ["reasoning"]
    assert evidence["matched_executions"] == 3
    assert evidence["success_rate_percent"] == 100.0
    assert evidence["selection_score_percent"] == 71.43


def test_agent_selector_excludes_recently_unavailable_provider_and_breaks_ties_by_price(
    monkeypatch,
):
    registry = ModelRegistry()
    for name, provider, rate in [
        ("offline", "ollama", 0),
        ("unknown", "openai", None),
        ("expensive", "openai", 5),
        ("affordable", "openai", 1),
    ]:
        registry.register(ModelRecord(
            model_id=f"{provider}:{name}",
            name=name,
            provider=provider,
            provider_type=ProviderType.CLOUD,
            status=ModelStatus.AVAILABLE,
            capabilities=ModelCapabilities(reasoning=True),
            cost_per_million_input_tokens=rate,
            cost_per_million_output_tokens=rate,
        ))
    monkeypatch.setattr(allocator_module, "model_registry", registry)
    monkeypatch.setattr(selector_module.provider_manager, "get_provider", lambda _: object())

    class EmptyBenchmarks:
        def compare(self, model_ids, category=None):
            return []

    selector = selector_module.AgentSelector(
        allocator=allocator_module.ModelAllocator(),
        analyzer=selector_module.task_analyzer,
        providers=selector_module.provider_manager,
        benchmarks=EmptyBenchmarks(),
        availability=lambda provider: provider != "ollama",
    )
    result = selector.select("Compare these designs.", count=2)
    assert [agent["model"] for agent in result["agents"]] == [
        "openai:affordable", "openai:expensive",
    ]
    evidence = result["agents"][0]["allocation_evidence"]
    assert evidence["combined_price_per_million"] == 2
    assert evidence["recent_provider_available"] is True
    assert any(item["model_id"] == "ollama:offline" for item in result["rejected_models"])


def test_agent_selector_falls_back_when_benchmark_history_is_unavailable(
    monkeypatch,
):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(
            model_id="test:model-a",
            name="Model A",
            provider="ollama",
            provider_type=ProviderType.LOCAL,
            status=ModelStatus.AVAILABLE,
        ),
        ModelRecord(
            model_id="test:model-b",
            name="Model B",
            provider="openai",
            provider_type=ProviderType.CLOUD,
            status=ModelStatus.AVAILABLE,
        ),
    ])
    monkeypatch.setattr(allocator_module, "model_registry", registry)
    allocator = allocator_module.ModelAllocator()
    monkeypatch.setattr(
        selector_module.provider_manager,
        "get_provider",
        lambda provider: object(),
    )

    class BrokenBenchmarks:
        def compare(self, model_ids, category=None):
            raise RuntimeError("benchmark storage unavailable")

    selector = selector_module.AgentSelector(
        allocator=allocator,
        analyzer=selector_module.task_analyzer,
        providers=selector_module.provider_manager,
        benchmarks=BrokenBenchmarks(),
    )
    result = selector.select("Review this project.", count=2)

    assert result["status"] == "selected"
    assert all(
        agent["allocation_evidence"]["benchmark"]["benchmark_runs"] == 0
        for agent in result["agents"]
    )


def test_collaboration_api_can_select_models_automatically(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "agents-test-key")
    captured = []
    selection_calls = []

    class FakeSelector:
        def select(self, **kwargs):
            selection_calls.append(kwargs)
            return {
                "status": "selected",
                "agents": [
                    {
                        "role": "independent analyst",
                        "provider": "ollama",
                        "model": "model-a",
                        "selection_method": "capability_and_benchmark_ranking",
                        "allocation_evidence": {"reasons": ["available"]},
                    },
                    {
                        "role": "critical reviewer",
                        "provider": "openai",
                        "model": "model-b",
                        "selection_method": "capability_and_benchmark_ranking",
                        "allocation_evidence": {"reasons": ["available"]},
                    },
                ],
            }

    class FakeEngine:
        async def run(self, **kwargs):
            captured.append(kwargs)
            return {"status": "completed", "agents": kwargs["agents"]}

    monkeypatch.setattr(agents_api, "agent_selector", FakeSelector())
    monkeypatch.setattr(agents_api, "collaboration_engine", FakeEngine())
    monkeypatch.setattr(
        agents_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider in {"ollama", "openai"} else None,
    )

    response = create_client().post(
        "/api/v1/agents/collaborate",
        headers={"Authorization": "Bearer agents-test-key"},
        json={
            "task": "Compare these two design approaches.",
            "agent_roles": ["architecture reviewer", "security analyst"],
        },
    )

    assert response.status_code == 200
    assert selection_calls[0]["roles"] == [
        "architecture reviewer",
        "security analyst",
    ]
    assert captured[0]["synthesizer_provider"] == "ollama"
    assert captured[0]["synthesizer_model"] == "model-a"
    assert captured[0]["agents"][0]["selection_method"] == (
        "capability_and_benchmark_ranking"
    )


def test_collaboration_api_persists_integrated_run_for_history_routes(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "agents-test-key")
    database_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=database_engine)
    repository = CollaborationRepository(
        session_factory=sessionmaker(
            bind=database_engine,
            expire_on_commit=False,
        ),
        initializer=lambda: None,
    )
    provider_manager = FakeProviderManager()
    monkeypatch.setattr(
        agents_api,
        "collaboration_engine",
        CollaborationEngine(provider_manager, repository),
    )
    monkeypatch.setattr(agents_api, "collaboration_repository", repository)
    monkeypatch.setattr(
        agents_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider in {"ollama", "openai"} else None,
    )
    client = create_client()

    response = client.post(
        "/api/v1/agents/collaborate",
        headers={"Authorization": "Bearer agents-test-key"},
        json={
            "task": "Review this design for a local notes application.",
            "agents": [
                {"role": "architect", "provider": "ollama", "model": "model-a"},
                {"role": "reviewer", "provider": "openai", "model": "model-b"},
            ],
            "synthesizer_provider": "ollama",
            "synthesizer_model": "model-a",
            "record_history": False,
            "decompose_task": False,
        },
    )

    run_id = response.json()["run_id"]
    listed = client.get(
        "/api/v1/agents/collaborations?status=completed",
        headers={"Authorization": "Bearer agents-test-key"},
    )
    retrieved = client.get(
        f"/api/v1/agents/collaborations/{run_id}",
        headers={"Authorization": "Bearer agents-test-key"},
    )
    next_page = client.get(
        "/api/v1/agents/collaborations?limit=10&offset=1",
        headers={"Authorization": "Bearer agents-test-key"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert listed.json()["count"] == 1
    assert retrieved.json()["synthesis"]["success"] is True
    assert next_page.json()["collaborations"] == []
    assert len(retrieved.json()["results"]) == 2
    assert len(provider_manager.calls) == 3
    assert all(call["record_history"] is False for call in provider_manager.calls)
    database_engine.dispose()


def test_collaboration_history_hides_ownerless_and_foreign_runs_from_users(monkeypatch):
    monkeypatch.setenv("NADS_OPERATOR_API_KEY", "collaboration-owner-operator")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "collaboration-owner-reader")
    database_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=database_engine)
    repository = CollaborationRepository(
        session_factory=sessionmaker(bind=database_engine, expire_on_commit=False),
        initializer=lambda: None,
    )
    now = datetime.now(timezone.utc).isoformat()
    common = {"status": "completed", "task": "Private run", "agent_count": 2,
              "agents": [], "results": [], "started_at": now}
    operator_owner = "credential_" + hashlib.sha256(b"collaboration-owner-operator").hexdigest()
    other_owner = "credential_" + hashlib.sha256(b"another-owner").hexdigest()
    repository.create({**common, "run_id": "owner-run", "owner_id": operator_owner})
    repository.create({**common, "run_id": "foreign-run", "owner_id": other_owner})
    repository.create({**common, "run_id": "legacy-ownerless-run"})
    monkeypatch.setattr(agents_api, "collaboration_repository", repository)
    client = create_client()

    operator_headers = {"Authorization": "Bearer collaboration-owner-operator"}
    reader_headers = {"Authorization": "Bearer collaboration-owner-reader"}
    listed = client.get("/api/v1/agents/collaborations", headers=operator_headers)
    assert [item["run_id"] for item in listed.json()["collaborations"]] == ["owner-run"]
    assert client.get("/api/v1/agents/collaborations/owner-run", headers=operator_headers).status_code == 200
    assert client.get("/api/v1/agents/collaborations/foreign-run", headers=operator_headers).status_code == 404
    assert client.get("/api/v1/agents/collaborations/legacy-ownerless-run", headers=operator_headers).status_code == 404
    assert client.get("/api/v1/agents/collaborations", headers=reader_headers).json()["collaborations"] == []
    database_engine.dispose()


def test_collaboration_repository_persists_and_lists_without_project_database(
):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    repository = CollaborationRepository(
        session_factory=session_factory,
        initializer=lambda: None,
    )
    started_at = datetime.now(timezone.utc).isoformat()
    run = repository.create({
        "run_id": "b" * 32,
        "status": "running",
        "task": "Test persistence.",
        "agent_count": 2,
        "agents": [{"role": "architect", "model": "a"}],
        "results": [],
        "synthesis": None,
        "started_at": started_at,
    })
    completed = repository.update(
        run["run_id"],
        status="completed",
        agents=[{"role": "architect", "delegation_status": "planned"}],
        results=[{"success": True, "response": "done"}],
        completed_at=datetime.now(timezone.utc).isoformat(),
    )

    assert repository.get(run["run_id"])["status"] == "completed"
    assert completed["results"][0]["response"] == "done"
    assert completed["agents"][0]["delegation_status"] == "planned"
    assert repository.list_all()[0]["run_id"] == run["run_id"]
    engine.dispose()


def test_collaboration_repository_recovers_stale_running_runs_after_database_reopen(tmp_path):
    database_path = tmp_path / "collaboration-restart.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    repository = CollaborationRepository(
        session_factory=session_factory,
        initializer=lambda: None,
    )
    repository.create({
        "run_id": "c" * 32,
        "status": "running",
        "task": "Interrupted run.",
        "agent_count": 2,
        "agents": [],
        "results": [],
        "synthesis": None,
        "started_at": datetime.now(timezone.utc).isoformat(),
    })

    engine.dispose()

    reopened_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    reopened_factory = sessionmaker(bind=reopened_engine, expire_on_commit=False)
    recovered_repository = CollaborationRepository(
        session_factory=reopened_factory,
        initializer=lambda: None,
    )
    assert recovered_repository.recover_running() == 1
    interrupted = recovered_repository.get("c" * 32)
    assert interrupted["status"] == "interrupted"
    assert interrupted["completed_at"] is not None
    assert recovered_repository.list_all(status="running") == []
    reopened_engine.dispose()
