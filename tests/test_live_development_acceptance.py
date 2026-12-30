"""Four-language lifecycle acceptance in disposable SQLite/workspace storage.

Set NADS_RUN_DELIVERY_ACCEPTANCE=1 with a provider, model, preloaded Docker
runtime, and (for external providers) an approved spend policy to run. Every
generated file is executed only by the restricted Docker test runner. Proposal
application is the explicit operator gate; generated behavior exercises repair.
"""

import asyncio
import json
import os
from pathlib import Path
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import workspaces as workspaces_api
from app.database.agent_job_repository import AgentJobRepository
from app.database.connection import Base
from app.database.development_session_repository import DevelopmentSessionRepository
from app.intelligence.model_allocator import model_allocator
from app.orchestration.agent_job_worker import AgentJobWorker
from app.orchestration.development_scheduler import DevelopmentTaskScheduler
from app.orchestration.development_task_executor import DevelopmentTaskExecutor
from app.providers import provider_manager
from app.workspaces.dependencies import dependency_manager
from app.workspaces.service import WorkspaceService
from app.workspaces.test_runner import WorkspaceTestRunner
from app.workspaces.runtime_registry import RuntimeRegistry


PROVIDER = os.getenv("NADS_ACCEPTANCE_PROVIDER", "ollama").strip()
MODEL = os.getenv("NADS_ACCEPTANCE_MODEL", "").strip()
MAX_ACCEPTANCE_SPEND_USD = 10.50
PLANNING_MODEL = os.getenv("NADS_ACCEPTANCE_PLANNING_MODEL", MODEL).strip()
try:
    PLANNING_MODELS = json.loads(os.getenv("NADS_ACCEPTANCE_PLANNING_MODELS", "{}"))
except json.JSONDecodeError:
    PLANNING_MODELS = {}
BRIEFS = {
    "python": (
        "Build a small Python task manager named Tiny Tasks. It must let a caller create, list, and complete tasks; "
        "persist tasks in a local SQLite database across process restarts; reject empty or whitespace-only titles; "
        "include automated unittest coverage for persistence and validation; and include clear README installation and usage documentation. "
        "Use only the Python standard library and sqlite3. Implement a TaskStore class in task_manager.py with "
        "create_task(title), list_tasks(), and complete_task(task_id)."
    ),
    "javascript": (
        "Build a small JavaScript task manager named Tiny Tasks. It must create, list and complete tasks; "
        "persist them to a local JSON file across process restarts; reject empty or whitespace-only titles; "
        "include automated tests for persistence and validation, and README installation and usage documentation. "
        "Use only Node.js built-in modules and node:test; do not add external dependencies."
    ),
    "typescript": (
        "Build a small TypeScript task manager named Tiny Tasks. It must create, list and complete tasks; "
        "persist them to a local JSON file across process restarts; reject empty or whitespace-only titles; "
        "include automated tests for persistence and validation, and README installation and usage documentation. "
        "Use Node.js built-in modules, node:test and Node's built-in TypeScript stripping; do not add dependencies."
    ),
    "rust": (
        "Build a small Rust task manager named Tiny Tasks. It must create, list and complete tasks; "
        "persist them locally across process restarts; reject empty or whitespace-only titles; "
        "include automated tests for persistence and validation, plus README installation and usage documentation. "
        "Use only the Rust standard library and no external crates."
    ),
}


