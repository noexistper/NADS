import asyncio
import json
import os
import tarfile
from io import BytesIO
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

import app.api.workspaces as workspaces_api
from app.schemas.execution import ExecutionResult
from app.workspaces.service import WorkspaceService
from app.workspaces.test_runner import CommandResult, WorkspaceTestRunner
from app.workspaces.runtime_registry import RuntimeSpec
from app.workspaces.test_runner import TestRunnerUnavailable as RunnerUnavailable


def test_runner_accepts_only_a_configured_local_docker_endpoint(monkeypatch, tmp_path):
    docker = tmp_path / ("docker.exe" if os.name == "nt" else "docker")
    docker.write_bytes(b"test executable placeholder")
    monkeypatch.setenv("NADS_WORKSPACE_DOCKER", str(docker))
    monkeypatch.setenv("NADS_WORKSPACE_TEST_IMAGE", "sha256:" + "a" * 64)
    local_host = (
        "npipe:////./pipe/dockerDesktopLinuxEngine"
        if os.name == "nt" else "unix:///var/run/docker.sock"
    )
    monkeypatch.setenv("NADS_WORKSPACE_DOCKER_HOST", local_host)

    assert WorkspaceTestRunner().settings() == (str(docker), "sha256:" + "a" * 64, local_host)

    monkeypatch.setenv("NADS_WORKSPACE_DOCKER_HOST", "tcp://remote.example:2375")
    with pytest.raises(RunnerUnavailable, match="local"):
        WorkspaceTestRunner().settings()


def test_runner_passes_snapshot_only_to_restricted_container(monkeypatch):
    runner = WorkspaceTestRunner()
    image = "sha256:" + "a" * 64
    monkeypatch.setattr(runner, "settings", lambda: ("docker", image, "local-socket"))
    calls = []

    async def command(args, timeout, payload=None):
        calls.append((args, payload))
        if "info" in args:
            return CommandResult(0, b"linux\n", False)
        return CommandResult(1, b"failed test", True)

    monkeypatch.setattr(runner, "_command", command)
    payload = b'{"tests/test_demo.py": "mock"}'
    result = asyncio.run(runner.run(payload, "mock-empty-config"))
    args, sent = calls[1]
    assert sent == payload
    assert image in args
    assert {"--pull=never", "--network=none", "--read-only", "--user=65534:65534",
            "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--pids-limit=64", "--memory=256m", "--cpus=1"} <= set(args)
    assert not any(arg.startswith(("--mount", "--volume", "--env", "--privileged")) for arg in args)
    assert result == {"status": "failed", "exit_code": 1,
                      "output": "failed test", "output_truncated": True}


def test_trusted_custom_runtime_uses_bounded_offline_container(monkeypatch):
    image = "sha256:" + "e" * 64
    runtime = RuntimeSpec(
        name="private-lang", image_environment="trusted-extension:runtime-x", image=image,
        source_suffixes=(".plx",), test_suffixes=(".spec.plx",),
        manifest_files=("Project.plx",), test_command=("plx-test", "--suite", "safe suite"),
        memory_mb=384, timeout_seconds=75, scratch_mb=48,
    )

    class Registry:
        def resolve(self, language):
            assert language == "private-lang"
            return runtime

    runner = WorkspaceTestRunner()
    monkeypatch.setattr(runner, "_runtime_registry", lambda: Registry())
    monkeypatch.setattr(runner, "settings", lambda language="python": ("docker", image, "local-socket"))
    archive = BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as output:
        data = b"test fixture"
        info = tarfile.TarInfo("tests/sample.spec.plx")
        info.size = len(data)
        output.addfile(info, BytesIO(data))
    calls = []

    async def command(args, timeout, payload=None, output_limit=32000):
        calls.append((args, timeout, payload))
        return CommandResult(0, b"linux" if "info" in args else b"passed", False)

    monkeypatch.setattr(runner, "_command", command)
    result = asyncio.run(runner.run(archive.getvalue(), ".", language="private-lang"))
    assert result["status"] == "passed"
    args, timeout, _ = calls[-1]
    assert timeout == 75
    assert "--pull=never" in args and "--network=none" in args
    assert "--cap-drop=ALL" in args and "--memory=384m" in args
    assert "plx-test --suite 'safe suite'" in args[-1]


def test_runner_removes_only_its_own_container_after_timeout(monkeypatch):
    runner = WorkspaceTestRunner()
    monkeypatch.setattr(runner, "settings", lambda: ("docker", "mock-image", "local-socket"))
    commands = []

    async def command(args, timeout, payload=None):
        commands.append(args)
        if "info" in args:
            return CommandResult(0, b"linux", False)
        if "run" in args:
            raise asyncio.TimeoutError
        return CommandResult(0, b"", False)

    monkeypatch.setattr(runner, "_command", command)
    assert asyncio.run(runner.run(b"{}", "mock-config"))["status"] == "timed_out"
    name = commands[1][commands[1].index("--name") + 1]
    assert commands[2][-3:] == ["rm", "-f", name]


