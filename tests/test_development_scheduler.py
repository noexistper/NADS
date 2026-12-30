import asyncio
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.agent_job_repository import AgentJobRepository
from app.database.development_session_repository import DevelopmentSessionRepository
from app.database.models.agent_job import AgentJob
from app.database.models.development_session import DevelopmentSession
from app.orchestration.agent_job_worker import AgentJobWorker
from app.orchestration.development_scheduler import DevelopmentTaskScheduler
from app.orchestration.development_scheduler import (
    _coding_probe_passed,
    _failed_isolated_test_diagnostics,
    _focused_repair_targets,
)
from app.workspaces.service import WorkspaceService
from app.workspaces.test_runner import WorkspaceTestRunner
from app.schemas.model import ModelRecord, ModelStatus
import app.orchestration.development_scheduler as scheduler_module


def test_coding_probe_accepts_markdown_and_multiline_formatting_without_executing_code():
    assert _coding_probe_passed(
        "```python\ndef nads_coding_probe(value: int) -> int:\n    return value + 1\n```"
    )
    assert _coding_probe_passed(
        "def nads_coding_probe(value: int) -> int: return value + 1"
    )
    assert not _coding_probe_passed(
        "def nads_coding_probe(value: int) -> int:\n    return value - 1"
    )
    assert not _coding_probe_passed("I can write code, but here is no probe function.")


def test_repair_target_selection_preserves_assertion_oracles_but_scopes_parse_errors():
    source = ["src/app.js"]
    tests = ["tests/app.test.js", "tests/other.test.js"]
    assertion_failure = "AssertionError: expected a trimmed title"
    assert _focused_repair_targets(source, tests, assertion_failure) == source
    parse_failure = "SyntaxError: Identifier 'VALUE' has already been declared at tests/app.test.js:4"
    assert _focused_repair_targets(source, tests, parse_failure) == ["tests/app.test.js"]
    sync_mismatch = "at ok.rejects (node:assert:769:21)\nat Object.createTask (src/app.js:10:3)\nat tests/app.test.js:8:4"
    assert _focused_repair_targets(source, tests, sync_mismatch) == ["tests/app.test.js"]
    esm_mismatch = "ReferenceError: require is not defined at tests/other.test.js:9:4"
    assert _focused_repair_targets(source, tests, esm_mismatch) == ["tests/other.test.js"]
    missing_hook = "ReferenceError: before is not defined at tests/app.test.js:14:3"
    assert _focused_repair_targets(source, tests, missing_hook) == ["tests/app.test.js"]
    missing_suite = "ReferenceError: suite is not defined at /scratch/project/tests/validation.test.js:4:1"
    assert _focused_repair_targets(source, ["tests/validation.test.js"], missing_suite) == ["tests/validation.test.js"]
    missing_before_all = "ReferenceError: beforeAll is not defined at /scratch/project/tests/persistence.test.js:25:3"
    assert _focused_repair_targets(source, ["tests/persistence.test.js"], missing_before_all) == ["tests/persistence.test.js"]
    foreign_runtime_api = "ReferenceError: Deno is not defined at file:///scratch/project/tests/runtime.test.js:6:1"
    assert _focused_repair_targets(source, ["tests/runtime.test.js"], foreign_runtime_api) == ["tests/runtime.test.js"]
    esm_path_global = "ReferenceError: __dirname is not defined in ES module scope at tests/runtime.test.js:3:20"
    assert _focused_repair_targets(source, ["tests/runtime.test.js"], esm_path_global) == ["tests/runtime.test.js"]
    export_mismatch = "SyntaxError: The requested module '../src/app.js' does not provide an export named 'run' at tests/other.test.js:2"
    assert _focused_repair_targets(source, tests, export_mismatch) == ["tests/other.test.js"]
    ts_extension = "ERR_MODULE_NOT_FOUND in tests/other.test.ts imports ../src/app.js"
    assert _focused_repair_targets(source, ["tests/other.test.ts"], ts_extension) == ["tests/other.test.ts"]


