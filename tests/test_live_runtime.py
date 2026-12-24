"""Opt-in local Ollama and Docker integration coverage.

Set NADS_RUN_LOCAL_INTEGRATION=1, NADS_WORKSPACE_DOCKER, and
NADS_WORKSPACE_TEST_IMAGE to run against explicitly configured local runtimes.
All SQLite and workspace data created here lives under pytest's temporary path.
"""

import asyncio
import json
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.agent_job_repository import AgentJobRepository
from app.database.collaboration_repository import CollaborationRepository
from app.database.connection import Base
from app.database.models.agent_job import AgentJob
from app.database.models.collaboration_run import CollaborationRun
from app.orchestration.agent_job_worker import AgentJobWorker
from app.orchestration.collaboration_engine import CollaborationEngine
from app.providers import provider_manager
from app.workspaces.repair import propose_tested_repair
from app.workspaces.service import WorkspaceService
from app.workspaces.test_runner import WorkspaceTestRunner


MODEL = "qwen3.5:9b"


@pytest.mark.skipif(
    os.getenv("NADS_RUN_LOCAL_INTEGRATION") != "1",
    reason="Requires explicitly configured local Ollama and Docker runtimes.",
)
def test_local_ollama_queue_project_generation_and_isolated_repair(monkeypatch, tmp_path):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "true")
    monkeypatch.setenv("NADS_OLLAMA_NUM_CTX", "2048")
    monkeypatch.setenv("NADS_API_KEY", "local-integration-test-key")
    assert asyncio.run(provider_manager.get_provider("ollama").is_available())

    # Exercise a durable claim/run/finish cycle on a disposable SQLite database.
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'jobs.sqlite3').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    assert AgentJob.__tablename__ in Base.metadata.tables
    assert CollaborationRun.__tablename__ in Base.metadata.tables
    jobs = AgentJobRepository(session_factory=sessions)
    runs = CollaborationRepository(session_factory=sessions, initializer=lambda: None)
    collaboration = CollaborationEngine(provider_manager, runs)
    worker = AgentJobWorker(jobs, collaboration, timeout_seconds=300)
    job = jobs.enqueue({
        "task": "Recommend a clear Python function name for integer addition.",
        "agents": [
            {"role": "API reviewer", "provider": "ollama", "model": MODEL},
            {"role": "test reviewer", "provider": "ollama", "model": MODEL},
        ],
        "synthesizer_provider": "ollama",
        "synthesizer_model": MODEL,
        "max_output_tokens": 64,
        "record_history": False,
        "decompose_task": False,
    })
    assert asyncio.run(worker.run_next()) is True
    completed_job = jobs.get(job["job_id"])
    assert completed_job["status"] == "completed"
    assert completed_job["run_id"] == job["job_id"]
    completed_run = runs.get(job["job_id"])
    assert completed_run["status"] == "completed"
    assert len(completed_run["results"]) == 2
    assert all(item["success"] and item["response"].strip() for item in completed_run["results"])
    assert completed_run["synthesis"]["success"]
    assert completed_run["synthesis"]["response"].strip()

    # Ask local Ollama for a real project draft. Publish it only to temp storage.
    service = WorkspaceService(tmp_path / "workspaces")
    import app.api.workspaces as workspaces_api

    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    headers = {"Authorization": "Bearer local-integration-test-key"}
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/workspaces/generate",
            headers=headers,
            json={
                "name": "Local Calculator",
                "description": (
                    "Create calculator.py with add(left, right), plus "
                    "tests/test_calculator.py using unittest to check "
                    "add(2, 3) equals 5."
                ),
                "provider": "ollama",
                "model": MODEL,
                "record_history": False,
            },
        )
    assert response.status_code == 201, response.text
    draft = response.json()
    workspace_id = draft["workspace"]["workspace_id"]
    proposal_paths = {item["path"] for item in draft["proposals"]}
    assert {"calculator.py", "tests/test_calculator.py"} <= proposal_paths
    for proposal in draft["proposals"]:
        service.apply_file_change_proposal(workspace_id, proposal["proposal_id"])

    # Run all generated source/tests and a known failing test only in Linux Docker.
    docker_path = os.getenv("NADS_WORKSPACE_DOCKER", "")
    image_id = os.getenv("NADS_WORKSPACE_TEST_IMAGE", "")
    assert Path(docker_path).is_absolute()
    assert image_id.startswith("sha256:")
    runner = WorkspaceTestRunner()
    docker_config = tmp_path / "docker-config"
    docker_config.mkdir()
    project_snapshot = runner.snapshot(
        service,
        workspace_id,
        ["calculator.py", "tests/test_calculator.py"],
    )
    with pytest.MonkeyPatch.context() as docker_environment:
        docker_environment.setenv("NADS_WORKSPACE_DOCKER", docker_path)
        docker_environment.setenv("NADS_WORKSPACE_TEST_IMAGE", image_id)
        result = asyncio.run(runner.run(project_snapshot, str(docker_config)))
    assert result["status"] == "passed", result

    service.write_file(
        workspace_id,
        "calculator.py",
        "def add(left, right):\n    return left - right\n",
        expected_sha256=service.read_file(workspace_id, "calculator.py")["sha256"],
    )
    repair_snapshot = runner.snapshot(
        service,
        workspace_id,
        ["calculator.py", "tests/test_calculator.py"],
    )
    report = asyncio.run(propose_tested_repair(
        runner=runner,
        service=service,
        providers=provider_manager,
        workspace_id=workspace_id,
        payload=repair_snapshot,
        config_directory=str(docker_config),
        path="calculator.py",
        paths_to_repair=["calculator.py"],
        provider="ollama",
        model=MODEL,
        max_attempts=2,
    ))
    assert report["status"] == "proposed", json.dumps(report)
    assert report["proposal"]["status"] == "proposed"
    assert service.read_file(workspace_id, "calculator.py")["content"].endswith(
        "return left - right\n"
    )
    engine.dispose()