def test_workspace_tests_require_operator_and_fail_closed_without_runtime(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "test-viewer")
    monkeypatch.delenv("NADS_WORKSPACE_DOCKER", raising=False)
    monkeypatch.delenv("NADS_WORKSPACE_TEST_IMAGE", raising=False)
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Test project")["workspace_id"]
    service.write_file(workspace_id, "tests/test_demo.py", "# simulated")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    client = TestClient(app)
    url = f"/api/v1/workspaces/{workspace_id}/test-runs"
    body = {"paths": ["tests/test_demo.py"]}
    admin = {"Authorization": "Bearer test-admin"}
    assert client.post(url, json=body, headers={"Authorization": "Bearer test-viewer"}).status_code == 403
    assert client.post(url, json=body, headers=admin).status_code == 503
    runner = WorkspaceTestRunner()
    payload = runner.snapshot(service, workspace_id, body["paths"])
    assert json.loads(payload) == {"tests/test_demo.py": "# simulated"}
    with pytest.raises(ValueError):
        runner.snapshot(service, workspace_id, ["tests/test_demo.py", ".env"])


def test_repair_retests_each_candidate_and_saves_only_passing_proposal(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Repair project")["workspace_id"]
    service.write_file(workspace_id, "tool.py", "VALUE = 1\n")
    service.write_file(workspace_id, "tests/test_tool.py", "# mock test contents")
    runner = WorkspaceTestRunner()
    snapshots = []

    async def run(payload, config_directory):
        files = json.loads(payload)
        snapshots.append(files)
        passed = files["tool.py"] == "VALUE = 3\n"
        return {"status": "passed" if passed else "failed",
                "exit_code": 0 if passed else 1,
                "output": f"Test result from run {len(snapshots)}", "output_truncated": False}

    calls = []

    async def generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            provider="ollama", model_id="mock",
            response=json.dumps({"files": [{
                "path": "tool.py", "content": f"VALUE = {len(calls) + 1}\n",
            }]}),
        )

    monkeypatch.setattr(runner, "settings", lambda: ("mock-docker", "mock-image", "mock-host"))
    monkeypatch.setattr(runner, "run", run)
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "workspace_test_runner", runner)
    monkeypatch.setattr(workspaces_api.provider_manager, "get_provider", lambda _: object())
    monkeypatch.setattr(workspaces_api.provider_manager, "generate", generate)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    response = TestClient(app).post(
        f"/api/v1/workspaces/{workspace_id}/test-runs/repair",
        headers={"Authorization": "Bearer test-admin"},
        json={"paths": ["tool.py", "tests/test_tool.py"], "path": "tool.py",
              "provider": "ollama", "model": "mock"},
    )
    assert response.status_code == 200
    report = response.json()
    assert report["status"] == "proposed"
    assert [attempt["status"] for attempt in report["attempts"]] == ["failed", "passed"]
    assert [files["tool.py"] for files in snapshots] == ["VALUE = 1\n", "VALUE = 2\n", "VALUE = 3\n"]
    assert all(files["tests/test_tool.py"] == "# mock test contents" for files in snapshots)
    assert all(not call["record_history"] for call in calls)
    assert "Test result from run 2" in calls[1]["prompt"]
    assert calls[0]["format"] == "json"
    assert service.read_file(workspace_id, "tool.py")["content"] == "VALUE = 1\n"
    proposal = service.get_file_change_proposal(workspace_id, report["proposal"]["proposal_id"])
    assert proposal["content"] == "VALUE = 3\n"