def test_debug_repair_context_uses_latest_failure_and_excludes_stale_repair_failures():
    tasks = [
        {"task_id": "validation", "task_type": "isolated_test", "status": "completed",
         "result": {"initial_test": {"status": "failed", "output": "missing data directory"}}},
        {"task_id": "persistence", "task_type": "isolated_test", "status": "completed",
         "result": {"initial_test": {"status": "failed", "output": "persistence assertion failed"}}},
        {"task_id": "later", "task_type": "isolated_test", "status": "pending",
         "result": {"initial_test": {"status": "failed", "output": "must not include pending task"}}},
    ]
    diagnostic = _failed_isolated_test_diagnostics(tasks)
    assert "[persistence]" in diagnostic and "persistence assertion failed" in diagnostic
    assert "missing data directory" not in diagnostic
    assert "must not include pending task" not in diagnostic


def test_scheduler_probes_unknown_local_provider_without_provider_identity_assumption(monkeypatch):
    model = ModelRecord(
        model_id="private-inference:foundation-r77", name="Private Foundation R77",
        provider="private-inference", provider_type="future-local-runtime", status=ModelStatus.AVAILABLE,
        metadata={"context_length": 4096},
    )
    monkeypatch.setattr(scheduler_module.model_registry, "list_all", lambda: [model])
    registered = []
    monkeypatch.setattr(scheduler_module.model_registry, "register", lambda record: registered.append(record))
    calls = []

    class Provider:
        execution_scope = "local"

    class Providers:
        def get_provider(self, name):
            return Provider() if name == "private-inference" else None

        async def generate(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                success=True,
                response="def nads_coding_probe(value: int) -> int: return value + 1",
            )

    class Policy:
        def get_policy(self, owner_id):
            return {"selection_mode": "authorized_auto"}

    class Allocator:
        selection_policy_repository = Policy()

        def allocate(self, **kwargs):
            if kwargs.get("preferred_model_id") == model.model_id:
                return {"status": "allocated", "candidate_count": 1, "selected_model": {
                    "provider": model.provider, "model_id": model.model_id, "context_length": 4096,
                }}
            return {"status": "no_suitable_model", "selected_model": None}

    class Resources:
        def sampler(self): return {"ram_available_mb": 8192}
        def evaluate(self, model, context, state): return {"eligible": True, "estimated_vram_mb": 1000}

    scheduler = DevelopmentTaskScheduler(None, None, None, Providers(), Allocator(), None,
                                         resource_policy=Resources())
    result = asyncio.run(scheduler._allocate_coding_model(2048))
    assert result["status"] == "allocated"
    assert result["selected_model"]["provider"] == "private-inference"
    assert calls[0]["provider_name"] == "private-inference"
    assert registered[0].capability_evidence["coding"] == "verified"


def test_scheduler_honors_manual_selection_without_running_a_probe():
    calls = []

    class Policy:
        def get_policy(self, owner_id):
            return {"selection_mode": "manual"}

    class Allocator:
        selection_policy_repository = Policy()

        def allocate(self, **kwargs):
            raise AssertionError("Manual policy must block autonomous allocation before candidate selection.")

    class Providers:
        async def generate(self, **kwargs):
            calls.append(kwargs)

    scheduler = DevelopmentTaskScheduler(None, None, None, Providers(), Allocator(), None)
    result = asyncio.run(scheduler._allocate_coding_model(2048))
    assert result["status"] == "selection_confirmation_required"
    assert result["selected_model"] is None
    assert calls == []


