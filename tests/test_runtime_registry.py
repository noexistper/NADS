import asyncio
import tarfile
from io import BytesIO

import pytest

from app.workspaces.runtime_registry import RuntimeRegistry
from app.workspaces.service import WorkspaceService
from app.workspaces.test_runner import CommandResult, WorkspaceTestRunner
from app.api.workspaces import DevelopmentTaskSpec, _derive_execution_paths, _infer_runtime


IMAGE = "sha256:" + "c" * 64


@pytest.mark.parametrize(("paths", "expected"), [
    (["src/main.py", "tests/test_main.py"], "python"),
    (["src/main.js", "tests/main.test.js", "package.json"], "javascript"),
    (["src/main.ts", "tests/main.test.ts", "package.json"], "typescript"),
    (["src/lib.rs", "Cargo.toml", "Cargo.lock"], "rust"),
])
def test_project_runtime_is_inferred_from_plan_targets(paths, expected):
    assert _infer_runtime(paths) == expected


def test_execution_paths_follow_selected_runtime():
    tasks = [
        DevelopmentTaskSpec(task_id="impl", title="Implement", task_type="implementation",
                            target_paths=["src/main.ts", "tests/main.test.ts", "package.json"]),
    ]
    test_paths, source_paths = _derive_execution_paths(tasks)
    assert test_paths == ["src/main.ts", "tests/main.test.ts", "package.json"]
    assert source_paths == ["src/main.ts"]


@pytest.mark.parametrize("language", ["python", "javascript", "typescript", "rust"])
def test_registry_resolves_only_configured_digest_pinned_images(language):
    variable = {
        "python": "NADS_WORKSPACE_TEST_IMAGE",
        "javascript": "NADS_WORKSPACE_NODE_IMAGE",
        "typescript": "NADS_WORKSPACE_NODE_IMAGE",
        "rust": "NADS_WORKSPACE_RUST_IMAGE",
    }[language]
    runtime = RuntimeRegistry({variable: IMAGE}).resolve(language)
    assert runtime.name == language
    assert runtime.image == IMAGE


def test_local_runtime_inventory_config_is_loaded_without_env_or_secret_files():
    registry = RuntimeRegistry()
    assert registry.resolve("python").image == "sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14"
    assert registry.resolve("javascript").image == "sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202"
    assert registry.resolve("rust").image == "sha256:ee8a3230f0354f37138a93947f3e75893448215e160623e125340aa2da114b1d"


@pytest.mark.parametrize("language,variable", [
    ("javascript", "NADS_WORKSPACE_NODE_IMAGE"), ("typescript", "NADS_WORKSPACE_NODE_IMAGE"),
    ("rust", "NADS_WORKSPACE_RUST_IMAGE"),
])
def test_unconfigured_or_mutable_runtime_images_fail_closed(language, variable):
    with pytest.raises(RuntimeError, match=variable):
        RuntimeRegistry({variable: "node:latest"}).resolve(language)
    with pytest.raises(RuntimeError, match=variable):
        RuntimeRegistry({}).resolve(language)


def test_runtime_registry_loads_only_trusted_extension_specs_without_fixed_language_names():
    extension = {
        "extension_id": "runtime-private-lang-v1", "kind": "runtime", "state": "trusted",
        "metadata": {
            "language": "private-lang", "image": IMAGE,
            "source_suffixes": [".plx"], "test_suffixes": [".spec.plx"],
            "manifest_files": ["Project.plx"],
            "test_command": ["plx-test", "--offline"],
            "memory_mb": 384, "timeout_seconds": 75, "scratch_mb": 48,
        },
    }
    runtime = RuntimeRegistry({}, trusted_extensions=[extension]).resolve("PRIVATE-LANG")
    assert runtime.image == IMAGE
    assert runtime.source_suffixes == (".plx",)
    assert runtime.test_command == ("plx-test", "--offline")
    assert runtime.memory_mb == 384
    assert "private-lang" not in RuntimeRegistry({}).names()


def test_workspace_snapshot_selects_only_registered_custom_runtime_files(monkeypatch, tmp_path):
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Private language runtime")["workspace_id"]
    service.write_file(workspace_id, "Project.plx", "name = 'private'\n")
    service.write_file(workspace_id, "src/main.plx", "main()\n")
    service.write_file(workspace_id, "tests/main.spec.plx", "assert main()\n")
    service.write_file(workspace_id, "ignored.py", "raise RuntimeError()\n")
    extension = {
        "extension_id": "runtime-private-lang-v1", "kind": "runtime", "state": "trusted",
        "metadata": {
            "language": "private-lang", "image": IMAGE,
            "source_suffixes": [".plx"], "test_suffixes": [".spec.plx"],
            "manifest_files": ["Project.plx"], "test_command": ["plx-test"],
        },
    }
    runner = WorkspaceTestRunner()
    monkeypatch.setattr(runner, "_runtime_registry", lambda: RuntimeRegistry({}, [extension]))
    snapshot = runner.snapshot(
        service, workspace_id,
        ["Project.plx", "src/main.plx", "tests/main.spec.plx"],
        "private-lang",
    )
    with tarfile.open(fileobj=BytesIO(snapshot), mode="r:") as archive:
        assert archive.getnames() == ["Project.plx", "src/main.plx", "tests/main.spec.plx"]
    with pytest.raises(ValueError):
        runner.snapshot(service, workspace_id, ["ignored.py"], "private-lang")


