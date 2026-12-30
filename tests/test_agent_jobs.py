import asyncio
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

import app.api.agents as agents_api
import app.api.workspaces as workspaces_api
import app.main as main
from app.database.agent_job_repository import AgentJobRepository
from app.database.collaboration_repository import CollaborationRepository
from app.database.models.agent_job import AgentJob
from app.database.models.collaboration_run import CollaborationRun
from app.database.connection import upgrade_agent_job_schema, upgrade_development_session_schema
from app.database.development_session_repository import DevelopmentSessionRepository
from app.database.models.development_session import DevelopmentSession
from app.orchestration.agent_job_worker import AgentJobWorker
from app.orchestration.collaboration_engine import CollaborationEngine
from app.schemas.execution import ExecutionResult
from app.schemas.content import ArtifactReference, IOFormatContract
from app.schemas.model import ModelCapabilities, ModelMetadata, ModelRecord, ModelStatus
from app.workspaces.artifact_dispatch import ArtifactDispatchService
from app.workspaces.service import WorkspaceService
from app.security.api_key import principal_scope


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'jobs.db').as_posix()}")
    AgentJob.__table__.create(engine)
    CollaborationRun.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    yield sessionmaker(bind=engine)
    engine.dispose()


def test_job_priority_is_operator_gated_bounded_and_only_changes_queued_jobs(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "priority-admin")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "priority-reader")
    state = {"status": "queued", "priority": 1}
    calls = []

    class Repository:
        def owner_id(self, job_id):
            return None

        def set_priority(self, job_id, priority, owner_id):
            calls.append((job_id, priority, owner_id))
            if state["status"] != "queued":
                return False
            state["priority"] = priority
            return True

        def get(self, job_id):
            return {"job_id": job_id, **state}

    monkeypatch.setattr(agents_api, "agent_job_repository", Repository())
    app = FastAPI()
    app.include_router(agents_api.router)
    client = TestClient(app)
    admin = {"Authorization": "Bearer priority-admin"}
    reader = {"Authorization": "Bearer priority-reader"}

    changed = client.put("/api/v1/agents/jobs/job-private-17/priority?priority=7", headers=admin)
    assert changed.status_code == 200
    assert changed.json()["priority"] == 7
    assert calls[0][:2] == ("job-private-17", 7)
    assert calls[0][2].startswith("credential_")
    assert client.put("/api/v1/agents/jobs/job-private-17/priority?priority=10", headers=admin).status_code == 422
    assert client.put("/api/v1/agents/jobs/job-private-17/priority?priority=3", headers=reader).status_code == 403

    state["status"] = "running"
    blocked = client.put("/api/v1/agents/jobs/job-private-17/priority?priority=4", headers=admin)
    assert blocked.status_code == 409
    assert state["priority"] == 7


def test_agent_job_history_hides_ownerless_and_foreign_jobs_from_operators(sessions, monkeypatch):
    import hashlib

    monkeypatch.setenv("NADS_OPERATOR_API_KEY", "job-owner-operator")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "job-owner-reader")
    repository = AgentJobRepository(sessions)
    operator_owner = "credential_" + hashlib.sha256(b"job-owner-operator").hexdigest()
    foreign_owner = "credential_" + hashlib.sha256(b"foreign-job-owner").hexdigest()
    with principal_scope(operator_owner):
        owned = repository.enqueue({"task": "Owned work"})
    with principal_scope(foreign_owner):
        foreign = repository.enqueue({"task": "Foreign work"})
    with principal_scope(None):
        legacy = repository.enqueue({"task": "Legacy ownerless work"})
    monkeypatch.setattr(agents_api, "agent_job_repository", repository)
    app = FastAPI()
    app.include_router(agents_api.router)
    client = TestClient(app)
    operator = {"Authorization": "Bearer job-owner-operator"}
    reader = {"Authorization": "Bearer job-owner-reader"}

    listed = client.get("/api/v1/agents/jobs", headers=operator).json()["jobs"]
    assert [job["job_id"] for job in listed] == [owned["job_id"]]
    assert client.get(f"/api/v1/agents/jobs/{owned['job_id']}", headers=operator).status_code == 200
    assert client.get(f"/api/v1/agents/jobs/{foreign['job_id']}", headers=operator).status_code == 404
    assert client.get(f"/api/v1/agents/jobs/{legacy['job_id']}", headers=operator).status_code == 404
    assert client.get("/api/v1/agents/jobs", headers=reader).json()["jobs"] == []


def test_queue_claim_is_atomic_and_recovers_expired_jobs(sessions):
    repo = AgentJobRepository(sessions)
    first = repo.enqueue({"task": "First"})
    second = repo.enqueue({"task": "Second"})
    assert repo.cancel(second["job_id"])
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(lambda _: repo.claim_next(0), range(2)))
    assert claims.count(None) == 1
    first_claim = next(claim for claim in claims if claim is not None)
    assert first_claim[0] == first["job_id"]
    assert first_claim[1]["task"] == "First"
    assert len(first_claim[1]["_lease_id"]) == 32
    assert not repo.cancel(first["job_id"])
    repo.recover_expired()
    repo.finish(first["job_id"], "completed")
    assert repo.get(first["job_id"])["status"] == "interrupted"
    assert repo.get(second["job_id"])["status"] == "cancelled"
    assert repo.claim_next(60) is None


def test_artifact_job_recovers_across_database_reopen_without_replaying_completed_stage(tmp_path):
    database_path = tmp_path / "restart-recovery.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    AgentJob.__table__.create(engine)
    first_sessions = sessionmaker(bind=engine)
    first_repo = AgentJobRepository(first_sessions)
    payload = {
        "job_type": "artifact_pipeline", "budget_scope_id": "restart-project",
        "paid_execution_authorized": True,
        "stages": [
            {"role": "root", "provider": "unavailable-example", "model_id": "synthetic:root"},
            {"role": "dependent", "provider": "unavailable-example", "model_id": "synthetic:next",
             "depends_on": [0]},
        ],
    }
    with principal_scope("credential_restart_owner"):
        job = first_repo.enqueue(payload)
    assert first_repo.set_priority(job["job_id"], 8, "credential_restart_owner")
    first_claim = first_repo.claim_next(0)
    stale_lease = first_claim[1]["_lease_id"]
    completed = {
        "index": 0, "provider": "unavailable-example", "model_id": "synthetic:root", "success": True,
        "output": {"parts": [{"content_kind": "structured_data", "format": "application/json",
            "media_type": "application/json", "artifact": {
                "artifact_id": "artifact:restart-root", "sha256": "c" * 64, "byte_length": 4,
                "media_type": "application/json", "format": "application/json",
            }}]},
    }
    assert first_repo.checkpoint_pipeline_stage(job["job_id"], stale_lease, completed)
    engine.dispose()

    reopened_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    reopened_sessions = sessionmaker(bind=reopened_engine)
    recovered = AgentJobRepository(reopened_sessions)
    expired = recovered.recover_expired()
    assert [item[0] for item in expired] == [job["job_id"]]
    interrupted = recovered.get(job["job_id"])
    assert interrupted["status"] == "interrupted"
    assert interrupted["priority"] == 8
    assert recovered.owner_id(job["job_id"]) == "credential_restart_owner"
    assert interrupted["pipeline_stages"][0]["state"] == "completed"
    assert recovered.resume(job["job_id"], paid_execution_authorized=False)
    resumed_claim = recovered.claim_next(600)
    assert resumed_claim[0] == job["job_id"]
    assert resumed_claim[1]["_lease_id"] != stale_lease
    assert resumed_claim[1]["paid_execution_authorized"] is False
    assert resumed_claim[1]["completed_stages"] == [completed]
    assert not recovered.checkpoint_pipeline_stage(job["job_id"], stale_lease, {**completed, "index": 1})
    recovered.finish(job["job_id"], "completed", lease_id=stale_lease)
    assert recovered.get(job["job_id"])["status"] == "running"
    recovered.finish(job["job_id"], "completed", lease_id=resumed_claim[1]["_lease_id"])
    assert recovered.get(job["job_id"])["status"] == "completed"
    reopened_engine.dispose()


def test_worker_restart_recovery_interrupts_linked_development_task_without_reclaiming_job(tmp_path):
    database_path = tmp_path / "session-job-restart.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    AgentJob.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    first_jobs = AgentJobRepository(sessions)
    first_sessions = DevelopmentSessionRepository(sessions)
    project = first_sessions.create(
        "workspace-restart", "Persist a task through worker restart.",
        ["The interrupted task remains visible for operator recovery."],
        [{"task_id": "implement", "title": "Implement and validate", "depends_on": []}],
        owner_id="credential_restart_owner",
    )
    job = first_jobs.enqueue({
        "job_type": "workspace_development_task",
        "session_id": project["session_id"],
        "session_task_id": "implement",
        "task_type": "implementation",
        "budget_user_id": "credential_restart_owner",
    })
    assert first_sessions.queue_task(project["session_id"], "implement", job["job_id"])
    assert first_sessions.start_task(project["session_id"], "implement", job["job_id"])
    claimed = first_jobs.claim_next(0)
    assert claimed and claimed[0] == job["job_id"]
    engine.dispose()

    reopened_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    reopened_sessions = sessionmaker(bind=reopened_engine, expire_on_commit=False)
    reopened_jobs = AgentJobRepository(reopened_sessions)
    reopened_project_sessions = DevelopmentSessionRepository(reopened_sessions)
    worker = AgentJobWorker(
        reopened_jobs, engine=object(), development_session_repository=reopened_project_sessions,
    )
    assert asyncio.run(worker.run_next()) is False
    assert reopened_jobs.get(job["job_id"])["status"] == "interrupted"
    recovered_project = reopened_project_sessions.get(project["session_id"])
    assert recovered_project["status"] == "interrupted"
    assert recovered_project["current_job_id"] is None
    assert recovered_project["tasks"][0]["status"] == "interrupted"
    assert reopened_jobs.claim_next(60) is None
    reopened_engine.dispose()


def test_agent_job_listing_filters_workspace_and_unscoped_workflows(sessions):
    repo = AgentJobRepository(sessions)
    alpha = repo.enqueue({"task": "Alpha project", "workspace_id": "workspace-alpha"})
    repo.enqueue({"task": "Beta project", "workspace_id": "workspace-beta"})
    general = repo.enqueue({"task": "General collaboration"})

    assert [job["job_id"] for job in repo.list_all(20, 0, None, workspace_id="workspace-alpha")] == [alpha["job_id"]]
    assert [job["job_id"] for job in repo.list_all(20, 0, None, unscoped=True)] == [general["job_id"]]
    assert repo.list_all(20, 0, None)[0]["workspace_id"] is None