def test_scheduler_queues_dependency_ready_tasks_once_and_reuses_local_allocation(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'scheduler.db').as_posix()}")
    AgentJob.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    workspace_service = WorkspaceService(tmp_path / "workspaces")
    workspace_id = workspace_service.create("Automatic task project")["workspace_id"]
    workspace_service.write_file(workspace_id, "main.py", "def add(left, right):\n    return left + right\n")
    workspace_service.write_file(workspace_id, "tests/test_main.py", "import unittest\n")
    session = repository.create(
        workspace_id,
        "Implement and verify addition.",
        ["The add function returns the sum."],
        [
            {"task_id": "implement", "title": "Implement add", "description": "Return the sum.",
             "depends_on": [], "requirement_ids": ["R1"]},
            {"task_id": "verify", "title": "Verify add", "description": "Run tests.",
             "depends_on": ["implement"], "requirement_ids": ["R1"]},
        ],
        project_id="project_" + "a" * 32,
    )
    configured, error = repository.configure_auto_run(
        session["session_id"],
        {"test_paths": ["main.py", "tests/test_main.py"], "source_paths": ["main.py"]},
        max_attempts=2,
    )
    assert error is None
    assert configured["tasks"][0]["execution"]["test_paths"] == ["main.py", "tests/test_main.py"]
    repository.save_handover_summary(session["session_id"], "Architecture decision: keep addition in main.py.")

    class Provider:
        async def is_available(self):
            return True

    class Providers:
        def get_provider(self, name):
            assert name == "ollama"
            return Provider()

        async def check_provider(self, name):
            assert name == "ollama"
            return {"available": True}

    class Allocator:
        calls = 0

        class selection_policy_repository:
            @staticmethod
            def get_policy(owner_id, project_id=None):
                return {"selection_mode": "authorized_auto"}

        def allocate(self, **kwargs):
            self.calls += 1
            assert kwargs["required_capabilities"] == ["coding"]
            assert kwargs["execution_scope"] == "local"
            return {
                "status": "allocated", "candidate_count": 1,
                "selected_model": {
                    "model_id": "qwen3.5:9b", "provider": "ollama", "context_length": 4096,
                },
            }

    allocator = Allocator()
    test_runner = WorkspaceTestRunner()
    test_runner.settings = lambda: ("docker", "sha256:" + "a" * 64, "npipe://docker")
    scheduler = DevelopmentTaskScheduler(
        repository, jobs, workspace_service, Providers(), allocator, test_runner,
    )

    assert asyncio.run(scheduler.schedule_next()) is True
    queued_jobs = jobs.list_all(limit=10, offset=0, status="queued")
    assert len(queued_jobs) == 1
    first_job = jobs.get(queued_jobs[0]["job_id"])
    assert first_job["job_type"] == "workspace_repair"
    assert first_job["result"] is None
    with sessions() as db:
        payload = db.get(AgentJob, first_job["job_id"]).payload
    assert payload["request"]["provider"] == "ollama"
    assert payload["project_id"] == "project_" + "a" * 32
    assert payload["request"]["project_id"] == "project_" + "a" * 32
    assert payload["request"]["model"] == "qwen3.5:9b"
    assert payload["session_task"]["target_paths"] == ["main.py"]
    assert "tests/test_main.py" not in payload["session_task"]["target_paths"]
    assert payload["session_task_instructions"].startswith("Implement add")
    assert "Architecture decision: keep addition in main.py." in payload["session_task_instructions"]
    assert repository.get(session["session_id"])["tasks"][0]["attempts"] == 1
    assert asyncio.run(scheduler.schedule_next()) is False
    assert allocator.calls == 1

    async def repair_handler(payload):
        return {"status": "already_passing", "initial_test": {"status": "passed", "exit_code": 0}}

    worker = AgentJobWorker(
        jobs, engine=object(), workspace_repair_handler=repair_handler,
        development_session_repository=repository,
    )
    assert asyncio.run(worker.run_next())
    assert repository.get(session["session_id"])["tasks"][0]["status"] == "completed"
    assert asyncio.run(scheduler.schedule_next()) is True
    updated = repository.get(session["session_id"])
    assert updated["tasks"][1]["status"] == "queued"
    assert allocator.calls == 2
    engine.dispose()


def test_debug_repair_keeps_bounded_failure_diagnostics_and_targets_source_only(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'debug-context.db').as_posix()}")
    AgentJob.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Repair diagnostics")
    service.write_file(workspace["workspace_id"], "src/app.js", "module.exports = {};\n" + ("// context-budget fixture\n" * 500))
    service.write_file(workspace["workspace_id"], "tests/app.test.js", "// immutable test oracle\n")
    session = repository.create(workspace["workspace_id"], "Repair the implementation.", ["Validation works."], [
        {"task_id": "test", "title": "Run isolated tests", "task_type": "isolated_test",
         "target_paths": ["src/app.js", "tests/app.test.js"], "depends_on": []},
        {"task_id": "repair", "title": "Repair implementation", "task_type": "debug_repair",
         "target_paths": ["src/app.js", "tests/app.test.js"], "depends_on": ["test"]},
    ])
    configured, error = repository.configure_auto_run(session["session_id"], {
        "language": "javascript", "test_paths": ["src/app.js", "tests/app.test.js"],
        "source_paths": ["src/app.js"],
    }, max_attempts=2)
    assert error is None and configured
    job_id = "a" * 32
    assert repository.queue_task(session["session_id"], "test", job_id)
    assert repository.start_task(session["session_id"], "test", job_id)
    diagnostic = "AssertionError: expected task.title to equal the trimmed input"
    repository.finish_task(session["session_id"], "test", job_id, "completed", result={
        "task_type": "isolated_test", "initial_test": {"status": "failed", "output": diagnostic},
    })

    class Provider:
        async def is_available(self):
            return True

    class Providers:
        def get_provider(self, name):
            assert name == "ollama"
            return Provider()

        async def check_provider(self, name):
            assert name == "ollama"
            return {"available": True}

    class Allocator:
        class selection_policy_repository:
            @staticmethod
            def get_policy(owner_id):
                return {"selection_mode": "authorized_auto"}

        def __init__(self):
            self.calls = []

        def allocate(self, **kwargs):
            self.calls.append(kwargs)
            return {"status": "allocated", "candidate_count": 1,
                    "selected_model": {"model_id": "qwen3.5:9b", "provider": "ollama", "context_length": 4096}}

    runner = WorkspaceTestRunner()
    runner.settings = lambda language="python": ("docker", "sha256:" + "c" * 64, "host")
    allocator = Allocator()
    scheduler = DevelopmentTaskScheduler(repository, jobs, service, Providers(), allocator, runner)
    assert asyncio.run(scheduler.schedule_next()) is True
    queued = jobs.list_all(limit=1, offset=0, status="queued")[0]
    with sessions() as db:
        payload = db.get(AgentJob, queued["job_id"]).payload
    assert diagnostic in payload["session_task_instructions"]
    assert payload["session_task"]["target_paths"] == ["src/app.js"]
    assert "tests/app.test.js" not in payload["session_task"]["target_paths"]
    assert allocator.calls[0]["benchmark_category"] == "reasoning"
    engine.dispose()


