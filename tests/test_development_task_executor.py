import asyncio
import json
from types import SimpleNamespace

from app.orchestration.development_task_executor import (
    DevelopmentTaskExecutor,
    _parse_json_object,
    _runtime_test_scaffold_issues,
    _unwrap_single_file_text,
    _correct_esm_test_path_globals,
)
from app.workspaces.service import WorkspaceNotFoundError, WorkspaceService
from app.workspaces.test_runner import WorkspaceTestRunner


class Providers:
    def __init__(self, response, on_generate=None, usage=None):
        self.response = response
        self.on_generate = on_generate
        self.usage = usage or {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}
        self.calls = []

    async def generate(self, **kwargs):
        self.calls.append(kwargs)
        if self.on_generate:
            self.on_generate()
        response = self.response.pop(0) if isinstance(self.response, list) else self.response
        return SimpleNamespace(success=True, response=response, provider="ollama", model_id="qwen3.5:9b",
                               usage=self.usage)


def payload(workspace_id, task_type="implementation"):
    return {
        "workspace_id": workspace_id,
        "session_id": "session-id",
        "task_type": task_type,
        "session_task": {"task_id": "implement", "title": "Implement task CRUD", "description": "Persist tasks.",
                         "agent_role": "developer", "target_paths": ["tasks.py"]},
        "execution": {"test_paths": ["tests/test_tasks.py"], "source_paths": ["tasks.py"]},
        "objective": "Build a task manager.",
        "requirements": ["Create, list, and complete tasks."],
        "context": [],
        "allocation": {"model_id": "qwen3.5:9b"},
    }


def test_file_response_parser_accepts_fenced_or_trailing_json_but_not_truncation():
    expected = {"files": [{"path": "tasks.py", "content": "VALUE = 1"}]}
    encoded = json.dumps(expected)
    assert _parse_json_object(f"```json\n{encoded}\n```") == expected
    assert _parse_json_object(f"Model output:\n{encoded}\nDone.") == expected


def test_runtime_test_scaffold_validation_detects_unbound_foreign_and_mixed_apis():
    issues = _runtime_test_scaffold_issues("javascript", {
        "tests/missing.test.js": "describe('tasks', () => { it('works', () => {}); });",
        "tests/foreign.test.js": "Deno.test('works', () => {});",
        "tests/partial.test.js": "const { it } = require('node:test'); describe('tasks', () => { it('works', () => {}); });",
        "tests/mixed.test.js": "import { test } from 'node:test'; const x = require('../src/x.js'); test('x', () => {});",
        "tests/esm-path.test.js": "import { test } from 'node:test'; test('path', () => __dirname);",
    })
    assert len(issues) == 5
    assert any("not imported" in item["problem"] for item in issues)
    assert any("not bound" in item["problem"] for item in issues)
    assert any("Deno.test" in item["problem"] for item in issues)
    assert any("mixed" in item["problem"] for item in issues)
    assert any("ES modules" in item["problem"] for item in issues)
    assert _runtime_test_scaffold_issues("typescript", {
        "tests/tasks.test.ts": "import { test } from 'node:test'; test('ok', () => {});",
    }) == []