def test_artifact_pipeline_checkpoints_are_durable_ordered_and_resume_bounded(sessions):
    repo = AgentJobRepository(sessions)
    job = repo.enqueue({
        "job_type": "artifact_pipeline", "paid_execution_authorized": True,
        "stages": [
            {"model_id": "private:a", "provider": "private"},
            {"model_id": "private:b", "provider": "private"},
        ],
    })
    claimed = repo.claim_next(600)
    assert claimed[0] == job["job_id"]
    old_lease_id = claimed[1]["_lease_id"]
    first = {
        "index": 0, "provider": "private", "model_id": "private:a", "success": True,
        "output": {"parts": [{"content_kind": "structured_data", "format": "application/json",
                               "media_type": "application/json", "artifact": {
                                   "artifact_id": "artifact:opaque", "sha256": "a" * 64,
                                   "byte_length": 4, "media_type": "application/json",
                                   "format": "application/json", "provenance": {},
                               }}]},
    }
    assert repo.checkpoint_pipeline_stage(job["job_id"], old_lease_id, first)
    assert repo.checkpoint_pipeline_stage(job["job_id"], old_lease_id, first)
    assert not repo.checkpoint_pipeline_stage(job["job_id"], old_lease_id, {**first, "index": 1})
    assert repo.get(job["job_id"])["pipeline_stages"][0]["state"] == "completed"
    assert repo.get(job["job_id"])["pipeline_stages"][1]["state"] == "running"
    repo.finish(job["job_id"], "interrupted", "simulated restart")

    assert repo.resume(job["job_id"], paid_execution_authorized=False)
    payload = repo.get_payload(job["job_id"])
    assert payload["completed_stages"] == [first]
    assert payload["paid_execution_authorized"] is False
    assert payload["resume_count"] == 1
    next_claim = repo.claim_next(600)
    assert next_claim[0] == job["job_id"]
    assert next_claim[1]["_lease_id"] != old_lease_id
    assert not repo.checkpoint_pipeline_stage(job["job_id"], old_lease_id, first)
    repo.finish(job["job_id"], "completed", lease_id=old_lease_id)
    assert repo.get(job["job_id"])["status"] == "running"
    repo.finish(job["job_id"], "interrupted", "second interruption")
    assert repo.resume(job["job_id"], paid_execution_authorized=False)
    repo.claim_next(600)
    repo.finish(job["job_id"], "interrupted", "retry boundary")
    assert not repo.resume(job["job_id"], paid_execution_authorized=False)


def test_artifact_dag_checkpoints_allow_independent_ready_stages_and_block_join_until_ready(sessions):
    repo = AgentJobRepository(sessions)
    job = repo.enqueue({
        "job_type": "artifact_pipeline",
        "stages": [
            {"provider": "p", "model_id": "m0", "depends_on": []},
            {"provider": "p", "model_id": "m1", "depends_on": [0]},
            {"provider": "p", "model_id": "m2", "depends_on": [0]},
            {"provider": "p", "model_id": "m3", "depends_on": [1, 2]},
        ],
    })
    claim = repo.claim_next(600)

    def checkpoint(index):
        return {
            "index": index, "provider": "p", "model_id": f"m{index}", "success": True,
            "output": {"parts": [{"content_kind": "structured_data", "format": "application/json",
                "media_type": "application/json", "artifact": {
                    "artifact_id": f"artifact:{index}", "sha256": "a" * 64,
                    "byte_length": 4, "media_type": "application/json", "format": "application/json",
                }}]},
        }

    lease = claim[1]["_lease_id"]
    assert repo.checkpoint_pipeline_stage(job["job_id"], lease, checkpoint(0))
    assert not repo.checkpoint_pipeline_stage(job["job_id"], lease, checkpoint(3))
    assert repo.checkpoint_pipeline_stage(job["job_id"], lease, checkpoint(2))
    assert repo.checkpoint_pipeline_stage(job["job_id"], lease, checkpoint(1))
    assert repo.checkpoint_pipeline_stage(job["job_id"], lease, checkpoint(3))
    payload = repo.get_payload(job["job_id"])
    assert [stage["index"] for stage in payload["completed_stages"]] == [0, 1, 2, 3]
    summary = repo.get(job["job_id"])
    assert summary["pipeline_stages"][3]["depends_on"] == [1, 2]


def test_failed_artifact_dag_allows_audited_unfinished_reassignment_and_bounded_resume(sessions):
    repo = AgentJobRepository(sessions)
    job = repo.enqueue({
        "job_type": "artifact_pipeline",
        "stages": [
            {"provider": "p", "model_id": "m0", "depends_on": []},
            {"provider": "p", "model_id": "m1", "depends_on": [0]},
            {"provider": "p", "model_id": "m2", "depends_on": [0]},
            {"provider": "p", "model_id": "m3", "depends_on": [1, 2]},
        ],
    })
    claim = repo.claim_next(600)
    first = {
        "index": 0, "provider": "p", "model_id": "m0", "success": True,
        "output": {"parts": [{"content_kind": "structured_data", "format": "application/json",
            "media_type": "application/json", "artifact": {"artifact_id": "artifact:zero",
                "sha256": "b" * 64, "byte_length": 1, "media_type": "application/json",
                "format": "application/json"}}]},
    }
    assert repo.checkpoint_pipeline_stage(job["job_id"], claim[1]["_lease_id"], first)
    repo.finish(job["job_id"], "failed", "synthetic branch failure", lease_id=claim[1]["_lease_id"])
    assert not repo.reassign_pipeline_stages(job["job_id"], [{
        "stage_index": 0, "provider": "p2", "model_id": "replacement-root",
    }])
    assert repo.reassign_pipeline_stages(job["job_id"], [{
        "stage_index": 1, "provider": "p2", "model_id": "replacement-branch",
    }])
    assert repo.resume(job["job_id"], paid_execution_authorized=False)
    payload = repo.get_payload(job["job_id"])
    assert payload["stages"][1]["model_id"] == "replacement-branch"
    assert payload["completed_stages"] == [first]
    assert payload["resume_count"] == 1
    assert payload["paid_execution_authorized"] is False


def test_pipeline_reassignment_is_audited_and_completed_stages_are_immutable(sessions):
    repo = AgentJobRepository(sessions)
    job = repo.enqueue({
        "job_type": "artifact_pipeline",
        "stages": [
            {"model_id": "private:a", "provider": "private"},
            {"model_id": "private:b", "provider": "private"},
        ],
    })
    claim = repo.claim_next(600)
    first = {
        "index": 0, "provider": "private", "model_id": "private:a", "success": True,
        "output": {"parts": []},
    }
    assert repo.checkpoint_pipeline_stage(job["job_id"], claim[1]["_lease_id"], first)
    repo.finish(job["job_id"], "interrupted", "operator pause", lease_id=claim[1]["_lease_id"])

    with principal_scope("credential_test_operator"):
        assert repo.reassign_pipeline_stages(job["job_id"], [{
            "stage_index": 1, "provider": "private-next", "model_id": "private:c",
        }])
    payload = repo.get_payload(job["job_id"])
    assert payload["stages"][0]["model_id"] == "private:a"
    assert payload["stages"][1]["model_id"] == "private:c"
    assert payload["pipeline_reassignment_history"][-1]["actor_id"] == "credential_test_operator"
    assert not repo.reassign_pipeline_stages(job["job_id"], [{
        "stage_index": 0, "provider": "private-next", "model_id": "private:d",
    }])
    assert not repo.reassign_pipeline_stages(job["job_id"], [
        {"stage_index": 1, "provider": "private-next", "model_id": "private:e"},
        {"stage_index": 1, "provider": "private-next", "model_id": "private:f"},
    ])


def test_pipeline_stage_reassignment_api_is_operator_only_and_model_agnostic(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "pipeline-admin-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "pipeline-reader-key")
    model = ModelRecord(
        model_id="future-provider:custom-r47", name="Custom R47",
        provider="future-provider", provider_type="custom", status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(), metadata=ModelMetadata(),
    )

    class FakeJobs:
        def get(self, job_id):
            return {"job_id": job_id, "job_type": "artifact_pipeline", "status": "interrupted"}

        def get_payload(self, job_id):
            return {"stages": [
                {"provider": "existing", "model_id": "done-model"},
                {"provider": "existing", "model_id": "pending-model"},
            ], "completed_stages": [{"index": 0}]}

        def reassign_pipeline_stages(self, job_id, assignments):
            self.job_id = job_id
            self.assignments = assignments
            return True

    jobs = FakeJobs()
    monkeypatch.setattr(agents_api, "agent_job_repository", jobs)
    monkeypatch.setattr(
        agents_api, "model_repository",
        type("FakeModelRepository", (), {
            "get": lambda self, model_id: model.model_dump(mode="json") if model_id == model.model_id else None,
        })(),
    )
    monkeypatch.setattr(agents_api.provider_manager, "get_provider", lambda provider: object())
    test_app = FastAPI()
    test_app.include_router(agents_api.router)
    client = TestClient(test_app)
    path = "/api/v1/agents/jobs/pipeline-job/pipeline-stages"
    payload = {"stages": [{"stage_index": 1, "model_id": model.model_id}]}

    denied = client.put(path, headers={"Authorization": "Bearer pipeline-reader-key"}, json=payload)
    assert denied.status_code == 403
    response = client.put(path, headers={"Authorization": "Bearer pipeline-admin-key"}, json=payload)

    assert response.status_code == 200, response.text
    assert jobs.assignments == [{
        "stage_index": 1, "provider": "future-provider", "model_id": "future-provider:custom-r47",
    }]


def test_agent_worker_dispatches_persistent_artifact_pipeline_handler(sessions):
    repo = AgentJobRepository(sessions)
    job = repo.enqueue({"job_type": "artifact_pipeline", "stages": [{"model_id": "model-x"}]})
    observed = []

    async def pipeline_handler(payload):
        observed.append(payload)
        return {"success": True, "workspace_id": "workspace-a", "stages": []}

    worker = AgentJobWorker(
        repo, CollaborationEngine(agents_api.provider_manager, CollaborationRepository(sessions)),
        artifact_pipeline_handler=pipeline_handler,
    )
    assert asyncio.run(worker.run_next()) is True
    assert repo.get(job["job_id"])["status"] == "completed"
    assert observed[0]["job_id"] == job["job_id"]
    assert repo.get(job["job_id"])["result"]["workspace_id"] == "workspace-a"


def test_agent_job_result_column_migration_preserves_queued_rows(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'old-jobs.db').as_posix()}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE agent_jobs (job_id VARCHAR(32) PRIMARY KEY, status VARCHAR(20) NOT NULL, "
            "payload JSON NOT NULL, created_at VARCHAR(40) NOT NULL, started_at VARCHAR(40), "
            "finished_at VARCHAR(40), expires_at VARCHAR(40), run_id VARCHAR(32), error VARCHAR(250))"
        )
        connection.exec_driver_sql(
            "INSERT INTO agent_jobs (job_id, status, payload, created_at) "
            "VALUES ('existing-job', 'queued', '{\"task\":\"preserved\"}', '2026-12-23T00:00:00+00:00')"
        )
    upgrade_agent_job_schema(engine)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM agent_jobs")) == 1
        assert connection.scalar(text("SELECT result FROM agent_jobs WHERE job_id='existing-job'")) is None
    columns = {column["name"] for column in inspect(engine).get_columns("agent_jobs")}
    assert "result" in columns
    assert "lease_id" in columns
    engine.dispose()