def test_ineffective_repair_escalates_to_another_eligible_local_model(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'repair-escalation.db').as_posix()}")
    AgentJob.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Repair escalation")
    service.write_file(workspace["workspace_id"], "src/app.js", "module.exports = {};\n")
    service.write_file(workspace["workspace_id"], "tests/app.test.js", "require('../src/app.js');\n")
    session = repository.create(workspace["workspace_id"], "Repair the app.", [], [
        {"task_id": "test", "title": "Run tests", "task_type": "isolated_test",
         "target_paths": ["src/app.js", "tests/app.test.js"], "depends_on": []},
        {"task_id": "repair", "title": "Repair app", "task_type": "debug_repair",
         "target_paths": ["src/app.js"], "depends_on": ["test"]},
    ])
    configured, error = repository.configure_auto_run(session["session_id"], {
        "language": "javascript", "test_paths": ["src/app.js", "tests/app.test.js"],
        "source_paths": ["src/app.js"],
    }, max_attempts=2)
    assert error is None and configured
    assert repository.queue_task(session["session_id"], "test", "1" * 32)
    assert repository.start_task(session["session_id"], "test", "1" * 32)
    repository.finish_task(session["session_id"], "test", "1" * 32, "completed", result={
        "task_type": "isolated_test", "initial_test": {"status": "failed", "output": "AssertionError: failed"},
    })
    assert repository.queue_task(session["session_id"], "repair", "2" * 32)
    assert repository.start_task(session["session_id"], "repair", "2" * 32)
    repository.record_repair_diagnosis(session["session_id"], "repair", "2" * 32, {
        "failure_fingerprint": "f" * 64, "failure_category": "assertion",
        "repair_strategy": "minimal_behavior_preserving_patch", "diagnosis": "No change resolved it.",
        "model_id": "qwen3.5:9b",
    })
    repository.finish_task(session["session_id"], "repair", "2" * 32, "failed", result={
        "failure_fingerprint": "f" * 64, "repair_strategy": "minimal_behavior_preserving_patch",
        "repair_outcome": "unchanged", "model_id": "qwen3.5:9b",
    })

    class Provider:
        async def is_available(self):
            return True

    class Providers:
        def get_provider(self, name):
            assert name == "ollama"
            return Provider()

        async def check_provider(self, name):
            assert name == "ollama"
            return {"available": True}

    class Allocator:
        class selection_policy_repository:
            @staticmethod
            def get_policy(owner_id):
                return {"selection_mode": "authorized_auto"}

        def __init__(self):
            self.calls = []

        def allocate(self, **kwargs):
            self.calls.append(kwargs)
            model_id = "local-review-model" if kwargs.get("excluded_model_ids") else "qwen3.5:9b"
            return {"status": "allocated", "candidate_count": 1,
                    "selected_model": {"model_id": model_id, "provider": "ollama", "context_length": 4096}}

    allocator = Allocator()
    runner = WorkspaceTestRunner()
    runner.settings = lambda language="python": ("docker", "sha256:" + "d" * 64, "host")
    scheduler = DevelopmentTaskScheduler(repository, jobs, service, Providers(), allocator, runner)
    assert asyncio.run(scheduler.schedule_next()) is True
    queued = jobs.list_all(limit=1, offset=0, status="queued")[0]
    with sessions() as db:
        payload = db.get(AgentJob, queued["job_id"]).payload
    assert payload["allocation"]["model_id"] == "local-review-model"
    assert payload["repair_escalation"]["status"] == "alternate_local_model_selected"
    assert payload["diagnostic_analysis"]["category"] == "assertion"
    assert len(payload["diagnostic_analysis"]["fingerprint"]) == 64
    assert payload["repair_strategy"] == "trace_contract_and_all_callers"
    assert allocator.calls[-1]["excluded_model_ids"] == ["qwen3.5:9b"]
    engine.dispose()