def test_esm_test_scaffold_path_globals_are_corrected_without_changing_assertions(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("ESM test path compatibility")
    source = (
        "import { test } from 'node:test';\n"
        "import assert from 'node:assert/strict';\n"
        "import path from 'node:path';\n"
        "test('keeps assertion', () => {\n"
        "  assert.equal(path.basename(__dirname), 'tests');\n"
        "});\n"
    )
    provider = Providers(json.dumps({"files": [{"path": "tests/tiny-tasks.test.ts", "content": source}]}))
    spec = payload(workspace["workspace_id"])
    spec["session_task"]["target_paths"] = ["tests/tiny-tasks.test.ts"]
    spec["execution"]["language"] = "typescript"
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "proposed"
    assert len(provider.calls) == 1
    saved = service.get_file_change_proposal(workspace["workspace_id"], result["proposals"][0]["proposal_id"])
    assert "fileURLToPath as __nadsFileURLToPath" in saved["content"]
    assert "dirname as __nadsDirname" in saved["content"]
    assert "path.basename(__dirname)" in saved["content"]
    assert "assert.equal" in saved["content"]
    assert not _runtime_test_scaffold_issues("typescript", {saved["path"]: saved["content"]})


def test_esm_test_scaffold_does_not_duplicate_existing_filename_binding():
    source = (
        "import { test } from 'node:test';\n"
        "const __filename = 'already-defined';\n"
        "test('path', () => __dirname);\n"
    )
    corrected = _correct_esm_test_path_globals("typescript", "tests/path.test.ts", source)
    assert "const __filename = 'already-defined';" in corrected
    assert corrected.count("const __filename") == 1
    assert "const __dirname = __nadsDirname(__filename);" in corrected


def test_file_generation_corrects_invalid_node_test_scaffold_before_proposal(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Node scaffold correction")
    initial = "describe('tasks', () => { it('works', () => {}); });\n"
    corrected = (
        "const { describe, it } = require('node:test');\n"
        "describe('tasks', () => { it('works', () => {}); });\n"
    )
    still_invalid = "describe('tasks', () => { it('works', () => {}); });\n"
    provider = Providers([
        json.dumps({"files": [{"path": "tests/tasks.test.js", "content": initial}]}),
        json.dumps({"files": [{"path": "tests/tasks.test.js", "content": still_invalid}]}),
        json.dumps({"files": [{"path": "tests/tasks.test.js", "content": corrected}]}),
    ])
    spec = payload(workspace["workspace_id"])
    spec["execution"]["language"] = "javascript"
    spec["session_task"]["target_paths"] = ["tests/tasks.test.js"]
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "proposed"
    assert len(provider.calls) == 3
    assert "Do not weaken" in provider.calls[1]["instructions"]
    assert "previous correction still failed" in provider.calls[2]["prompt"]
    assert result["proposals"][0]["path"] == "tests/tasks.test.js"


def test_invalid_node_test_scaffold_blocks_proposal_after_bounded_corrections(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Unresolved Node scaffold")
    invalid = "describe('tasks', () => { it('works', () => {}); });\n"
    provider = Providers([
        json.dumps({"files": [{"path": "tests/tasks.test.js", "content": invalid}]}),
        json.dumps({"files": [{"path": "tests/tasks.test.js", "content": invalid}]}),
        json.dumps({"files": [{"path": "tests/tasks.test.js", "content": invalid}]}),
    ])
    spec = payload(workspace["workspace_id"])
    spec["execution"]["language"] = "javascript"
    spec["session_task"]["target_paths"] = ["tests/tasks.test.js"]
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "failed"
    assert "tests/tasks.test.js" in result["error"]
    assert result["repair_outcome"] == "failed"
    assert not result.get("proposals")
    try:
        _parse_json_object('{"files": [')
        raise AssertionError("Truncated JSON must not be repaired implicitly.")
    except json.JSONDecodeError:
        pass


def test_file_generation_creates_reviewable_proposal_without_applying(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Proposal test")
    provider = Providers(json.dumps({"files": [{"path": "tasks.py", "content": "def create_task(title): return title\n"}]}))
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(payload(workspace["workspace_id"])))
    assert result["status"] == "proposed"
    assert result["proposals"][0]["path"] == "tasks.py"
    try:
        service.read_file(workspace["workspace_id"], "tasks.py")
        raise AssertionError("Generation must not apply its proposal.")
    except WorkspaceNotFoundError:
        pass
    assert provider.calls[0]["provider_name"] == "ollama"
    assert provider.calls[0]["record_history"] is False


def test_debug_repair_runs_persisted_diagnosis_then_focused_developer_proposal(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Two-stage repair")
    service.write_file(workspace["workspace_id"], "src/tasks.js", "exports.createTask = () => null;\n")
    service.write_file(workspace["workspace_id"], "tests/tasks.test.js", "require('../src/tasks.js');\n")
    diagnosis = json.dumps({"root_cause": "createTask returns null", "evidence": ["src/tasks.js:1"],
                            "affected_symbols": ["createTask"], "repair_plan": "Return a task."})
    replacement = "exports.createTask = (title) => ({ title: title.trim() });\n"
    provider = Providers([diagnosis, json.dumps({"files": [{"path": "src/tasks.js", "content": replacement}]})])

    class Sessions:
        def __init__(self):
            self.diagnoses = []

        def record_repair_diagnosis(self, session_id, task_id, job_id, record):
            self.diagnoses.append((session_id, task_id, job_id, record))
            return True

    sessions = Sessions()
    spec = payload(workspace["workspace_id"], "debug_repair")
    spec.update({
        "project_id": "project_" + "b" * 32,
        "job_id": "job-id",
        "execution": {"language": "javascript", "test_paths": ["tests/tasks.test.js"],
                      "source_paths": ["src/tasks.js"]},
        "session_task": {"task_id": "repair", "title": "Repair task API", "description": "Fix the failing test.",
                         "agent_role": "debugger", "target_paths": ["src/tasks.js"]},
        "diagnostic_analysis": {
            "language": "javascript", "category": "assertion", "fingerprint": "failure-hash",
            "summary": "AssertionError: createTask must return a task",
            "output_excerpt": "AssertionError: createTask must return a task", "locations": [],
        },
        "repair_strategy": "minimal_behavior_preserving_patch",
        "repair_context_paths": ["src/tasks.js", "tests/tasks.test.js"],
        "repair_history": [],
    })
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=sessions)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "proposed"
    assert result["failure_fingerprint"] == "failure-hash"
    assert result["repair_target_paths"] == ["src/tasks.js"]
    assert result["repair_role_usage"]["debugger"]["calls"] == 1
    assert result["repair_role_usage"]["developer"]["calls"] == 1
    assert sessions.diagnoses[0][2] == "job-id"
    assert "debugger stage" in provider.calls[0]["instructions"]
    assert "first branch taken" in provider.calls[0]["instructions"]
    assert "arguments cross the process boundary" in provider.calls[0]["instructions"]
    assert "Structured failed-test details" in provider.calls[0]["prompt"]
    assert "Debugger diagnosis" in provider.calls[1]["prompt"]
    assert "exact failing input" in provider.calls[1]["prompt"]
    assert "tests/tasks.test.js" in provider.calls[0]["prompt"]
    assert "node:test" in provider.calls[0]["prompt"]
    assert "package installs" in provider.calls[0]["prompt"]
    assert all(call["budget_scope_id"] == workspace["workspace_id"] for call in provider.calls)
    assert all(call["additional_budget_scope_ids"] == ["project_" + "b" * 32] for call in provider.calls)


def test_debug_repair_marks_unchanged_proposal_as_ineffective_and_changes_strategy(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Ineffective repair")
    original = "exports.createTask = () => null;\n"
    service.write_file(workspace["workspace_id"], "src/tasks.js", original)
    provider = Providers([
        json.dumps({"root_cause": "unresolved", "evidence": [], "affected_symbols": [], "repair_plan": "Inspect callers."}),
        json.dumps({"files": [{"path": "src/tasks.js", "content": original}]}),
    ])
    spec = payload(workspace["workspace_id"], "debug_repair")
    spec.update({
        "execution": {"language": "javascript", "test_paths": ["tests/tasks.test.js"], "source_paths": ["src/tasks.js"]},
        "session_task": {"task_id": "repair", "title": "Repair task API", "description": "Fix the failing test.",
                         "agent_role": "debugger", "target_paths": ["src/tasks.js"]},
        "diagnostic_analysis": {"language": "javascript", "category": "assertion", "fingerprint": "same-failure",
                                "summary": "AssertionError: expected task", "output_excerpt": "AssertionError: expected task"},
        "repair_history": [{"failure_fingerprint": "same-failure", "repair_outcome": "unchanged"}],
        "repair_strategy": "trace_contract_and_all_callers",
    })
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "failed"
    assert result["repair_outcome"] == "unchanged"
    assert "unchanged" in result["error"]
    assert "trace_contract_and_all_callers" in provider.calls[1]["prompt"]


def test_file_generation_marks_exact_noop_as_completed_without_proposal(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Idempotent file task")
    service.write_file(workspace["workspace_id"], "tasks.py", "VALUE = 1\n")
    current = service.read_file(workspace["workspace_id"], "tasks.py")
    provider = Providers(json.dumps({"files": [{"path": "tasks.py", "content": current["content"]}]}))
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(payload(workspace["workspace_id"])))
    assert result["status"] == "completed"
    assert result["unchanged_paths"] == ["tasks.py"]
    assert result.get("proposals") is None


def test_file_generation_rejects_unrequested_paths(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Invalid proposal")
    provider = Providers(json.dumps({"files": [{"path": ".env", "content": "x=y"}]}))
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(payload(workspace["workspace_id"])))
    assert result["status"] == "failed"
    assert result.get("proposals", []) == []


def test_file_generation_collapses_only_byte_identical_duplicate_paths(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Duplicate output normalization")
    content = "VALUE = 1\n"
    provider = Providers(json.dumps({"files": [
        {"path": "tasks.py", "content": content},
        {"path": "tasks.py", "content": content},
    ]}))
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(payload(workspace["workspace_id"])))
    assert result["status"] == "proposed"
    assert result["duplicate_identical_paths"] == ["tasks.py"]
    assert len(result["proposals"]) == 1


def test_file_generation_rejects_conflicting_duplicate_paths(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Conflicting output normalization")
    provider = Providers(json.dumps({"files": [
        {"path": "tasks.py", "content": "VALUE = 1\n"},
        {"path": "tasks.py", "content": "VALUE = 2\n"},
    ]}))
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(payload(workspace["workspace_id"])))
    assert result["status"] == "failed"
    assert "conflicting duplicate" in result["error"]


def test_file_generation_hash_guard_detects_workspace_change(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Concurrent edit")
    original = service.write_file(workspace["workspace_id"], "tasks.py", "OLD = True\n")

    def change_file():
        service.write_file(workspace["workspace_id"], "tasks.py", "OPERATOR_EDIT = True\n",
                           expected_sha256=original["sha256"])

    provider = Providers(json.dumps({"files": [{"path": "tasks.py", "content": "NEW = True\n"}]}), change_file)
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(payload(workspace["workspace_id"])))
    assert result["status"] == "failed"
    assert service.read_file(workspace["workspace_id"], "tasks.py")["content"] == "OPERATOR_EDIT = True\n"


def test_file_generation_completes_missing_paths_with_bounded_followup(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Multi-file proposal")
    body = [
        json.dumps({"files": [{"path": "tasks.py", "content": "VALUE = 1\n"}]}),
        json.dumps({"files": [{"path": "tests/test_tasks.py", "content": "def test_value(): assert True\n"}]}),
    ]
    provider = Providers(body)
    spec = payload(workspace["workspace_id"])
    spec["session_task"]["target_paths"] = ["tasks.py", "tests/test_tasks.py"]
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "proposed"
    assert {proposal["path"] for proposal in result["proposals"]} == {"tasks.py", "tests/test_tasks.py"}
    assert len(provider.calls) == 2
    assert result["usage"] == {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60,
                               "calls": 2, "provider": "ollama", "model_id": "qwen3.5:9b",
                               "api_cost_usd": 0.0, "cost_basis": "known_local_api_fee",
                               "estimated_tokens_reserved": 0}


def test_retried_multifile_task_uses_one_exact_path_per_model_call(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Per-file retry")
    spec = payload(workspace["workspace_id"])
    spec["session_task"]["attempts"] = 1
    spec["session_task"]["target_paths"] = ["tasks.py", "tests/test_tasks.py"]
    provider = Providers([
        json.dumps({"files": [{"path": "tasks.py", "content": "VALUE = 1\n"}]}),
        json.dumps({"files": [{"path": "tests/test_tasks.py", "content": "def test_value(): assert True\n"}]}),
    ])
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "proposed"
    assert len(provider.calls) == 2
    assert provider.calls[0]["format"]["properties"]["files"]["items"]["properties"]["path"]["enum"] == ["tasks.py"]
    assert provider.calls[1]["format"]["properties"]["files"]["items"]["properties"]["path"]["enum"] == ["tests/test_tasks.py"]
    assert len(result["proposals"]) == 2


def test_sequential_file_retry_corrects_conflicting_duplicate_output_once(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Conflicting retry output")
    spec = payload(workspace["workspace_id"])
    spec["session_task"]["attempts"] = 1
    spec["session_task"]["target_paths"] = ["src/main.rs", "tests/test_main.rs"]
    spec["execution"]["language"] = "rust"
    provider = Providers([
        json.dumps({"files": [
            {"path": "src/main.rs", "content": "fn main() {}\n"},
            {"path": "src/main.rs", "content": "fn main() { println!(\"conflict\"); }\n"},
        ]}),
        json.dumps({"files": [{"path": "src/main.rs", "content": "fn main() {}\n"}]}),
        json.dumps({"files": [{"path": "tests/test_main.rs", "content": "#[test] fn works() {}\n"}]}),
    ])
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "proposed"
    assert len(provider.calls) == 3
    assert "conflicting path content" in provider.calls[1]["prompt"]
    assert {item["path"] for item in result["proposals"]} == {"src/main.rs", "tests/test_main.rs"}


def test_sequential_file_retry_uses_raw_content_after_invalid_json(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Raw content retry")
    spec = payload(workspace["workspace_id"])
    spec["session_task"]["attempts"] = 1
    spec["session_task"]["target_paths"] = ["src/lib.rs", "Cargo.toml"]
    spec["execution"]["language"] = "rust"
    source = "pub fn title_is_valid(title: &str) -> bool { !title.trim().is_empty() }\n"
    provider = Providers([
        "{\"files\":[truncated",
        "```rust\n" + source + "```",
        json.dumps({"files": [{"path": "Cargo.toml", "content": "[package]\nname = \"tiny\"\nversion = \"0.1.0\"\nedition = \"2021\"\n"}]}),
    ])
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "proposed"
    assert len(provider.calls) == 3
    assert "plain text" in provider.calls[1]["prompt"]
    assert "format" not in provider.calls[1]
    saved = service.get_file_change_proposal(workspace["workspace_id"], result["proposals"][0]["proposal_id"])
    assert saved["content"] == source.rstrip("\n")
    assert _unwrap_single_file_text("```rust\nfn main() {}\n```") == "fn main() {}"


def test_file_generation_recovers_truncated_aggregate_json_per_target(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Truncated aggregate")
    provider = Providers([
        '{"files":[{"path":"one.py","content":"incomplete',
        json.dumps({"files": [{"path": "one.py", "content": "ONE = 1\n"}]}),
        json.dumps({"files": [{"path": "two.py", "content": "TWO = 2\n"}]}),
    ])
    spec = payload(workspace["workspace_id"])
    spec["session_task"]["target_paths"] = ["one.py", "two.py"]
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "proposed"
    assert {proposal["path"] for proposal in result["proposals"]} == {"one.py", "two.py"}
    assert len(provider.calls) == 3


def test_missing_single_file_completion_retries_as_raw_content(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Missing file raw completion")
    source = "pub fn validate_title(title: &str) -> bool { !title.trim().is_empty() }"
    provider = Providers(["{\"files\":[]}", "{invalid json", source])
    spec = payload(workspace["workspace_id"])
    spec["session_task"]["target_paths"] = ["src/lib.rs"]
    spec["execution"]["language"] = "rust"
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "proposed"
    assert len(provider.calls) == 3
    assert provider.calls[1].get("format")
    assert "raw plain text" in provider.calls[2]["prompt"]
    assert "format" not in provider.calls[2]
    saved = service.get_file_change_proposal(workspace["workspace_id"], result["proposals"][0]["proposal_id"])
    assert saved["content"] == source


def test_missing_file_prompt_bounds_large_related_generated_files(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace = service.create("Bounded missing file context")
    large_source = "pub fn generated() {}\n" + ("// generated context\n" * 500)
    provider = Providers([
        json.dumps({"files": [{"path": "src/lib.rs", "content": large_source}]}),
        json.dumps({"files": [{"path": "Cargo.toml", "content": "[package]\nname=\"tiny\"\nversion=\"0.1.0\"\nedition=\"2021\"\n"}]}),
    ])
    spec = payload(workspace["workspace_id"])
    spec["session_task"]["target_paths"] = ["src/lib.rs", "Cargo.toml"]
    spec["execution"]["language"] = "rust"
    executor = DevelopmentTaskExecutor(service, provider, WorkspaceTestRunner(), sessions=None)
    result = asyncio.run(executor.execute(spec))
    assert result["status"] == "proposed"
    assert "[excerpt truncated]" in provider.calls[1]["prompt"]
    assert len(provider.calls[1]["prompt"]) < 5000