def test_development_session_owner_migration_preserves_existing_session(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'old-sessions.db').as_posix()}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE development_sessions (session_id VARCHAR(32) PRIMARY KEY, "
            "workspace_id VARCHAR(32) NOT NULL, objective TEXT NOT NULL, requirements JSON NOT NULL, "
            "tasks JSON NOT NULL, status VARCHAR(20) NOT NULL, current_job_id VARCHAR(32), "
            "logs JSON NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL, "
            "completed_at VARCHAR(40), error VARCHAR(250))"
        )
        connection.exec_driver_sql(
            "INSERT INTO development_sessions VALUES "
            "('old-session', 'workspace-a', 'Keep this session', '[]', '[]', 'active', NULL, '[]', "
            "'2026-12-24', '2026-12-24', NULL, NULL)"
        )
    upgrade_development_session_schema(engine)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT objective FROM development_sessions")) == "Keep this session"
        assert connection.scalar(text("SELECT owner_id FROM development_sessions")) is None
        assert connection.scalar(text("SELECT project_id FROM development_sessions")) is None
    engine.dispose()


def test_agent_jobs_persist_only_opaque_principal_identity(sessions):
    repository = AgentJobRepository(sessions)
    principal_id = "credential_" + "d" * 64
    with principal_scope(principal_id):
        job = repository.enqueue({"task": "Bounded work"})
    assert repository.get_payload(job["job_id"])["budget_user_id"] == principal_id


def test_queued_api_job_runs_through_collaboration_engine(sessions, monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "test-viewer")
    jobs = AgentJobRepository(sessions)
    runs = CollaborationRepository(sessions, initializer=lambda: None)
    monkeypatch.setattr(agents_api, "agent_job_repository", jobs)
    monkeypatch.setattr(agents_api, "collaboration_repository", runs)
    recommendation_calls = []

    class Recommender:
        def select(self, **kwargs):
            recommendation_calls.append(kwargs)
            roles = kwargs.get("roles") or ["designer", "reviewer"]
            return {
                "status": "selected",
                "agents": [
                    {"role": roles[0], "provider": "private-provider-a", "model": "unseen-model-a"},
                    {"role": roles[1], "provider": "private-provider-b", "model": "unseen-model-b"},
                ],
                "rejected_models": [],
            }

    monkeypatch.setattr(agents_api, "agent_selector", Recommender())
    class LocalProviderStub:
        provider_name = "ollama"
        execution_scope = "local"

    monkeypatch.setattr(agents_api.provider_manager, "get_provider", lambda name: LocalProviderStub())
    calls = []

    async def generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            provider=kwargs["provider_name"],
            model_id=kwargs["model"],
            response="Mock result.",
        )

    monkeypatch.setattr(agents_api.provider_manager, "generate", generate)
    app = FastAPI()
    app.include_router(agents_api.router)
    client = TestClient(app)
    admin = {"Authorization": "Bearer test-admin"}
    viewer = {"Authorization": "Bearer test-viewer"}
    task = "Plan a local notes application"
    recommendation = client.post(
        "/api/v1/agents/recommend",
        headers=admin,
        json={"task": task, "agent_count": 2, "agent_roles": ["designer", "reviewer"]},
    )
    assert recommendation.status_code == 200
    assert recommendation.json()["confirmation_required"] is True
    assert recommendation.json()["provider_calls_made"] == 0
    assert calls == []
    payload = {
        "task": task,
        "agents": recommendation.json()["agents"],
        "task_dependencies": {"reviewer": ["designer"]},
        "record_history": False,
    }
    invalid_graph = {
        **payload,
        "task_dependencies": {"designer": ["reviewer"], "reviewer": ["designer"]},
    }
    assert client.post("/api/v1/agents/jobs", json=invalid_graph, headers=admin).status_code == 422
    assert client.post("/api/v1/agents/jobs", json=payload, headers=viewer).status_code == 403
    submitted = client.post("/api/v1/agents/jobs", json=payload, headers=admin)
    assert submitted.status_code == 202
    job_id = submitted.json()["job_id"]
    assert submitted.json()["task_dependencies"] == {
        "designer": [], "reviewer": ["designer"],
    }
    assert calls == []
    assert jobs.get_payload(job_id)["budget_user_id"].startswith("credential_")
    assert client.post(f"/api/v1/agents/jobs/{job_id}/cancel", headers=viewer).status_code == 403
    assert client.get("/api/v1/agents/jobs?status=queued", headers=viewer).json()["count"] == 0
    assert client.get("/api/v1/agents/jobs?status=queued", headers=admin).json()["count"] == 1
    assert client.get("/api/v1/agents/jobs?unscoped=true", headers=viewer).json()["count"] == 0
    assert client.get("/api/v1/agents/jobs?workspace_id=workspace-missing", headers=viewer).json()["count"] == 0
    assert client.get(
        "/api/v1/agents/jobs?workspace_id=workspace-missing&unscoped=true", headers=viewer,
    ).status_code == 422
    assert client.post(f"/api/v1/agents/jobs/{job_id}/pause", headers=viewer).status_code == 403
    assert client.post(f"/api/v1/agents/jobs/{job_id}/pause", headers=admin).json()["status"] == "paused"
    reassigned = client.put(
        f"/api/v1/agents/jobs/{job_id}/assignments",
        headers=admin,
        json={"agents": [
            {"role": "designer", "provider": "private-provider-c", "model": "custom-trained-r7"},
            {"role": "reviewer", "provider": "private-provider-d", "model": "custom-trained-r8"},
        ]},
    )
    assert reassigned.status_code == 200
    assert [agent["model"] for agent in reassigned.json()["agents"]] == ["custom-trained-r7", "custom-trained-r8"]
    assert len(reassigned.json()["reassignment_history"]) == 1
    assert client.post(f"/api/v1/agents/jobs/{job_id}/resume", headers=admin).json()["status"] == "queued"

    engine = CollaborationEngine(agents_api.provider_manager, runs)
    worker = AgentJobWorker(AgentJobRepository(sessions), engine)
    assert asyncio.run(worker.run_next()) is True
    assert asyncio.run(worker.run_next()) is False
    assert len(calls) == 3
    assert {call["model"] for call in calls} == {"custom-trained-r7", "custom-trained-r8", "unseen-model-a"}
    assert {call["provider_name"] for call in calls} == {
        "private-provider-a", "private-provider-c", "private-provider-d",
    }
    reviewer_call = next(call for call in calls if call["provider_name"] == "private-provider-d")
    assert "Dependency handover" in reviewer_call["prompt"]
    assert all(call["record_history"] is False for call in calls)
    assert client.get(f"/api/v1/agents/jobs/{job_id}", headers=viewer).status_code == 404
    job = client.get(f"/api/v1/agents/jobs/{job_id}", headers=admin).json()
    assert job["status"] == "completed"
    assert job["run_id"] == job_id
    assert job["result"]["status"] == "completed"
    assert client.get(f"/api/v1/agents/collaborations/{job_id}", headers=viewer).status_code == 404
    assert client.get("/api/v1/agents/collaborations", headers=viewer).json()["count"] == 0
    run = client.get(f"/api/v1/agents/collaborations/{job_id}", headers=admin)
    assert run.json()["status"] == "completed"
    assert {item["provider"] for item in run.json()["results"]} == {
        "private-provider-c", "private-provider-d",
    }
    assert all(item["success"] and item["response"] == "Mock result." for item in run.json()["results"])
    assert run.json()["synthesis"]["response"] == "Mock result."
    assert client.post(f"/api/v1/agents/jobs/{job_id}/cancel", headers=admin).status_code == 409