def test_scheduler_reuses_approved_identical_outputs_for_overlapping_file_tasks(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'redundant-files.db').as_posix()}")
    AgentJob.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Overlapping tasks")
    session = repository.create(workspace["workspace_id"], "Build one file.", [], [
        {"task_id": "first", "title": "Generate file", "task_type": "file_generation",
         "target_paths": ["main.py"], "depends_on": []},
        {"task_id": "second", "title": "Implement file", "task_type": "implementation",
         "target_paths": ["main.py"], "depends_on": []},
    ])
    repository.configure_auto_run(session["session_id"], {
        "language": "python", "test_paths": [], "source_paths": ["main.py"],
    }, max_attempts=2)
    content = "VALUE = 1\n"
    proposal = service.propose_file_change(workspace["workspace_id"], "main.py", content)
    service.apply_file_change_proposal(workspace["workspace_id"], proposal["proposal_id"])
    job_id = "b" * 32
    assert repository.queue_task(session["session_id"], "second", job_id)
    assert repository.start_task(session["session_id"], "second", job_id)
    repository.finish_task(session["session_id"], "second", job_id, "completed", result={
        "task_type": "implementation", "proposals": [{
            "proposal_id": proposal["proposal_id"], "path": "main.py",
            "content_sha256": proposal["content_sha256"], "status": "proposed",
        }],
    })

    class UnusedProviders:
        def get_provider(self, _name):
            raise AssertionError("An identical approved output must not require inference.")

    class UnusedAllocator:
        def allocate(self, **_kwargs):
            raise AssertionError("An identical approved output must not allocate a model.")

    scheduler = DevelopmentTaskScheduler(
        repository, jobs, service, UnusedProviders(), UnusedAllocator(), WorkspaceTestRunner(),
    )
    assert asyncio.run(scheduler.schedule_next()) is False
    updated = repository.get(session["session_id"])
    assert next(task for task in updated["tasks"] if task["task_id"] == "first")["status"] == "completed"
    assert updated["logs"][-1]["event"] == "task_reused_approved_output"
    assert jobs.list_all(limit=10, offset=0, status="queued") == []
    engine.dispose()


def test_scheduler_queues_non_model_dependency_inspection_without_docker_and_persists_result(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'dependency-task.db').as_posix()}")
    AgentJob.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Dependency inspection task")
    session = repository.create(workspace["workspace_id"], "Inspect packages.", [], [
        {"task_id": "inspect", "title": "Inspect dependencies", "task_type": "dependency_inspection",
         "agent_role": "project_manager", "target_paths": [], "depends_on": []},
    ])
    repository.configure_auto_run(session["session_id"], {"test_paths": [], "source_paths": []}, 2)

    class UnusedProviders:
        def get_provider(self, name):
            raise AssertionError("Non-model inspection must not call a provider.")

    class UnusedAllocator:
        def allocate(self, **kwargs):
            raise AssertionError("Non-model inspection must not allocate a model.")

    runner = WorkspaceTestRunner()
    runner.settings = lambda: (_ for _ in ()).throw(AssertionError("Inspection must not require Docker."))
    scheduler = DevelopmentTaskScheduler(repository, jobs, service, UnusedProviders(), UnusedAllocator(), runner)
    assert asyncio.run(scheduler.schedule_next()) is True
    queued = jobs.list_all(limit=5, offset=0, status="queued")[0]
    assert queued["job_type"] == "workspace_development_task"
    with sessions() as db:
        payload = db.get(AgentJob, queued["job_id"]).payload
    assert payload["task_type"] == "dependency_inspection"

    async def inspect(_payload):
        return {"status": "completed", "dependency_inspection": {"languages": ["python"], "dependencies": []}}

    worker = AgentJobWorker(jobs, engine=object(), development_session_repository=repository,
                            workspace_task_handler=inspect)
    assert asyncio.run(worker.run_next()) is True
    completed = repository.get(session["session_id"])["tasks"][0]
    assert completed["status"] == "completed"
    assert completed["result"]["task_type"] == "dependency_inspection"
    engine.dispose()