def test_multi_file_repair_saves_all_files_only_after_joint_pass(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Multi-file repair")["workspace_id"]
    service.write_file(workspace_id, "left.py", "def left(value): return value\n")
    service.write_file(workspace_id, "right.py", "def right(value): return value\n")
    service.write_file(workspace_id, "tests/test_pair.py", "# selected tests\n")
    runner = WorkspaceTestRunner()
    snapshots = []

    async def run(payload, config_directory):
        files = json.loads(payload)
        snapshots.append(files)
        passed = (
            files["left.py"] == "def left(value): return value + 1\n"
            and files["right.py"] == "def right(value): return value * 2\n"
        )
        return {
            "status": "passed" if passed else "failed",
            "exit_code": 0 if passed else 1,
            "output": "both files must be repaired",
            "output_truncated": False,
        }

    async def generate(**kwargs):
        assert kwargs["record_history"] is False
        assert "left.py" in kwargs["prompt"] and "right.py" in kwargs["prompt"]
        return ExecutionResult(
            provider="ollama",
            model_id="mock",
            response=json.dumps({"files": [
                {"path": "left.py", "content": "def left(value): return value + 1\n"},
                {"path": "right.py", "content": "def right(value): return value * 2\n"},
            ]}),
        )

    monkeypatch.setattr(runner, "settings", lambda: ("mock-docker", "mock-image", "mock-host"))
    monkeypatch.setattr(runner, "run", run)
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "workspace_test_runner", runner)
    monkeypatch.setattr(workspaces_api.provider_manager, "get_provider", lambda _: object())
    monkeypatch.setattr(workspaces_api.provider_manager, "generate", generate)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    response = TestClient(app).post(
        f"/api/v1/workspaces/{workspace_id}/test-runs/repair",
        headers={"Authorization": "Bearer test-admin"},
        json={
            "paths": ["left.py", "right.py", "tests/test_pair.py"],
            "path": "left.py",
            "paths_to_repair": ["left.py", "right.py"],
            "provider": "ollama",
            "model": "mock",
        },
    )
    assert response.status_code == 200
    report = response.json()
    assert report["status"] == "proposed"
    assert report["proposal"] is None
    assert {item["path"] for item in report["proposals"]} == {"left.py", "right.py"}
    assert len(snapshots) == 2
    assert service.read_file(workspace_id, "left.py")["content"] == "def left(value): return value\n"
    assert service.read_file(workspace_id, "right.py")["content"] == "def right(value): return value\n"


@pytest.mark.skipif(
    os.getenv("NADS_RUN_DOCKER_SMOKE") != "1",
    reason="Requires an explicitly configured local Linux Docker engine and image.",
)
def test_live_docker_workspace_isolation(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_TEST_HOST_MARKER", "not available inside the container")
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Isolation smoke test")["workspace_id"]
    service.write_file(
        workspace_id,
        "tests/test_isolation.py",
        """import os
import socket
import unittest
from pathlib import Path


class Isolation(unittest.TestCase):
    def test_container_boundary(self):
        self.assertNotEqual(os.getuid(), 0)
        self.assertNotIn("NADS_TEST_HOST_MARKER", os.environ)
        self.assertEqual({name for _, name in socket.if_nameindex()}, {"lo"})
        root_mount = next(
            row.split() for row in Path("/proc/self/mountinfo").read_text().splitlines()
            if row.split()[4] == "/"
        )
        self.assertIn("ro", root_mount[5].split(","))
        self.assertFalse(Path("/var/run/docker.sock").exists())
""",
    )
    runner = WorkspaceTestRunner()
    payload = runner.snapshot(service, workspace_id, ["tests/test_isolation.py"])
    with TemporaryDirectory(prefix="nads-docker-smoke-") as config_directory:
        result = asyncio.run(runner.run(payload, config_directory))
    assert result["status"] == "passed", result
    assert "Ran 1 test" in result["output"]


@pytest.mark.skipif(
    os.getenv("NADS_RUN_DOCKER_SMOKE") != "1",
    reason="Requires explicitly configured local Docker and preloaded Node/Rust images.",
)
@pytest.mark.parametrize("language", ["javascript", "typescript", "rust"])
def test_live_registered_language_runtime(language, tmp_path):
    service = WorkspaceService(tmp_path)
    workspace_id = service.create(f"{language} runtime smoke")["workspace_id"]
    if language == "javascript":
        files = {
            "src/math.js": "exports.add = (a, b) => a + b;\n",
            "tests/math.test.js": (
                "const test = require('node:test'); const assert = require('node:assert/strict'); "
                "const { add } = require('../src/math.js'); "
                "test('adds', () => assert.equal(add(2, 3), 5));\n"
            ),
        }
        paths = list(files)
    elif language == "typescript":
        files = {
            "src/math.ts": "export function add(a: number, b: number): number { return a + b; }\n",
            "tests/math.test.ts": (
                "import test from 'node:test'; import assert from 'node:assert/strict'; "
                "import { add } from '../src/math.ts'; "
                "test('adds', () => assert.equal(add(2, 3), 5));\n"
            ),
        }
        paths = list(files)
    else:
        files = {
            "Cargo.toml": "[package]\nname = 'nads_runtime_smoke'\nversion = '0.1.0'\nedition = '2021'\n",
            "src/lib.rs": "#[test]\nfn adds() { assert_eq!(2 + 3, 5); }\n",
        }
        paths = list(files)
    for path, content in files.items():
        service.write_file(workspace_id, path, content)
    runner = WorkspaceTestRunner()
    snapshot = runner.snapshot(service, workspace_id, paths, language)
    with TemporaryDirectory(prefix=f"nads-{language}-docker-smoke-") as config_directory:
        result = asyncio.run(runner.run(snapshot, config_directory, language=language))
    assert result["status"] == "passed", result