def test_persistent_artifact_dag_runs_from_operator_queue_through_join_and_delivery(sessions, monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "artifact-dag-admin")
    workspace_id = "f" * 32
    jobs = AgentJobRepository(sessions)
    raw = b'{"objective":"branch and join"}'

    class Artifacts:
        def __init__(self):
            self.items = {}
            self.sequence = 0

        def create(self, requested_workspace, content, media_type, format_name, provenance):
            import hashlib
            self.sequence += 1
            reference = ArtifactReference(
                artifact_id=f"artifact:dag-{self.sequence}",
                sha256=hashlib.sha256(content).hexdigest(), byte_length=len(content),
                media_type=media_type, format=format_name,
            )
            self.items[reference.artifact_id] = {
                "content": content, "sha256": reference.sha256,
                "byte_length": reference.byte_length, "media_type": media_type,
                "format": format_name,
            }
            return reference

        def get(self, requested_workspace, artifact_id):
            return self.items.get(artifact_id) if requested_workspace == workspace_id else None

    artifacts = Artifacts()
    input_ref = artifacts.create(workspace_id, raw, "application/json", "application/json", {})
    model_ids = ["synthetic:root-r31", "synthetic:fragile-r32", "synthetic:branch-r33",
                 "synthetic:replacement-r34", "synthetic:join-r35"]
    provider_names = ["synthetic-planning", "synthetic-mapping", "synthetic-routing",
                      "synthetic-mapping", "synthetic-verification"]
    capability_names = ["workflow_planning", "map_projection", "route_construction",
                        "map_projection", "independent_result_verification"]
    models = {model_id: ModelRecord(
        model_id=model_id, name=model_id, provider=provider_names[index],
        provider_type="custom", status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(**{capability_names[index]: True}),
        capability_evidence={capability_names[index]: "verified"}, metadata=ModelMetadata(
            input_contracts=[IOFormatContract(
                format="application/json", media_type="application/json",
                supports_artifact_reference=True,
            )],
            output_contracts=[IOFormatContract(
                format="application/json", media_type="application/json",
                schema_definition={
                    "type": "object", "required": ["delivered"],
                    "properties": {"delivered": {"type": "boolean"}},
                },
            )],
        ),
    ) for index, model_id in enumerate(model_ids)}

    class Workspaces:
        def get(self, requested):
            assert requested == workspace_id
            return {"workspace_id": requested}

    class Models:
        def get(self, model_id):
            return models[model_id].model_dump(mode="json") if model_id in models else None

    class LocalProviders:
        def __init__(self):
            self.calls = []
            self.fail_once = True
            self.authorizations = []

        def authorize_execution(self, provider, paid_execution_authorized):
            self.authorizations.append((provider, paid_execution_authorized))
            assert provider in set(provider_names)
            assert paid_execution_authorized is False

        def get_provider(self, provider):
            return object() if provider in set(provider_names) else None

        async def generate(self, **kwargs):
            self.calls.append(kwargs)
            if kwargs["model"] == "synthetic:fragile-r32" and self.fail_once:
                self.fail_once = False
                raise RuntimeError("synthetic branch failure")
            return ExecutionResult(
                provider=kwargs["provider_name"], model_id=kwargs["model"],
                response='{"delivered":true}',
            )

    providers = LocalProviders()
    monkeypatch.setattr(workspaces_api, "workspace_service", Workspaces())
    monkeypatch.setattr(workspaces_api, "model_repository", Models())
    monkeypatch.setattr(workspaces_api, "artifact_repository", artifacts)
    monkeypatch.setattr(workspaces_api, "agent_job_repository", jobs)
    monkeypatch.setattr(workspaces_api, "provider_manager", providers)
    monkeypatch.setattr(workspaces_api, "artifact_dispatch_service", ArtifactDispatchService(artifacts, providers))
    monkeypatch.setattr(agents_api, "model_repository", Models())
    monkeypatch.setattr(agents_api, "agent_job_repository", jobs)
    monkeypatch.setattr(agents_api, "provider_manager", providers)

    app = FastAPI()
    app.include_router(workspaces_api.router)
    app.include_router(agents_api.router)
    client = TestClient(app)
    queued = client.post(
        f"/api/v1/workspaces/{workspace_id}/artifacts/dispatch-pipeline/jobs",
        headers={"Authorization": "Bearer artifact-dag-admin"},
        json={
            "input": {"parts": [{
                "content_kind": "structured_data", "format": "application/json",
                "artifact": input_ref.model_dump(mode="json"),
            }]},
            "stages": [
                {"model_id": model_ids[0], "output_format": "application/json", "depends_on": []},
                {"model_id": model_ids[1], "output_format": "application/json", "depends_on": [0]},
                {"model_id": model_ids[2], "output_format": "application/json", "depends_on": [0]},
                {"model_id": model_ids[4], "output_format": "application/json", "depends_on": [1, 2]},
            ],
            "data_sharing_authorized": True,
        },
    )
    assert queued.status_code == 202
    job_id = queued.json()["job_id"]
    worker = AgentJobWorker(
        jobs, engine=None, artifact_pipeline_handler=workspaces_api.run_queued_artifact_pipeline,
    )
    monkeypatch.setattr(agents_api, "agent_job_worker", worker)
    assert asyncio.run(worker.run_next()) is True

    job = jobs.get(job_id)
    assert job["status"] == "failed"
    assert [stage["state"] for stage in job["pipeline_stages"]] == [
        "completed", "failed", "waiting", "waiting",
    ]
    reassigned = client.put(
        f"/api/v1/agents/jobs/{job_id}/pipeline-stages",
        headers={"Authorization": "Bearer artifact-dag-admin"},
        json={"stages": [{"stage_index": 1, "model_id": model_ids[3]}]},
    )
    assert reassigned.status_code == 200
    resumed = client.post(
        f"/api/v1/agents/jobs/{job_id}/resume",
        headers={"Authorization": "Bearer artifact-dag-admin"},
        json={"paid_execution_authorized": False},
    )
    assert resumed.status_code == 200 and resumed.json()["status"] == "queued"
    assert asyncio.run(worker.run_next()) is True
    job = jobs.get(job_id)
    assert job["status"] == "completed"
    assert job["completed_stages"] == 4
    assert [stage["state"] for stage in job["pipeline_stages"]] == ["completed"] * 4
    assert [stage["depends_on"] for stage in job["pipeline_stages"]] == [[], [0], [0], [1, 2]]
    assert len(providers.calls) == 5
    assert [call["model"] for call in providers.calls].count(model_ids[0]) == 1
    assert model_ids[3] in [call["model"] for call in providers.calls]
    assert {call["provider_name"] for call in providers.calls} == set(provider_names)
    assert models[model_ids[0]].capability_evidence == {"workflow_planning": "verified"}
    assert models[model_ids[4]].capability_evidence == {"independent_result_verification": "verified"}
    assert jobs.get_payload(job_id)["resume_count"] == 1
    assert len(jobs.get_payload(job_id)["pipeline_reassignment_history"]) == 1
    assert providers.authorizations and all(not paid for _, paid in providers.authorizations)
    assert providers.calls[-1]["prompt"].count("structured_data input (application/json):") == 2
    assert job["result"]["output"]["parts"][0]["artifact"]["format"] == "application/json"


def test_running_agent_job_can_be_paused_and_resumed_without_losing_payload(sessions):
    repo = AgentJobRepository(sessions)
    job = repo.enqueue({
        "task": "Synthetic long-running work",
        "agents": [],
        "job_type": "collaboration",
    })
    started = asyncio.Event()

    class BlockingEngine:
        async def run(self, **kwargs):
            started.set()
            await asyncio.Event().wait()

    worker = AgentJobWorker(repo, BlockingEngine())

    async def exercise():
        running = asyncio.create_task(worker.run_next())
        await started.wait()
        assert await worker.control_running_job(job["job_id"], "pause")
        assert await running is True

    asyncio.run(exercise())
    paused = repo.get(job["job_id"])
    assert paused["status"] == "interrupted"
    assert repo.resume(job["job_id"]) is True
    assert repo.get(job["job_id"])["status"] == "queued"
    assert repo.active_payloads()[0]["task"] == "Synthetic long-running work"


def test_agent_job_pause_and_resume_are_persistent_repository_transitions(sessions):
    repo = AgentJobRepository(sessions)
    job = repo.enqueue({"task": "Queued work", "job_type": "collaboration"})
    assert repo.pause(job["job_id"]) is True
    assert repo.get(job["job_id"])["status"] == "paused"
    assert repo.resume(job["job_id"]) is True
    assert repo.claim_next(60)[0] == job["job_id"]


def test_resuming_external_job_requires_fresh_paid_authorization(sessions, monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    jobs = AgentJobRepository(sessions)
    job = jobs.enqueue({
        "job_type": "collaboration",
        "task": "External workflow",
        "agents": [{"provider": "custom-remote", "model": "private-model"}],
        "synthesizer_provider": "custom-remote",
        "synthesizer_model": "private-model",
        "paid_execution_authorized": True,
    })
    assert jobs.pause(job["job_id"])
    approvals = []

    def authorize(provider, approved):
        approvals.append((provider, approved))
        if not approved:
            raise agents_api.ProviderExecutionNotAuthorized("fresh authorization required")

    monkeypatch.setattr(agents_api, "agent_job_repository", jobs)
    monkeypatch.setattr(agents_api.provider_manager, "authorize_execution", authorize)
    app = FastAPI()
    app.include_router(agents_api.router)
    client = TestClient(app)
    admin = {"Authorization": "Bearer test-admin"}

    denied = client.post(f"/api/v1/agents/jobs/{job['job_id']}/resume", headers=admin)
    assert denied.status_code == 403
    assert jobs.get(job["job_id"])["status"] == "paused"
    resumed = client.post(
        f"/api/v1/agents/jobs/{job['job_id']}/resume", headers=admin,
        json={"paid_execution_authorized": True},
    )
    assert resumed.status_code == 200
    assert jobs.get_payload(job["job_id"])["paid_execution_authorized"] is True
    assert approvals == [("custom-remote", False), ("custom-remote", True)]


def test_main_lifespan_processes_job_with_offline_dependencies(sessions, monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    jobs = AgentJobRepository(sessions)
    runs = CollaborationRepository(sessions, initializer=lambda: None)
    events = []

    async def start():
        events.append("scheduler started")

    async def stop():
        events.append("scheduler stopped")

    async def generate(**kwargs):
        return ExecutionResult(
            provider=kwargs["provider_name"], model_id=kwargs["model"], response="Mock result",
        )

    job = jobs.enqueue({
        "task": "Design a note taking app",
        "agents": [
            {"role": "planner", "provider": "ollama", "model": "test"},
            {"role": "reviewer", "provider": "ollama", "model": "test"},
        ],
        "synthesizer_provider": "ollama",
        "synthesizer_model": "test",
        "record_history": False,
    })
    monkeypatch.setattr(main, "hydrate_model_registry", lambda: 0)
    monkeypatch.setattr(main, "collaboration_repository", runs)
    monkeypatch.setattr(main, "agent_job_repository", jobs)
    monkeypatch.setattr(main, "development_session_repository", DevelopmentSessionRepository(sessions))
    monkeypatch.setattr(agents_api, "agent_job_repository", jobs)
    monkeypatch.setattr(agents_api.provider_manager, "generate", generate)
    monkeypatch.setattr(main, "collaboration_engine", CollaborationEngine(agents_api.provider_manager, runs))
    monkeypatch.setattr(main.discovery_scheduler, "start", start)
    monkeypatch.setattr(main.discovery_scheduler, "stop", stop)
    with TestClient(main.app) as client:
        assert client.get("/health").json()["status"] == "healthy"
        deadline = monotonic() + 4
        url = f"/api/v1/agents/jobs/{job['job_id']}"
        while monotonic() < deadline:
            result = client.get(url, headers={"Authorization": "Bearer test-admin"})
            if result.json()["status"] == "completed":
                break
            sleep(0.02)
        assert result.json()["status"] == "completed"
    assert events == ["scheduler started", "scheduler stopped"]


def test_queued_workspace_repair_pins_snapshot_and_persists_outcome(
    sessions, monkeypatch, tmp_path,
):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "test-viewer")
    jobs = AgentJobRepository(sessions)
    runs = CollaborationRepository(sessions, initializer=lambda: None)
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Queued repair")
    service.write_file(workspace["workspace_id"], "tool.py", "VALUE = 1\n")
    service.write_file(workspace["workspace_id"], "tests/test_tool.py", "# mocked test\n")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "agent_job_repository", jobs)
    monkeypatch.setattr(workspaces_api.workspace_test_runner, "settings", lambda: ("docker", "image", "host"))
    monkeypatch.setattr(workspaces_api.provider_manager, "get_provider", lambda _: object())
    app = FastAPI()
    app.include_router(workspaces_api.router)
    client = TestClient(app)
    headers = {"Authorization": "Bearer test-admin"}
    body = {
        "paths": ["tool.py", "tests/test_tool.py"],
        "path": "tool.py",
        "provider": "ollama",
        "model": "local-model",
    }
    queued = client.post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/test-runs/repair/jobs",
        json=body,
        headers=headers,
    )
    assert queued.status_code == 202
    job_id = queued.json()["job_id"]
    assert jobs.get(job_id)["status"] == "queued"

    seen = []

    async def repair_handler(payload):
        seen.append(payload)
        return {"status": "proposed", "proposal": {"path": "tool.py"}}

    worker = AgentJobWorker(
        jobs,
        CollaborationEngine(agents_api.provider_manager, runs),
        workspace_repair_handler=repair_handler,
    )
    assert asyncio.run(worker.run_next())
    completed = jobs.get(job_id)
    assert completed["status"] == "completed"
    assert completed["result"]["status"] == "proposed"
    assert completed["result"]["proposals"] == [{"path": "tool.py"}]
    assert seen[0]["snapshot"] == {
        "tool.py": "VALUE = 1\n", "tests/test_tool.py": "# mocked test\n",
    }
    with sessions() as db:
        stored_job = db.get(AgentJob, job_id)
        assert "snapshot" not in stored_job.payload