def test_scheduler_allocates_local_model_for_file_generation_without_docker(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'file-generation.db').as_posix()}")
    AgentJob.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Generated project")
    session = repository.create(workspace["workspace_id"], "Generate a task module.", ["Tasks persist."], [{
        "task_id": "generate", "title": "Generate task module", "task_type": "file_generation",
        "agent_role": "developer", "target_paths": ["tasks.py"], "requirement_ids": ["R1"], "depends_on": [],
    }])
    repository.configure_auto_run(session["session_id"], {"test_paths": [], "source_paths": []}, 2)

    class Provider:
        async def is_available(self):
            return True

    class Providers:
        def get_provider(self, name):
            assert name == "ollama"
            return Provider()

        async def check_provider(self, name):
            assert name == "ollama"
            return {"available": True}

    class Allocator:
        class selection_policy_repository:
            @staticmethod
            def get_policy(owner_id):
                return {"selection_mode": "authorized_auto"}

        def allocate(self, **kwargs):
            assert kwargs["execution_scope"] == "local"
            assert kwargs["benchmark_category"] == "coding"
            return {"status": "allocated", "selected_model": {
                "model_id": "qwen3.5:9b", "provider": "ollama", "context_length": 4096,
            }}

    runner = WorkspaceTestRunner()
    runner.settings = lambda: (_ for _ in ()).throw(AssertionError("Code generation must not require Docker."))
    scheduler = DevelopmentTaskScheduler(repository, jobs, service, Providers(), Allocator(), runner)
    assert asyncio.run(scheduler.schedule_next()) is True
    queued = jobs.list_all(limit=5, offset=0, status="queued")[0]
    with sessions() as db:
        payload = db.get(AgentJob, queued["job_id"]).payload
    assert payload["job_type"] == "workspace_development_task"
    assert payload["task_type"] == "file_generation"
    assert payload["allocation"]["provider"] == "ollama"
    assert payload["session_task"]["target_paths"] == ["tasks.py"]
    engine.dispose()


def test_failed_development_task_reassigns_to_another_measured_local_model(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'task-model-reassignment.db').as_posix()}")
    AgentJob.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Task model reassignment")
    session = repository.create(workspace["workspace_id"], "Analyze requirements.", ["Tasks persist."], [{
        "task_id": "requirements", "title": "Analyze requirements", "task_type": "requirements_analysis",
        "agent_role": "architect", "target_paths": [], "requirement_ids": ["R1"], "depends_on": [],
    }])
    configured, error = repository.configure_auto_run(session["session_id"], {
        "language": "python", "test_paths": [], "source_paths": [],
    }, max_attempts=2)
    assert error is None and configured
    assert repository.queue_task(session["session_id"], "requirements", "previous-model-job")
    assert repository.start_task(session["session_id"], "requirements", "previous-model-job")
    repository.finish_task(session["session_id"], "requirements", "previous-model-job", "failed", result={
        "task_type": "requirements_analysis", "status": "failed",
        "model_id": "local:weak-output-model", "provider": "ollama",
        "error": "Local model returned no bounded planning result.",
    }, error="Local model returned no bounded planning result.")

    class Provider:
        async def is_available(self):
            return True

    class Providers:
        def get_provider(self, name):
            assert name == "ollama"
            return Provider()

        async def check_provider(self, name):
            assert name == "ollama"
            return {"available": True}

    class Allocator:
        class selection_policy_repository:
            @staticmethod
            def get_policy(owner_id):
                return {"selection_mode": "authorized_auto"}

        def __init__(self):
            self.calls = []

        def allocate(self, **kwargs):
            self.calls.append(kwargs)
            model_id = "local:measured-alternative" if kwargs.get("excluded_model_ids") else "local:weak-output-model"
            return {"status": "allocated", "candidate_count": 1, "selected_model": {
                "model_id": model_id, "provider": "ollama", "context_length": 4096,
            }}

    allocator = Allocator()
    scheduler = DevelopmentTaskScheduler(repository, jobs, service, Providers(), allocator, WorkspaceTestRunner())
    assert asyncio.run(scheduler.schedule_next()) is True
    queued = jobs.list_all(limit=1, offset=0, status="queued")[0]
    with sessions() as db:
        payload = db.get(AgentJob, queued["job_id"]).payload

    assert payload["allocation"]["model_id"] == "local:measured-alternative"
    assert payload["model_reassignment"]["status"] == "alternate_local_model_selected"
    assert payload["model_reassignment"]["from_model"] == "local:weak-output-model"
    assert allocator.calls[0]["excluded_model_ids"] == ["local:weak-output-model"]
    assert repository.get(session["session_id"])["tasks"][0]["model_attempt_history"][0]["model_id"] == "local:weak-output-model"
    assert repository.get(session["session_id"])["tasks"][0]["model_attempt_history"][0]["job_id"] == "previous-model-job"
    engine.dispose()