def _register_acceptance_inventory(adapter, provider: str, is_external: bool) -> list:
    """Register provider inventory before the first priced planner call."""
    from app.intelligence.model_normalizer import model_normalizer
    from app.intelligence.model_registry import model_registry
    from app.schemas.model import ProviderType

    inventory = asyncio.run(adapter.discover_models())
    records = []
    for item in inventory:
        record = model_normalizer.normalize(
            item=item, provider=provider,
            provider_type=ProviderType.CLOUD if is_external else ProviderType.LOCAL,
        )
        if is_external and record.model_id.removeprefix(f"{provider}:") == MODEL.removeprefix(f"{provider}:"):
            input_price = float(os.environ["NADS_ACCEPTANCE_INPUT_USD_PER_MILLION"])
            output_price = float(os.environ["NADS_ACCEPTANCE_OUTPUT_USD_PER_MILLION"])
            context_tokens = int(os.environ["NADS_ACCEPTANCE_CONTEXT_TOKENS"])
            assert input_price >= 0 and output_price >= 0 and context_tokens >= 4096
            record = record.model_copy(update={
                "cost_per_million_input_tokens": input_price,
                "cost_per_million_output_tokens": output_price,
                "metadata": record.metadata.model_copy(update={"context_length": context_tokens}),
            })
        records.append(record)
    if is_external:
        selected = [record for record in records
                    if record.model_id.removeprefix(f"{provider}:") == MODEL.removeprefix(f"{provider}:")]
        assert len(selected) == 1 and selected[0].cost_per_million_input_tokens is not None \
            and selected[0].cost_per_million_output_tokens is not None, (
                "The approved hosted model must be discovered and have configured input/output prices."
            )
        assert selected[0].model_id.removeprefix(f"{provider}:") == PLANNING_MODEL.removeprefix(f"{provider}:"), (
            "Hosted planning and task execution must use the same priced acceptance model."
        )
    model_registry.register_many(records)
    return records


@pytest.mark.skipif(os.getenv("NADS_RUN_DELIVERY_ACCEPTANCE") != "1",
                    reason="Requires an explicitly enabled four-language delivery acceptance run.")