def test_persistent_development_session_tracks_dependencies_pause_resume_and_repair(
    sessions, monkeypatch, tmp_path,
):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "test-viewer")
    jobs = AgentJobRepository(sessions)
    session_repo = DevelopmentSessionRepository(sessions)
    runs = CollaborationRepository(sessions, initializer=lambda: None)
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Development session")
    service.write_file(workspace["workspace_id"], "tool.py", "VALUE = 1\n")
    service.write_file(workspace["workspace_id"], "tests/test_tool.py", "# mocked test\n")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "agent_job_repository", jobs)
    monkeypatch.setattr(workspaces_api, "development_session_repository", session_repo)
    monkeypatch.setattr(workspaces_api.workspace_test_runner, "settings", lambda: ("docker", "image", "host"))
    monkeypatch.setattr(workspaces_api.provider_manager, "get_provider", lambda _: object())
    app = FastAPI()
    app.include_router(workspaces_api.router)
    client = TestClient(app)
    admin = {"Authorization": "Bearer test-admin"}
    viewer = {"Authorization": "Bearer test-viewer"}
    base_url = f"/api/v1/workspaces/{workspace['workspace_id']}/sessions"
    created = client.post(
        base_url,
        headers=admin,
        json={
            "objective": "Implement and verify a small tool.",
            "requirements": ["Keep changes reviewable."],
            "tasks": [
                {"task_id": "implement", "title": "Implement the function"},
                {"task_id": "verify", "title": "Repair against tests", "depends_on": ["implement"]},
            ],
        },
    )
    assert created.status_code == 201
    session_id = created.json()["session_id"]
    assert created.json()["owner_id"].startswith("credential_")
    assert created.json()["status"] == "active"
    assert client.get(base_url, headers=viewer).status_code == 403
    assert client.get(base_url, headers=admin).json()["count"] == 1
    assert client.post(
        f"{base_url}/{session_id}/tasks/verify/repair-jobs",
        headers=admin,
        json={"paths": ["tool.py", "tests/test_tool.py"], "path": "tool.py", "provider": "ollama", "model": "mock"},
    ).status_code == 409

    repair_body = {
        "paths": ["tool.py", "tests/test_tool.py"],
        "path": "tool.py",
        "provider": "ollama",
        "model": "mock",
    }
    task_url = f"{base_url}/{session_id}/tasks/implement/repair-jobs"
    queued = client.post(task_url, headers=admin, json=repair_body)
    assert queued.status_code == 202
    job_id = queued.json()["job_id"]

    async def repair_handler(payload):
        assert payload["session_id"] == session_id
        assert payload["session_task_id"] == "implement"
        current = service.read_file(workspace["workspace_id"], "tool.py")
        proposal = service.propose_file_change(
            workspace["workspace_id"], "tool.py", "VALUE = 2\n",
            expected_sha256=current["sha256"],
        )
        return {"status": "proposed", "proposal": proposal}

    worker = AgentJobWorker(
        jobs,
        CollaborationEngine(agents_api.provider_manager, runs),
        workspace_repair_handler=repair_handler,
        development_session_repository=session_repo,
    )
    assert asyncio.run(worker.run_next())
    session = client.get(f"{base_url}/{session_id}", headers=admin).json()
    assert session["tasks"][0]["status"] == "review_required"
    assert session["tasks"][1]["depends_on"] == ["implement"]
    assert session["logs"][-1]["event"] == "task_review_required"

    dependent = client.post(
        f"{base_url}/{session_id}/tasks/verify/repair-jobs",
        headers=admin,
        json=repair_body,
    )
    assert dependent.status_code == 409
    proposal_id = session["tasks"][0]["result"]["proposals"][0]["proposal_id"]
    assert client.post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/proposals/{proposal_id}/apply",
        headers=admin,
    ).status_code == 200
    completed_review = client.post(
        f"{base_url}/{session_id}/tasks/implement/complete-review", headers=admin,
    )
    assert completed_review.status_code == 200
    assert completed_review.json()["tasks"][0]["status"] == "completed"
    dependent = client.post(
        f"{base_url}/{session_id}/tasks/verify/repair-jobs",
        headers=admin,
        json=repair_body,
    )
    assert dependent.status_code == 202
    paused = client.post(f"{base_url}/{session_id}/pause", headers=admin)
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"
    assert jobs.get(dependent.json()["job_id"])["status"] == "cancelled"
    resumed = client.post(f"{base_url}/{session_id}/resume", headers=admin)
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"
    cancelled = client.post(f"{base_url}/{session_id}/cancel", headers=admin)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"


def test_provider_generated_session_plan_is_validated_and_persisted(sessions, monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Planned project", "Build a local Python CLI.")
    session_repo = DevelopmentSessionRepository(sessions)
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "development_session_repository", session_repo)
    monkeypatch.setattr(
        workspaces_api.provider_manager, "get_provider",
        lambda _: type("LocalTestProvider", (), {"execution_scope": "local"})(),
    )
    monkeypatch.setattr(workspaces_api.workspace_test_runner, "settings", lambda: object())
    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            success=True,
            provider="ollama",
            model_id="qwen3.5:9b",
            response='''{"objective":"Build a tested CLI","requirements":["Use Python"],"tasks":[
              {"task_id":"requirements","title":"Analyze requirements","description":"","task_type":"requirements_analysis","agent_role":"project_manager","depends_on":[],"requirement_ids":[],"target_paths":[]},
              {"task_id":"architecture","title":"Plan architecture","description":"","task_type":"architecture","agent_role":"architect","depends_on":["requirements"],"requirement_ids":[],"target_paths":[]},
              {"task_id":"implementation","title":"Implement CLI and tests","description":"","task_type":"implementation","agent_role":"developer","depends_on":["architecture"],"requirement_ids":["R1"],"target_paths":["cli.py","tests/test_cli.py"]},
              {"task_id":"dependencies","title":"Inspect dependencies","description":"","task_type":"dependency_inspection","agent_role":"project_manager","depends_on":["architecture"],"requirement_ids":[],"target_paths":[]},
              {"task_id":"initial_test","title":"Test CLI","description":"","task_type":"isolated_test","agent_role":"tester","depends_on":["implementation","dependencies"],"requirement_ids":["R1"],"target_paths":[]},
              {"task_id":"repair","title":"Repair failures","description":"","task_type":"debug_repair","agent_role":"debugger","depends_on":["initial_test"],"requirement_ids":[],"target_paths":[]},
              {"task_id":"docs","title":"Document CLI","description":"","task_type":"documentation","agent_role":"documentation_agent","depends_on":["final_test"],"requirement_ids":["R1"],"target_paths":["README.md"]},
              {"task_id":"final_test","title":"Final isolated tests","description":"","task_type":"isolated_test","agent_role":"tester","depends_on":["repair"],"requirement_ids":["R1"],"target_paths":[]},
              {"task_id":"validate","title":"Validate requirements","description":"","task_type":"requirement_validation","agent_role":"project_manager","depends_on":["requirements","architecture","implementation","dependencies","initial_test","repair","final_test","docs"],"requirement_ids":[],"target_paths":[]}]}''',
            execution_time_ms=12.0,
        )

    monkeypatch.setattr(workspaces_api.provider_manager, "generate", fake_generate)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    client = TestClient(app)
    response = client.post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/sessions/plan",
        headers={"Authorization": "Bearer test-admin"},
        json={
            "provider": "ollama", "model": "qwen3.5:9b", "objective": "Build a tested CLI",
            "requirements": ["Use Python"], "auto_run": True, "project_id": "project_" + "a" * 32,
        },
    )

    assert response.status_code == 201
    assert response.json()["session"]["project_id"] == "project_" + "a" * 32
    planner = response.json()["planner"]
    assert planner["provider"] == "ollama" and planner["model"] == "qwen3.5:9b"
    assert planner["validation_attempts"] == 2 and planner["deterministic_repair_applied"] is True
    assert planner["usage"]["calls"] == 2
    assert planner["usage"]["estimated_tokens_reserved"] > 0
    assert planner["usage"]["api_cost_usd"] == 0.0
    assert len(response.json()["session"]["tasks"]) == 9
    assert response.json()["session"]["tasks"][1]["depends_on"] == ["requirements"]
    implementation = next(task for task in response.json()["session"]["tasks"] if task["task_id"] == "implementation")
    assert implementation["requirement_ids"] == ["R1"]
    assert implementation["execution"]["test_paths"] == ["cli.py", "tests/test_cli.py"]
    assert implementation["execution"]["source_paths"] == ["cli.py"]
    assert response.json()["session"]["requirement_validation"][0]["status"] == "blocked"
    assert calls[0]["record_history"] is False
    assert calls[0]["budget_scope_id"] == workspace["workspace_id"]
    assert calls[0]["additional_budget_scope_ids"] == ["project_" + "a" * 32]
    assert calls[0]["format"]["required"] == ["objective", "requirements", "tasks"]
    assert "For Rust, include Cargo.toml" in calls[0]["instructions"]