def test_scheduler_uses_prior_same_category_failure_for_model_reassignment(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'category-reassignment.db').as_posix()}")
    AgentJob.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Measured task reassignment")
    session = repository.create(workspace["workspace_id"], "Plan and build an application.", ["It works."], [
        {"task_id": "requirements", "title": "Analyze requirements",
         "task_type": "requirements_analysis", "agent_role": "project_manager",
         "requirement_ids": ["R1"], "depends_on": [], "max_attempts": 3},
        {"task_id": "architecture", "title": "Design architecture",
         "task_type": "architecture", "agent_role": "architect",
         "requirement_ids": ["R1"], "depends_on": ["requirements"]},
    ])
    configured, error = repository.configure_auto_run(session["session_id"], {
        "language": "python", "test_paths": [], "source_paths": [],
    }, max_attempts=3)
    assert error is None and configured

    for job_id, status, model_id in [
        ("reasoning-attempt-one", "failed", "local:weak-reasoner"),
        ("reasoning-attempt-two", "completed", "local:strong-reasoner"),
    ]:
        assert repository.queue_task(session["session_id"], "requirements", job_id)
        assert repository.start_task(session["session_id"], "requirements", job_id)
        repository.finish_task(session["session_id"], "requirements", job_id, status, result={
            "task_type": "requirements_analysis", "status": status,
            "model_id": model_id, "provider": "ollama",
        })

    class Provider:
        async def is_available(self):
            return True

    class Providers:
        def get_provider(self, name):
            assert name == "ollama"
            return Provider()

        async def check_provider(self, name):
            assert name == "ollama"
            return {"available": True}

    class Allocator:
        class selection_policy_repository:
            @staticmethod
            def get_policy(owner_id):
                return {"selection_mode": "authorized_auto"}

        def __init__(self):
            self.calls = []

        def allocate(self, **kwargs):
            self.calls.append(kwargs)
            return {"status": "allocated", "selected_model": {
                "model_id": "local:strong-reasoner", "provider": "ollama", "context_length": 4096,
            }}

    allocator = Allocator()
    scheduler = DevelopmentTaskScheduler(repository, jobs, service, Providers(), allocator, WorkspaceTestRunner())
    scheduled = asyncio.run(scheduler.schedule_next())
    assert scheduled, (repository.get(session["session_id"]), allocator.calls)
    queued = jobs.list_all(limit=1, offset=0, status="queued")[0]
    with sessions() as db:
        payload = db.get(AgentJob, queued["job_id"]).payload
    assert payload["task_type"] == "architecture"
    assert allocator.calls[0]["benchmark_category"] == "reasoning"
    assert allocator.calls[0]["excluded_model_ids"] == ["local:weak-reasoner"]
    assert payload["allocation"]["model_id"] == "local:strong-reasoner"
    assert payload["model_reassignment"]["status"] == "alternate_local_model_selected"
    assert payload["model_reassignment"]["from_model"] == "local:weak-reasoner"
    engine.dispose()