@pytest.mark.parametrize("language", ["python", "javascript", "typescript", "rust"])
def test_natural_language_to_project_delivery(monkeypatch, tmp_path, language):
    assert PROVIDER, "Set NADS_ACCEPTANCE_PROVIDER to a registered compatible provider."
    assert MODEL, "Set NADS_ACCEPTANCE_MODEL to the approved model identifier before enabling acceptance."
    assert PLANNING_MODEL, "Set NADS_ACCEPTANCE_PLANNING_MODEL or NADS_ACCEPTANCE_MODEL before enabling acceptance."
    assert isinstance(PLANNING_MODELS, dict), "NADS_ACCEPTANCE_PLANNING_MODELS must be a JSON object by language."
    selected_planning_model = str(PLANNING_MODELS.get(language, PLANNING_MODEL)).strip()
    assert selected_planning_model, f"No planning model is configured for {language}."
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "true")
    monkeypatch.setenv("NADS_API_KEY", "temporary-acceptance-key")
    # Keep the integration run within the operator-configured local context
    # budget. Default to the platform ceiling only when no limit was supplied.
    monkeypatch.setenv("NADS_OLLAMA_NUM_CTX", os.getenv("NADS_OLLAMA_NUM_CTX", "4096"))
    monkeypatch.setenv("NADS_AGENT_WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("NADS_OLLAMA_MAX_CONCURRENT", "1")
    monkeypatch.setenv("NADS_WORKSPACE_MAX_CONCURRENT", "1")
    adapter = provider_manager.get_provider(PROVIDER)
    assert adapter is not None, f"Provider is not registered: {PROVIDER}"
    is_external = getattr(adapter, "execution_scope", "external") != "local"
    if is_external:
        assert os.getenv("NADS_ACCEPTANCE_PAID_APPROVED") == "1", (
            "Hosted acceptance requires explicit approval for the configured provider and spending cap."
        )
        from app.database.financial_policy_repository import financial_policy_repository
        financial_policy = financial_policy_repository.get_policy()
        assert financial_policy["external_execution_enabled"], "Persistent external execution policy is disabled."
        assert 0 < financial_policy["remaining_usd"] <= MAX_ACCEPTANCE_SPEND_USD, (
            "Persistent remaining spend must be positive and no greater than the approved $10.50 acceptance cap."
        )
        provider_manager.authorize_execution(PROVIDER, paid_execution_authorized=True)
    assert asyncio.run(adapter.is_available())

    docker_path = os.getenv("NADS_WORKSPACE_DOCKER", "")
    image_id = RuntimeRegistry().resolve(language).image or ""
    assert Path(docker_path).is_absolute()
    assert len(image_id) == 71 and image_id.startswith("sha256:")

    engine = create_engine(f"sqlite:///{(tmp_path / 'acceptance.sqlite3').as_posix()}",
                           connect_args={"check_same_thread": False})
    # Only the job and development-session tables are used. They are isolated
    # under pytest's temporary directory; no application database is opened.
    from app.database.models.agent_job import AgentJob  # noqa: F401
    from app.database.models.development_session import DevelopmentSession  # noqa: F401
    Base.metadata.create_all(engine, tables=[Base.metadata.tables["agent_jobs"],
                                             Base.metadata.tables["development_sessions"]])
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    jobs = AgentJobRepository(sessions)
    session_repository = DevelopmentSessionRepository(sessions)
    service = WorkspaceService(tmp_path / "projects")
    brief = BRIEFS[language]
    workspace = service.create(f"Tiny Tasks {language} acceptance", brief)
    assert service._workspace_directory(workspace["workspace_id"]).resolve().is_relative_to(
        (tmp_path / "projects").resolve(),
    )

    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "development_session_repository", session_repository)
    monkeypatch.setattr(workspaces_api, "agent_job_repository", jobs)
    runner = WorkspaceTestRunner()
    monkeypatch.setattr(workspaces_api, "workspace_test_runner", runner)

    app = FastAPI()
    app.include_router(workspaces_api.router)
    headers = {"Authorization": "Bearer temporary-acceptance-key"}
    from app.main import hydrate_model_registry

    hydrate_model_registry()  # Read-only persisted inventory hydration.
    provider_models = _register_acceptance_inventory(adapter, PROVIDER, is_external)
    with TestClient(app) as client:
        planned = client.post(
            f"/api/v1/workspaces/{workspace['workspace_id']}/sessions/plan",
            headers=headers,
            json={"provider": PROVIDER, "model": selected_planning_model,
                  "objective": "Build and deliver the application described in the workspace brief.",
                  "auto_run": True, "max_attempts": 2, "max_output_tokens": 2600,
                  "paid_execution_authorized": is_external,
                  "budgets": {"provider_policy": "authorized_provider" if is_external else "local_only",
                              "execution_timeout_seconds": 900, "max_spend_usd": 10.5}},
        )
    assert planned.status_code == 201, planned.text
    session = planned.json()["session"]
    assert session["requirements"], "Planner did not derive requirements from the natural-language brief."
    assert planned.json()["planner"]["provider"] == PROVIDER
    assert 1 <= planned.json()["planner"]["validation_attempts"] <= 2
    assert all(task["execution"] is not None for task in session["tasks"]), session["tasks"]
    assert session["tasks"][0]["execution"]["language"] == language
    implementation_tasks = [task for task in session["tasks"]
                            if task["task_type"] in {"implementation", "file_generation"}]
    assert implementation_tasks
    produced_paths = {path.casefold() for task in implementation_tasks for path in task["target_paths"]}
    assert all(
        path.casefold() in produced_paths
        for task in session["tasks"] if task["task_type"] == "isolated_test"
        for path in task["target_paths"] if path.casefold().startswith("tests/")
    )
    assert any(task["task_type"] == "isolated_test" for task in session["tasks"])

    async def unload_local_models():
        results = []
        for model in provider_models:
            if not is_external:
                results.append(await provider_manager.unload_model(PROVIDER, model.name))
        if is_external:
            return
        assert all(result.get("result", {}).get("state") in {"unloaded", "not_resident"}
                   for result in results), results

    if not is_external:
        asyncio.run(unload_local_models())
    scheduler = DevelopmentTaskScheduler(
        session_repository, jobs, service, provider_manager, model_allocator, runner,
    )
    executor = DevelopmentTaskExecutor(service, provider_manager, runner, session_repository, dependency_manager)
    worker = AgentJobWorker(
        jobs, engine=object(), timeout_seconds=300,
        workspace_repair_handler=workspaces_api.run_queued_workspace_repair,
        development_session_repository=session_repository,
        development_scheduler=scheduler,
        workspace_task_handler=executor.execute,
    )
    interventions = []
    resource_retries = 0
    for _ in range(50):
        current = session_repository.get(session["session_id"])
        if current["status"] == "completed":
            break
        review_task = next((item for item in current["tasks"] if item["status"] == "review_required"), None)
        if review_task:
            proposals = (review_task.get("result") or {}).get("proposals", [])
            assert proposals, f"Review gate has no proposal IDs for {review_task['task_id']}"
            for proposal in proposals:
                service.apply_file_change_proposal(workspace["workspace_id"], proposal["proposal_id"])
                interventions.append({"type": "approval", "proposal_id": proposal["proposal_id"],
                                      "path": proposal["path"], "action": "approved_and_applied"})
            updated, completed_review = session_repository.complete_reviewed_task(
                session["session_id"], review_task["task_id"],
            )
            assert completed_review and updated
            continue

        scheduled = asyncio.run(scheduler.schedule_next())
        if not scheduled:
            # The scheduler persists resource admission blockers during this
            # call, so refresh before deciding this is an unexpected stall.
            current = session_repository.get(session["session_id"])
            blocked = next((item for item in current["tasks"] if item["status"] == "pending"
                            and "waiting for sufficient local RAM/VRAM" in str(item.get("error", ""))), None)
            if blocked is not None and resource_retries < 15:
                resource_retries += 1
                time.sleep(2)
                continue
            states = [(item["task_id"], item["status"], item.get("error")) for item in current["tasks"]]
            raise AssertionError(
                f"Persistent scheduler stalled after {resource_retries} resource retries before completion: {states}"
            )
        try:
            assert asyncio.run(worker.run_next()) is True
        finally:
            if not is_external:
                asyncio.run(unload_local_models())

    final_session = session_repository.get(session["session_id"])
    assert final_session["status"] == "completed", final_session
    assert all(item["status"] == "validated" for item in final_session["requirement_validation"])
    assert service.read_file(workspace["workspace_id"], "README.md")["content"].strip()

    # Delivery remains an explicit proposal/application gate after validation.
    monkeypatch.setattr(workspaces_api, "development_session_repository", session_repository)
    with TestClient(app) as client:
        delivery = client.post(
            f"/api/v1/workspaces/{workspace['workspace_id']}/sessions/{session['session_id']}/delivery-report",
            headers=headers,
        )
        assert delivery.status_code == 200, delivery.text
        delivery_proposal = delivery.json()["proposal"]
        applied = client.post(
            f"/api/v1/workspaces/{workspace['workspace_id']}/proposals/{delivery_proposal['proposal_id']}/apply",
            headers=headers,
        )
        assert applied.status_code == 200, applied.text
        interventions.append({"type": "approval", "proposal_id": delivery_proposal["proposal_id"],
                              "path": "NADS_DELIVERY_REPORT.md", "action": "approved_and_applied"})
        exported = client.get(f"/api/v1/workspaces/{workspace['workspace_id']}/export", headers=headers)
        assert exported.status_code == 200
    assert "NADS_DELIVERY_REPORT.md" in {item["path"] for item in service.list_files(workspace["workspace_id"])}
    failed_jobs = jobs.list_all(limit=100, offset=0, status="failed", workspace_id=workspace["workspace_id"])
    failed_model_jobs = [
        job for job in failed_jobs
        if isinstance(jobs.get_payload(job["job_id"]).get("allocation"), dict)
        and jobs.get_payload(job["job_id"])["allocation"].get("model_id")
    ]
    recovered_attempt_ids = {
        attempt.get("job_id")
        for task in final_session["tasks"]
        if task.get("status") == "completed"
        for attempt in task.get("model_attempt_history", [])
        if attempt.get("status") == "failed"
    }
    assert {job["job_id"] for job in failed_model_jobs} <= recovered_attempt_ids, failed_model_jobs
    assert all(task["status"] == "completed" for task in final_session["tasks"]), final_session["tasks"]
    record = {"language": language, "planner": planned.json()["planner"], "requirements": final_session["requirements"],
              "task_ids": [task["task_id"] for task in final_session["tasks"]],
              "validated_requirements": [item["requirement_id"] for item in final_session["requirement_validation"]],
              "interventions": interventions, "scheduler_resource_retries": resource_retries,
              "manual_development_assistance": []}
    (tmp_path / "acceptance-record.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    print("Acceptance record:", json.dumps(record, separators=(",", ":")))
    engine.dispose()