def test_provider_plan_splits_raw_oversized_implementation_before_schema_validation(sessions, monkeypatch, tmp_path):
    import json

    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Oversized plan", "Build a tested application.")
    session_repo = DevelopmentSessionRepository(sessions)
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "development_session_repository", session_repo)
    monkeypatch.setattr(workspaces_api.provider_manager, "get_provider", lambda _: object())
    paths = [f"src/module_{index}.py" for index in range(10)] + ["tests/test_app.py"]
    generated = {"objective": "Build a tested application.", "requirements": ["It is tested."], "tasks": [
        {"task_id": "requirements", "title": "Analyze", "task_type": "requirements_analysis"},
        {"task_id": "architecture", "title": "Design", "task_type": "architecture",
         "depends_on": ["requirements"]},
        {"task_id": "implement", "title": "Implement", "task_type": "implementation",
         "depends_on": ["architecture"], "requirement_ids": ["R1"], "target_paths": paths},
        {"task_id": "test", "title": "Test", "task_type": "isolated_test",
         "depends_on": ["implement"], "requirement_ids": ["R1"], "target_paths": ["tests/test_app.py"]},
        {"task_id": "repair", "title": "Repair", "task_type": "debug_repair", "depends_on": ["test"]},
        {"task_id": "final_test", "title": "Verify", "task_type": "isolated_test",
         "depends_on": ["repair"], "requirement_ids": ["R1"], "target_paths": ["tests/test_app.py"]},
        {"task_id": "docs", "title": "Document", "task_type": "documentation",
         "depends_on": ["final_test"], "target_paths": ["README.md"]},
        {"task_id": "validate", "title": "Validate", "task_type": "requirement_validation",
         "depends_on": ["requirements", "architecture", "implement", "test", "repair", "final_test", "docs"]},
    ]}

    async def fake_generate(**kwargs):
        return ExecutionResult(
            success=True, provider="ollama", model_id="mock", response=json.dumps(generated), execution_time_ms=1.0,
        )

    monkeypatch.setattr(workspaces_api.provider_manager, "generate", fake_generate)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    response = TestClient(app).post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/sessions/plan",
        headers={"Authorization": "Bearer test-admin"},
        json={"provider": "ollama", "model": "mock", "objective": "Build a tested application.",
              "requirements": ["It is tested."], "auto_run": False},
    )

    assert response.status_code == 201, response.text
    planned = response.json()["session"]["tasks"]
    implementation = [task for task in planned if task["task_type"] == "implementation"]
    first_test = next(task for task in planned if task["task_id"] == "test")
    assert len(planned) == 10
    assert [len(task["target_paths"]) for task in implementation] == [4, 4, 3]
    assert [path for task in implementation for path in task["target_paths"]] == paths
    assert {task["task_id"] for task in implementation} <= set(first_test["depends_on"])


def test_provider_generated_session_plan_rejects_invalid_dependencies(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Invalid plan", "Build a tool.")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api.provider_manager, "get_provider", lambda _: object())
    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            success=True, provider="ollama", model_id="mock",
            response=(
                '{"objective":"Build a tool","requirements":[],"tasks":['
                '{"task_id":"one","title":"One","description":"","depends_on":["missing"]}]}'
            ),
            execution_time_ms=1.0,
        )

    monkeypatch.setattr(workspaces_api.provider_manager, "generate", fake_generate)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    response = TestClient(app).post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/sessions/plan",
        headers={"Authorization": "Bearer test-admin"},
        json={"provider": "ollama", "model": "mock", "objective": "Build a tool."},
    )
    assert response.status_code == 502
    assert len(calls) == 2
    assert "failed validation" in calls[1]["prompt"]


def test_provider_generated_session_plan_rejects_unmanaged_project_identity_before_inference(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Invalid project link", "Build a tool.")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        raise AssertionError("Invalid project identities must fail request validation before model dispatch.")

    monkeypatch.setattr(workspaces_api.provider_manager, "generate", fake_generate)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/workspaces/{workspace['workspace_id']}/sessions/plan",
            headers={"Authorization": "Bearer test-admin"},
            json={"provider": "ollama", "model": "synthetic", "objective": "Build a tool.",
                  "project_id": "unmanaged-user-scope"},
        )
    assert response.status_code == 422
    assert calls == []


def test_generated_requirement_aliases_are_normalized_to_session_ids():
    from app.api.workspaces import _normalize_generated_target_paths, _normalize_requirement_links

    generated = {"requirements": ["Persistent storage", "Reject blank titles"], "tasks": [
        {"requirement_ids": ["requirement-0", "requirement-1"]},
    ]}
    _normalize_requirement_links(generated)
    assert generated["tasks"][0]["requirement_ids"] == ["R1", "R2"]
    generated["tasks"][0]["target_paths"] = ["./src/app.py", "tests/test_app.py"]
    _normalize_generated_target_paths(generated)
    assert generated["tasks"][0]["target_paths"] == ["src/app.py", "tests/test_app.py"]


def test_incomplete_but_repairable_plan_gets_missing_lifecycle_stages():
    from app.api.workspaces import DevelopmentSessionCreateRequest, _complete_incomplete_lifecycle_plan

    plan = DevelopmentSessionCreateRequest.model_validate({
        "objective": "Build a tested app", "requirements": ["Persist tasks"], "tasks": [
            {"task_id": "req", "title": "Analyze brief", "task_type": "requirements_analysis",
             "depends_on": [], "requirement_ids": [], "target_paths": []},
            {"task_id": "impl", "title": "Implement app", "task_type": "implementation",
             "depends_on": ["req"], "requirement_ids": ["R1"],
             "target_paths": ["app.py", "tests/test_app.py"]},
            {"task_id": "test", "title": "Test app", "task_type": "isolated_test",
             "depends_on": ["impl"], "requirement_ids": ["R1"], "target_paths": ["tests/test_app.py"]},
            {"task_id": "docs", "title": "Document app", "task_type": "documentation",
             "depends_on": ["test"], "requirement_ids": [], "target_paths": ["README.md"]},
        ],
    })
    repaired = _complete_incomplete_lifecycle_plan(plan)
    workspaces_api._validate_lifecycle_plan(repaired)
    kinds = [task.task_type for task in repaired.tasks]
    assert "architecture" in kinds and "debug_repair" in kinds
    assert kinds.count("isolated_test") >= 2 and "requirement_validation" in kinds


def test_session_requires_passing_task_evidence_before_completion(sessions):
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create(
        "b" * 32,
        "Build a validated tool.",
        ["The tool rejects malformed input."],
        [{
            "task_id": "validate-input",
            "title": "Implement and test input validation",
            "description": "",
            "depends_on": [],
            "requirement_ids": [],
        }],
    )
    assert repository.queue_task(session["session_id"], "validate-input", "c" * 32)
    assert repository.start_task(session["session_id"], "validate-input", "c" * 32)
    repository.finish_task(
        session["session_id"], "validate-input", "c" * 32, "completed",
        result={
            "status": "already_passing",
            "initial_test": {"status": "passed"},
            "tested_paths": ["src/cli.py", "tests/test_cli.py"],
            "repaired_paths": ["src/cli.py"],
        },
    )
    waiting = repository.get(session["session_id"])
    assert waiting["status"] == "validation_required"
    assert waiting["requirement_validation"][0]["status"] == "unverified"

    completed, error = repository.link_requirement_task(
        session["session_id"], "R1", "validate-input",
    )
    assert error is None
    assert completed["status"] == "completed"
    assert completed["requirement_validation"][0]["status"] == "validated"
    assert completed["requirement_validation"][0]["evidence"][0]["test_status"] == "passed"
    assert completed["requirement_validation"][0]["evidence"][0]["tested_paths"] == [
        "src/cli.py", "tests/test_cli.py",
    ]


def test_generic_isolated_test_task_contributes_requirement_evidence(sessions):
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create("d" * 32, "Implement and test a feature.", ["The feature works."], [
        {"task_id": "implementation", "title": "Implement", "requirement_ids": ["R1"], "depends_on": []},
        {"task_id": "test", "title": "Run isolated tests", "task_type": "isolated_test",
         "requirement_ids": ["R1"], "depends_on": ["implementation"]},
    ])
    assert repository.queue_task(session["session_id"], "implementation", "e" * 32)
    assert repository.start_task(session["session_id"], "implementation", "e" * 32)
    repository.finish_task(session["session_id"], "implementation", "e" * 32, "completed")
    assert repository.queue_task(session["session_id"], "test", "f" * 32)
    assert repository.start_task(session["session_id"], "test", "f" * 32)
    repository.finish_task(
        session["session_id"], "test", "f" * 32, "completed",
        result={"task_type": "isolated_test", "status": "completed",
                "tested_paths": ["app.py", "tests/test_app.py"],
                "initial_test": {"status": "passed", "exit_code": 0}},
    )
    completed = repository.get(session["session_id"])
    assert completed["requirement_validation"][0]["status"] == "validated"
    assert completed["status"] == "completed"


def test_requirement_validator_does_not_block_its_own_evidence(sessions):
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create("d" * 32, "Build a tested feature.", ["The feature works."], [
        {"task_id": "implementation", "task_type": "implementation", "requirement_ids": ["R1"],
         "depends_on": []},
        {"task_id": "test", "task_type": "isolated_test", "requirement_ids": ["R1"],
         "depends_on": ["implementation"]},
        {"task_id": "validate", "task_type": "requirement_validation", "requirement_ids": ["R1"],
         "depends_on": ["test"]},
    ])
    repository.queue_task(session["session_id"], "implementation", "a" * 32)
    repository.start_task(session["session_id"], "implementation", "a" * 32)
    repository.finish_task(session["session_id"], "implementation", "a" * 32, "completed")
    repository.queue_task(session["session_id"], "test", "b" * 32)
    repository.start_task(session["session_id"], "test", "b" * 32)
    repository.finish_task(session["session_id"], "test", "b" * 32, "completed", result={
        "task_type": "isolated_test", "status": "completed", "initial_test": {"status": "passed"},
        "tested_paths": ["app.py", "tests/test_app.py"],
    })
    repository.queue_task(session["session_id"], "validate", "c" * 32)
    repository.start_task(session["session_id"], "validate", "c" * 32)
    current = repository.get(session["session_id"])
    assert current["requirement_validation"][0]["status"] == "validated"
    assert all(item["task_id"] != "validate" for item in current["requirement_validation"][0]["evidence"])