def test_scheduler_blocks_when_every_model_failed_a_proposed_repair(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'repair-verification-reassignment.db').as_posix()}")
    AgentJob.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Verified repair reassignment")
    service.write_file(workspace["workspace_id"], "Cargo.toml", "[package]\nname = \"tiny_tasks\"\nversion = \"0.1.0\"\nedition = \"2021\"\n")
    service.write_file(workspace["workspace_id"], "src/main.rs", "fn main() {}\n")
    service.write_file(workspace["workspace_id"], "tests/tests.rs", "#[test] fn compiler_gate() {}\n")
    session = repository.create(workspace["workspace_id"], "Repair the compiler failure.", ["The tests compile."], [{
        "task_id": "repair-cycle-2-debug", "title": "Repair the failed verification",
        "task_type": "debug_repair", "agent_role": "debugger",
        "target_paths": ["tests/tests.rs"], "depends_on": [], "max_attempts": 1,
        "repair_history": [
            {"stage": "diagnosed", "repair_outcome": "proposed", "model_id": "local:weak-repairer"},
            {"stage": "diagnosed", "repair_outcome": "proposed", "model_id": "local:weak-repairer"},
        ],
    }])
    configured, error = repository.configure_auto_run(session["session_id"], {
        "language": "rust", "test_paths": ["Cargo.toml", "tests/tests.rs"], "source_paths": ["src/main.rs"],
    }, max_attempts=1)
    assert error is None and configured

    class Provider:
        async def is_available(self):
            return True

    class Providers:
        def get_provider(self, name):
            assert name == "ollama"
            return Provider()

        async def check_provider(self, name):
            assert name == "ollama"
            return {"available": True}

    class Allocator:
        class selection_policy_repository:
            @staticmethod
            def get_policy(owner_id):
                return {"selection_mode": "authorized_auto"}

        def __init__(self):
            self.calls = []

        def allocate(self, **kwargs):
            self.calls.append(kwargs)
            if kwargs.get("excluded_model_ids"):
                return {"status": "no_eligible_model", "candidate_count": 0}
            return {"status": "allocated", "candidate_count": 2, "selected_model": {
                "model_id": "local:weak-repairer", "provider": "ollama", "context_length": 4096,
            }}

    allocator = Allocator()
    runner = WorkspaceTestRunner()
    runner.settings = lambda language=None: ("docker", "sha256:" + "a" * 64, "npipe://docker")
    scheduler = DevelopmentTaskScheduler(repository, jobs, service, Providers(), allocator, runner)
    scheduled = asyncio.run(scheduler.schedule_next())
    current = repository.get(session["session_id"])
    assert not scheduled
    assert len(allocator.calls) == 1
    assert allocator.calls[0]["excluded_model_ids"] == ["local:weak-repairer"]
    assert current["tasks"][0]["status"] == "pending"
    assert "no model was repeated" in current["tasks"][0]["error"]
    assert jobs.list_all(limit=10, offset=0, status="queued") == []
    engine.dispose()


def test_isolated_test_task_is_not_blocked_by_local_model_context_budget(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_OLLAMA_NUM_CTX", "4096")
    engine = create_engine(f"sqlite:///{(tmp_path / 'isolated-context.db').as_posix()}")
    AgentJob.__table__.create(engine)
    DevelopmentSession.__table__.create(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    jobs = AgentJobRepository(sessions)
    repository = DevelopmentSessionRepository(sessions)
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Large isolated test snapshot")
    service.write_file(workspace["workspace_id"], "tests/test_large.py", "# generated test data\n" + "x" * 20000)
    session = repository.create(workspace["workspace_id"], "Run isolated tests", [], [{
        "task_id": "test", "title": "Run tests", "task_type": "isolated_test",
        "agent_role": "tester", "target_paths": ["tests/test_large.py"], "depends_on": [],
    }])
    repository.configure_auto_run(session["session_id"], {
        "test_paths": ["tests/test_large.py"], "source_paths": [],
    }, 2)

    class UnusedProviders:
        def get_provider(self, _name):
            raise AssertionError("Isolated tests must not request model availability.")

    class UnusedAllocator:
        def allocate(self, **_kwargs):
            raise AssertionError("Isolated tests must not allocate a model.")

    runner = WorkspaceTestRunner()
    runner.settings = lambda: ("docker", "sha256:" + "b" * 64, "npipe://docker")
    scheduler = DevelopmentTaskScheduler(repository, jobs, service, UnusedProviders(), UnusedAllocator(), runner)
    assert asyncio.run(scheduler.schedule_next()) is True
    queued = jobs.list_all(limit=1, offset=0, status="queued")[0]
    with sessions() as db:
        payload = db.get(AgentJob, queued["job_id"]).payload
    assert payload["task_type"] == "isolated_test"
    engine.dispose()