def test_lifecycle_plan_inference_and_path_selection_accept_unknown_trusted_runtime():
    extension = {
        "extension_id": "runtime-private-plan-v1", "kind": "runtime", "state": "trusted",
        "metadata": {
            "language": "private-lang", "image": IMAGE,
            "source_suffixes": [".plx"], "test_suffixes": [".spec.plx"],
            "manifest_files": ["Project.plx"], "test_command": ["plx-test"],
        },
    }
    registry = RuntimeRegistry({}, [extension])
    tasks = [
        DevelopmentTaskSpec(task_id="implementation", title="Implement", task_type="implementation",
                            target_paths=["Project.plx", "src/main.plx"]),
        DevelopmentTaskSpec(task_id="test", title="Test", task_type="isolated_test",
                            target_paths=["tests/main.spec.plx"]),
    ]
    assert _infer_runtime([path for task in tasks for path in task.target_paths], registry) == "private-lang"
    selected_tests, selected_sources = _derive_execution_paths(tasks, registry)
    assert selected_tests == ["src/main.plx", "tests/main.spec.plx", "Project.plx"]
    assert selected_sources == ["src/main.plx"]


def test_javascript_snapshot_accepts_test_and_source_files_but_rejects_traversal(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_WORKSPACE_NODE_IMAGE", IMAGE)
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Node test")["workspace_id"]
    service.write_file(workspace_id, "src/task.js", "export const add = (a,b) => a+b;\n")
    service.write_file(workspace_id, "tests/task.test.js", "import test from 'node:test';\n")
    snapshot = WorkspaceTestRunner().snapshot(
        service, workspace_id, ["src/task.js", "tests/task.test.js"], "javascript",
    )
    with tarfile.open(fileobj=BytesIO(snapshot), mode="r:") as archive:
        assert archive.getnames() == ["src/task.js", "tests/task.test.js"]
    with pytest.raises(ValueError):
        WorkspaceTestRunner().snapshot(service, workspace_id, ["../task.js", "tests/task.test.js"], "javascript")


def test_typescript_runner_is_offline_digest_pinned_and_uses_strip_types(monkeypatch):
    runner = WorkspaceTestRunner()
    monkeypatch.setenv("NADS_WORKSPACE_NODE_IMAGE", IMAGE)
    monkeypatch.setattr(runner, "settings", lambda language="python": (
        "docker", IMAGE, "unix:///docker.sock",
    ))
    commands = []

    async def command(args, timeout, payload=None, output_limit=32000):
        commands.append((args, timeout, payload))
        return CommandResult(0, b"linux" if "info" in args else b"tests passed", False)

    monkeypatch.setattr(runner, "_command", command)
    files = {"tests/sum.test.ts": "import test from 'node:test';\n"}
    archive = BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as output:
        for path, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(path)
            info.size = len(data)
            output.addfile(info, BytesIO(data))
    result = asyncio.run(runner.run(archive.getvalue(), ".", language="typescript"))
    assert result["status"] == "passed"
    args = commands[-1][0]
    assert "--pull=never" in args and "--network=none" in args and "--cap-drop=ALL" in args
    script = args[-1]
    assert "--experimental-strip-types --test" in script


def test_rust_snapshot_requires_locked_manifest_and_runner_is_offline(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_WORKSPACE_RUST_IMAGE", IMAGE)
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Rust test")["workspace_id"]
    service.write_file(workspace_id, "Cargo.toml", "[package]\nname='demo'\nversion='0.1.0'\nedition='2021'\n")
    service.write_file(workspace_id, "Cargo.lock", "version = 3\n")
    service.write_file(workspace_id, "src/lib.rs", "#[test] fn works() {}\n")
    runner = WorkspaceTestRunner()
    snapshot = runner.snapshot(service, workspace_id, ["Cargo.toml", "Cargo.lock", "src/lib.rs"], "rust")
    commands = []
    monkeypatch.setattr(runner, "settings", lambda language="rust": ("docker", IMAGE, "unix:///docker.sock"))

    async def command(args, timeout, payload=None, output_limit=32000):
        commands.append((args, timeout))
        return CommandResult(0, b"linux" if "info" in args else b"test result: ok", False)

    monkeypatch.setattr(runner, "_command", command)
    result = asyncio.run(runner.run(snapshot, ".", language="rust"))
    assert result["status"] == "passed"
    args = commands[-1][0]
    assert "--pull=never" in args and "--network=none" in args
    assert "--memory=768m" in args and "--cpus=1" in args
    assert "cargo test --offline --locked --target-dir /scratch/target" in args[-1]