@pytest.mark.parametrize("action,expected_session,expected_task", [
    ("pause", "paused", "pending"),
    ("cancel", "cancelled", "cancelled"),
])
def test_running_development_job_can_be_paused_or_cancelled(sessions, action, expected_session, expected_task):
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create("e" * 32, "Run a local planning task.", [], [{
        "task_id": "planning", "task_type": "requirements_analysis", "agent_role": "project_manager",
        "title": "Analyze requirements", "depends_on": [],
    }])
    repository.configure_auto_run(session["session_id"], {"test_paths": [], "source_paths": []}, 2)
    payload = {"task": "Analyze project requirements", "job_type": "workspace_development_task", "workspace_id": session["workspace_id"],
               "session_id": session["session_id"], "session_task_id": "planning",
               "task_type": "requirements_analysis", "session_task": {"task_id": "planning"}}
    job_id = jobs.enqueue(payload)["job_id"]
    assert repository.queue_task(session["session_id"], "planning", job_id)
    started = asyncio.Event()
    blocked = asyncio.Event()

    async def handler(_payload):
        started.set()
        await blocked.wait()
        return {"status": "completed"}

    worker = AgentJobWorker(jobs, engine=object(), development_session_repository=repository,
                            workspace_task_handler=handler)

    async def exercise():
        running = asyncio.create_task(worker.run_next())
        await asyncio.wait_for(started.wait(), 2)
        assert await worker.cancel_session_task(job_id, action)
        await running

    asyncio.run(exercise())
    current = repository.get(session["session_id"])
    assert current["status"] == expected_session
    assert current["tasks"][0]["status"] == expected_task
    assert jobs.get(job_id)["status"] == ("interrupted" if action == "pause" else "cancelled")
    if action == "pause":
        assert current["tasks"][0]["attempts"] == 0


def test_timed_out_development_job_preserves_model_identity_for_reassignment(sessions):
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create("f" * 32, "Build and test a small app.", [], [{
        "task_id": "implement", "task_type": "implementation", "agent_role": "developer",
        "title": "Implement app", "depends_on": [], "max_attempts": 2,
    }])
    repository.configure_auto_run(session["session_id"], {"test_paths": [], "source_paths": []}, 2)
    job_id = jobs.enqueue({
        "job_type": "workspace_development_task", "workspace_id": session["workspace_id"],
        "session_id": session["session_id"], "session_task_id": "implement",
        "task_type": "implementation", "session_task": {"task_id": "implement", "agent_role": "developer"},
        "allocation": {"model_id": "ollama:slow-model", "provider": "ollama"},
        "model_reassignment": {"status": "original_model_reused_no_alternative"},
    })["job_id"]
    assert repository.queue_task(session["session_id"], "implement", job_id)

    async def slow_handler(_payload):
        await asyncio.sleep(2)
        return {"status": "completed"}

    worker = AgentJobWorker(
        jobs, engine=object(), timeout_seconds=1,
        development_session_repository=repository,
        workspace_task_handler=slow_handler,
    )
    assert asyncio.run(worker.run_next()) is True

    failed_job = jobs.get(job_id)
    task = repository.get(session["session_id"])["tasks"][0]
    assert failed_job["status"] == "failed"
    assert failed_job["result"]["model_id"] == "ollama:slow-model"
    assert failed_job["result"]["failure_kind"] == "TimeoutError"
    assert task["status"] == "failed"
    assert len(task["model_attempt_history"]) == 1
    attempt = task["model_attempt_history"][0]
    assert attempt["job_id"] == job_id
    assert attempt["model_id"] == "ollama:slow-model"
    assert attempt["status"] == "failed"
    assert attempt["error"] == "Job reached its execution deadline."
    assert attempt["model_reassignment"]["status"] == "original_model_reused_no_alternative"


def test_failed_non_model_worker_job_preserves_bounded_exception_type(sessions):
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create("e" * 32, "Run isolated tests.", [], [{
        "task_id": "test", "task_type": "isolated_test", "agent_role": "tester",
        "title": "Run isolated tests", "depends_on": [], "max_attempts": 1,
    }])
    job_id = jobs.enqueue({
        "job_type": "workspace_development_task", "workspace_id": session["workspace_id"],
        "session_id": session["session_id"], "session_task_id": "test",
        "task_type": "isolated_test", "session_task": {"task_id": "test", "agent_role": "tester"},
    })["job_id"]
    assert repository.queue_task(session["session_id"], "test", job_id)

    async def broken_handler(_payload):
        raise ValueError("private runner detail must not be persisted")

    worker = AgentJobWorker(
        jobs, engine=object(), timeout_seconds=5,
        development_session_repository=repository,
        workspace_task_handler=broken_handler,
    )
    assert asyncio.run(worker.run_next()) is True
    failed_job = jobs.get(job_id)
    task = repository.get(session["session_id"])["tasks"][0]
    assert failed_job["status"] == "failed"
    assert failed_job["result"] == {"failure_kind": "ValueError"}
    assert "private runner detail" not in str(failed_job["result"])
    assert task["status"] == "blocked"
    assert task["result"] == {"failure_kind": "ValueError"}


def test_session_cannot_link_failed_or_unverified_task_as_requirement_evidence(sessions):
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create(
        "d" * 32,
        "Build a safe tool.",
        ["The tool validates input."],
        [{
            "task_id": "implement", "title": "Implement", "description": "", "depends_on": [],
            "requirement_ids": ["R1"],
        }],
    )
    repository.queue_task(session["session_id"], "implement", "e" * 32)
    repository.start_task(session["session_id"], "implement", "e" * 32)
    repository.finish_task(
        session["session_id"], "implement", "e" * 32, "failed",
        result={"status": "repair_not_validated", "attempts": [{"status": "failed"}]},
    )
    updated, error = repository.link_requirement_task(session["session_id"], "R1", "implement")
    assert updated["requirement_validation"][0]["status"] == "failed"
    assert "passing isolated test evidence" in error


def test_session_retry_budget_escalates_repeated_failures(sessions):
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create(
        "f" * 32,
        "Implement a validated function.",
        [],
        [{
            "task_id": "implement", "title": "Implement", "description": "", "depends_on": [],
            "max_attempts": 1,
        }],
    )
    assert repository.queue_task(session["session_id"], "implement", "1" * 32)
    assert repository.start_task(session["session_id"], "implement", "1" * 32)
    repository.finish_task(
        session["session_id"], "implement", "1" * 32, "failed",
        error="Isolated validation failed.",
    )
    updated = repository.get(session["session_id"])
    assert updated["tasks"][0]["status"] == "blocked"
    assert updated["tasks"][0]["attempts"] == 1
    assert updated["tasks"][0]["error"] == "Retry limit reached; operator review is required."
    assert updated["logs"][-1]["event"] == "task_escalated"
    assert repository.can_queue_task(session["session_id"], "implement")[0] is False


def test_repair_diagnosis_and_ineffective_outcome_are_persisted(sessions):
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create("e" * 32, "Repair a small program.", [], [{
        "task_id": "repair", "title": "Repair failure", "description": "",
        "task_type": "debug_repair", "depends_on": [], "max_attempts": 2,
    }])
    job_id = "a" * 32
    assert repository.queue_task(session["session_id"], "repair", job_id)
    assert repository.start_task(session["session_id"], "repair", job_id)
    assert repository.record_repair_diagnosis(session["session_id"], "repair", job_id, {
        "failure_fingerprint": "f" * 64, "failure_category": "compile_or_type",
        "repair_strategy": "repair_first_compiler_location", "diagnosis": "Missing public type.",
        "model_id": "ollama:qwen3.5:9b",
    })
    repository.finish_task(session["session_id"], "repair", job_id, "failed", result={
        "failure_fingerprint": "f" * 64, "repair_strategy": "repair_first_compiler_location",
        "repair_outcome": "unchanged", "unchanged_paths": ["src/lib.rs"],
    }, error="Repair was unchanged.")
    updated = repository.get(session["session_id"])
    history = updated["tasks"][0]["repair_history"]
    assert history[0]["diagnosis"] == "Missing public type."
    assert history[0]["failure_fingerprint"] == "f" * 64
    assert history[0]["repair_outcome"] == "unchanged"
    assert updated["logs"][-1]["event"] == "task_failed"


def test_repair_review_log_persists_explicit_proposal_intervention(sessions):
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create("b" * 32, "Repair and review.", [], [{
        "task_id": "repair", "title": "Repair failure", "description": "",
        "task_type": "debug_repair", "depends_on": [], "max_attempts": 2,
    }])
    job_id = "c" * 32
    assert repository.queue_task(session["session_id"], "repair", job_id)
    assert repository.start_task(session["session_id"], "repair", job_id)
    repository.record_repair_diagnosis(session["session_id"], "repair", job_id, {
        "failure_fingerprint": "1" * 64, "failure_category": "syntax",
        "repair_strategy": "repair_first_compiler_location", "diagnosis": "Fix a parse error.",
        "model_id": "ollama:qwen3.5:9b",
    })
    repository.finish_task(session["session_id"], "repair", job_id, "review_required", result={
        "proposals": [{"proposal_id": "p" * 32, "path": "src/main.rs", "status": "proposed"}],
        "failure_fingerprint": "1" * 64, "repair_strategy": "repair_first_compiler_location",
        "repair_outcome": "proposed",
    })
    updated, completed = repository.complete_reviewed_task(session["session_id"], "repair")
    assert completed
    intervention = updated["tasks"][0]["repair_history"][0]["operator_intervention"]
    assert intervention == {"type": "proposal_approval", "proposal_ids": ["p" * 32],
                            "paths": ["src/main.rs"], "action": "approved_and_applied"}
    assert updated["logs"][-1]["operator_intervention"] == intervention


def test_scheduler_can_append_two_bounded_repair_verification_cycles(sessions):
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create("c" * 32, "Build a tested tool.", ["Tool works."], [
        {"task_id": "test-first", "title": "Initial tests", "task_type": "isolated_test",
         "target_paths": ["tests/test_app.py"], "depends_on": [], "requirement_ids": ["R1"]},
        {"task_id": "validate", "title": "Validate", "task_type": "requirement_validation",
         "target_paths": ["app.py"], "depends_on": ["test-first"], "requirement_ids": []},
    ])
    configured, error = repository.configure_auto_run(session["session_id"], {
        "language": "python", "test_paths": ["app.py", "tests/test_app.py"], "source_paths": ["app.py"],
    }, max_attempts=2)
    assert error is None and configured

    def finish_test(task_id, job_id):
        assert repository.queue_task(session["session_id"], task_id, job_id)
        assert repository.start_task(session["session_id"], task_id, job_id)
        repository.finish_task(session["session_id"], task_id, job_id, "completed", result={
            "task_type": "isolated_test", "initial_test": {"status": "failed", "output": "AssertionError: mismatch"},
        })

    finish_test("test-first", "d" * 32)
    for job_id in ("1" * 32, "2" * 32):
        assert repository.queue_task(session["session_id"], "validate", job_id)
        assert repository.start_task(session["session_id"], "validate", job_id)
        repository.finish_task(session["session_id"], "validate", job_id, "failed", result={
            "status": "failed", "unvalidated_requirements": ["R1"],
        })
    assert repository.get(session["session_id"])["tasks"][1]["status"] == "blocked"
    assert repository.append_repair_cycle(session["session_id"], 2)
    assert repository.append_repair_cycle(session["session_id"], 2) is False
    first = repository.get(session["session_id"])
    assert next(t for t in first["tasks"] if t["task_id"] == "validate")["status"] == "pending"
    assert first["tasks"][-2]["task_id"] == "repair-cycle-1-debug"
    assert first["tasks"][-1]["depends_on"] == ["repair-cycle-1-debug"]
    assert "repair-cycle-1-verify" in next(t for t in first["tasks"] if t["task_id"] == "validate")["depends_on"]

    assert repository.queue_task(session["session_id"], "repair-cycle-1-debug", "e" * 32)
    assert repository.start_task(session["session_id"], "repair-cycle-1-debug", "e" * 32)
    repository.finish_task(session["session_id"], "repair-cycle-1-debug", "e" * 32, "completed", result={"status": "completed"})
    finish_test("repair-cycle-1-verify", "f" * 32)
    assert repository.append_repair_cycle(session["session_id"], 2)
    second = repository.get(session["session_id"])
    assert second["tasks"][-2]["task_id"] == "repair-cycle-2-debug"
    assert second["logs"][-1]["event"] == "repair_cycle_scheduled"
    assert repository.queue_task(session["session_id"], "repair-cycle-2-debug", "a" * 32)
    assert repository.start_task(session["session_id"], "repair-cycle-2-debug", "a" * 32)
    repository.finish_task(session["session_id"], "repair-cycle-2-debug", "a" * 32, "completed", result={"status": "completed"})
    finish_test("repair-cycle-2-verify", "b" * 32)
    assert repository.append_repair_cycle(session["session_id"], 2) is False
    escalated = repository.get(session["session_id"])
    assert escalated["logs"][-1]["event"] == "repair_escalated"
    assert escalated["logs"][-1]["reason"] == "repair_cycle_limit_reached"


def test_operator_can_enable_persistent_local_session_scheduling(sessions, monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Auto scheduling")
    service.write_file(workspace["workspace_id"], "main.py", "def add(a, b): return a + b\n")
    service.write_file(workspace["workspace_id"], "tests/test_main.py", "import unittest\n")
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create(
        workspace["workspace_id"], "Build addition.", ["Return the sum."],
        [{"task_id": "add", "title": "Implement add", "description": "Return the sum.", "depends_on": []}],
    )
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "development_session_repository", repository)
    monkeypatch.setattr(workspaces_api.workspace_test_runner, "settings", lambda: ("docker", "image", "host"))
    app = FastAPI()
    app.include_router(workspaces_api.router)
    response = TestClient(app).post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/sessions/{session['session_id']}/auto-run",
        headers={"Authorization": "Bearer test-admin"},
        json={"test_paths": ["main.py", "tests/test_main.py"], "source_paths": ["main.py"], "max_attempts": 2,
              "budgets": {"project_token_limit": 12000, "task_token_limit": 4000,
                          "execution_timeout_seconds": 180, "max_spend_usd": 0,
                          "provider_policy": "local_only"}},
    )
    assert response.status_code == 200
    configured = response.json()["tasks"][0]
    assert configured["execution"]["agent_policy"] == "ollama_coding_only"
    assert configured["execution"]["budgets"]["project_token_limit"] == 12000
    assert configured["execution"]["budgets"]["task_token_limit"] == 4000
    assert configured["execution"]["budgets"]["provider_policy"] == "local_only"
    assert configured["max_attempts"] == 2
    assert configured["status"] == "pending"


def test_auto_run_persists_inferred_javascript_runtime(sessions, monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Node lifecycle")
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create(workspace["workspace_id"], "Build a JS app.", [], [
        {"task_id": "implement", "title": "Implement", "task_type": "implementation",
         "target_paths": ["src/app.js", "tests/app.test.js", "package.json"], "depends_on": []},
        {"task_id": "test", "title": "Test", "task_type": "isolated_test",
         "target_paths": ["tests/app.test.js"], "depends_on": ["implement"]},
    ])
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "development_session_repository", repository)
    monkeypatch.setattr(workspaces_api.workspace_test_runner, "settings",
                        lambda language="python": ("docker", "sha256:" + "c" * 64, "host"))
    app = FastAPI()
    app.include_router(workspaces_api.router)
    response = TestClient(app).post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/sessions/{session['session_id']}/auto-run",
        headers={"Authorization": "Bearer test-admin"},
        json={"test_paths": ["src/app.js", "tests/app.test.js", "package.json"],
              "source_paths": ["src/app.js"], "max_attempts": 2},
    )
    assert response.status_code == 200, response.text
    assert response.json()["tasks"][0]["execution"]["language"] == "javascript"


def test_session_handover_summary_persists_in_bounded_event_log(sessions):
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create("a" * 32, "Continue project work.", [], [
        {"task_id": "task-a", "title": "Implement core", "depends_on": []},
    ])
    saved = repository.save_handover_summary(session["session_id"], "Architecture: keep the service layer isolated.")
    assert saved["logs"][-1]["event"] == "context_summary_saved"
    assert saved["logs"][-1]["message"] == "Architecture: keep the service layer isolated."
    truncated = repository.save_handover_summary(session["session_id"], "x" * 5000)
    assert len(truncated["logs"][-1]["message"]) == 4000


def test_development_worker_holds_generated_task_for_proposal_review(sessions, tmp_path):
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    workspace = WorkspaceService(tmp_path / "workspaces").create("Generated task")
    session = repository.create(workspace["workspace_id"], "Create a module.", [], [{
        "task_id": "generate", "title": "Generate module", "task_type": "file_generation",
        "agent_role": "developer", "target_paths": ["module.py"], "depends_on": [],
    }])
    job = jobs.enqueue({"job_type": "workspace_development_task", "task": "Generate module",
                        "session_id": session["session_id"], "session_task_id": "generate"})
    assert repository.queue_task(session["session_id"], "generate", job["job_id"])

    async def generate(_payload):
        return {"status": "proposed", "proposals": [{
            "proposal_id": "proposal-id", "path": "module.py", "content_sha256": "a" * 64, "status": "proposed",
        }]}

    worker = AgentJobWorker(jobs, engine=object(), development_session_repository=repository,
                            workspace_task_handler=generate)
    assert asyncio.run(worker.run_next()) is True
    task = repository.get(session["session_id"])["tasks"][0]
    assert task["status"] == "review_required"
    assert task["result"]["proposals"][0]["proposal_id"] == "proposal-id"


def test_failed_isolated_test_keeps_bounded_repair_diagnostic():
    diagnostic = "x" * 3000 + "expected failure detail"
    summary = AgentJobWorker._development_task_summary(
        {"task_type": "isolated_test", "session_task": {"agent_role": "tester"}},
        {"status": "completed", "initial_test": {"status": "failed", "exit_code": 1,
                                                     "output": diagnostic, "output_truncated": True}},
    )
    assert len(summary["initial_test"]["output"]) == 2000
    assert summary["initial_test"]["output"].endswith("expected failure detail")


def test_development_task_summary_preserves_failed_model_identity_for_reassignment():
    summary = AgentJobWorker._development_task_summary(
        {"task_type": "requirements_analysis", "allocation": {
            "provider": "local-runtime", "model_id": "local-runtime:reasoner",
        }},
        {"status": "failed", "error": "No bounded result."},
    )

    assert summary["model_id"] == "local-runtime:reasoner"
    assert summary["provider"] == "local-runtime"


def test_operator_can_save_session_handover_context(sessions, monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Context session")
    repository = DevelopmentSessionRepository(sessions)
    session = repository.create(workspace["workspace_id"], "Continue project work.", [], [
        {"task_id": "task-a", "title": "Continue", "depends_on": []},
    ])
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "development_session_repository", repository)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    response = TestClient(app).post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/sessions/{session['session_id']}/context",
        headers={"Authorization": "Bearer test-admin"},
        json={"summary": "Keep storage behind the repository interface."},
    )
    assert response.status_code == 200
    assert response.json()["logs"][-1]["message"] == "Keep storage behind the repository interface."


def test_session_recovers_interrupted_job_after_expired_lease(sessions):
    jobs = AgentJobRepository(sessions)
    session_repo = DevelopmentSessionRepository(sessions)
    runs = CollaborationRepository(sessions, initializer=lambda: None)
    session = session_repo.create(
        "a" * 32,
        "Recover a project task.",
        [],
        [{"task_id": "task-a", "title": "Repair tests", "description": "", "depends_on": []}],
    )
    queued = jobs.enqueue({
        "job_type": "workspace_repair",
        "task": "Repair task-a",
        "session_id": session["session_id"],
        "session_task_id": "task-a",
        "snapshot": {"source.py": "VALUE = 1\n"},
    })
    assert session_repo.queue_task(session["session_id"], "task-a", queued["job_id"])
    assert jobs.claim_next(0) is not None
    worker = AgentJobWorker(
        jobs,
        CollaborationEngine(agents_api.provider_manager, runs),
        development_session_repository=session_repo,
    )

    assert asyncio.run(worker.run_next()) is False
    recovered = session_repo.get(session["session_id"])
    assert recovered["status"] == "interrupted"
    assert recovered["tasks"][0]["status"] == "interrupted"
    with sessions() as db:
        stored_job = db.get(AgentJob, queued["job_id"])
        assert "snapshot" not in stored_job.payload
    assert session_repo.transition(session["session_id"], "active")[0]["status"] == "active"
    assert session_repo.can_queue_task(session["session_id"], "task-a")[0]


def test_active_job_payloads_include_queue_state_for_resource_monitoring(sessions):
    jobs = AgentJobRepository(sessions)
    job = jobs.enqueue({"task": "Run local analysis", "job_type": "collaboration",
                        "synthesizer_provider": "ollama", "synthesizer_model": "qwen3.5:9b"})
    active = jobs.active_payloads()
    assert active == [{"task": "Run local analysis", "job_type": "collaboration",
                       "synthesizer_provider": "ollama", "synthesizer_model": "qwen3.5:9b",
                       "job_id": job["job_id"], "status": "queued"}]
