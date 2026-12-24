import json
import asyncio
import os
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.workspaces as workspaces_api
from app.workspaces.dependencies import DependencyManager
from app.workspaces.service import WorkspaceNotFoundError, WorkspaceService
from app.database.dependency_environment_repository import DependencyEnvironmentRepository
from app.database.models.dependency_environment import DependencyEnvironment
from app.workspaces.test_runner import (
    CommandResult, TestRunnerUnavailable as RunnerUnavailable, WorkspaceTestRunner,
    DEPENDENCY_EGRESS_PROXY_BOOTSTRAP, dependency_proxy_target_allowed,
)


@pytest.mark.parametrize("line", [
    "requests>=2.31",
    "git+https://example.invalid/repo.git",
    "requests==2.31; python_version > '3.10'",
    "requests[security]==2.31",
    "-r other.txt",
])
def test_dependency_manager_rejects_unpinned_or_external_requirements(line):
    with pytest.raises(ValueError, match="exact pin"):
        DependencyManager().parse_requirements([line])


def test_dependency_manager_detects_languages_frameworks_and_pinned_dependencies(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Mixed project")["workspace_id"]
    service.write_file(workspace_id, "main.py", "")
    service.write_file(workspace_id, "requirements.txt", "fastapi==0.120.0\npytest==8.4.0\n")
    service.write_file(workspace_id, "package.json", json.dumps({
        "name": "sample", "dependencies": {"react": "19.0.0", "next": "15.0.0"},
    }))

    inventory = DependencyManager().inspect(service, workspace_id)

    assert inventory["languages"] == ["python", "javascript"]
    assert inventory["frameworks"] == ["FastAPI", "Next.js", "React"]
    assert [item["name"] for item in inventory["dependencies"]] == ["fastapi", "pytest"]
    assert inventory["reproducible"] is False
    assert inventory["reproducibility_by_language"]["python"] is True
    assert inventory["reproducibility_by_language"]["javascript"] is False
    assert inventory["external_downloads_enabled"] is False


def test_dependency_manager_inspects_javascript_and_rust_lockfiles_without_acquiring(tmp_path, monkeypatch):
    monkeypatch.setenv("NADS_WORKSPACE_NODE_IMAGE", "sha256:" + "c" * 64)
    monkeypatch.setenv("NADS_WORKSPACE_RUST_IMAGE", "sha256:" + "d" * 64)
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Multi-runtime manifests")["workspace_id"]
    service.write_file(workspace_id, "package.json", json.dumps({
        "dependencies": {"left-pad": "1.3.0"},
    }))
    service.write_file(workspace_id, "package-lock.json", json.dumps({
        "name": "demo", "lockfileVersion": 3, "packages": {
            "": {"name": "demo", "version": "1.0.0"},
            "node_modules/left-pad": {
                "version": "1.3.0", "resolved": "https://registry.npmjs.org/left-pad/-/left-pad-1.3.0.tgz",
                "integrity": "sha512-abc",
            },
        },
    }))
    service.write_file(workspace_id, "Cargo.toml", "[package]\nname='demo'\nversion='0.1.0'\n")
    service.write_file(workspace_id, "Cargo.lock", "version = 3\n[[package]]\nname='demo'\nversion='0.1.0'\n")
    inventory = DependencyManager().inspect(service, workspace_id)
    assert inventory["lockfiles"] == ["package-lock.json", "Cargo.lock"]
    assert inventory["runtime_images_configured"]["javascript"] is True
    assert inventory["runtime_images_configured"]["rust"] is True
    npm = next(item for item in inventory["ecosystem_dependencies"] if item.get("lockfile") == "package-lock.json")
    assert npm["resolved_host"] == "registry.npmjs.org" and npm["integrity_present"] is True
    assert inventory["reproducibility_by_language"]["javascript"] is True
    assert inventory["reproducibility_by_language"]["rust"] is True
    assert inventory["external_downloads_enabled"] is False


def test_dependency_manager_rejects_conflicting_python_manifests(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Conflicting manifests")["workspace_id"]
    service.write_file(workspace_id, "requirements.txt", "fastapi==0.100.0\n")
    service.write_file(workspace_id, "pyproject.toml", "[project]\ndependencies = ['fastapi==0.110.0']\n")

    with pytest.raises(ValueError, match="Conflicting exact pins"):
        DependencyManager().inspect(service, workspace_id)


def test_dependency_manifest_proposal_and_isolated_preinstalled_check(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "dependency-admin")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "dependency-viewer")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace_id = service.create("Python dependencies")["workspace_id"]
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    calls = []

    async def verify(dependencies, config_directory):
        calls.append((dependencies, config_directory))
        return {"status": "passed", "output": "all exact pins preinstalled"}

    monkeypatch.setattr(workspaces_api.workspace_test_runner, "settings", lambda: ("docker", "image", "host"))
    monkeypatch.setattr(workspaces_api.workspace_test_runner, "verify_dependencies", verify)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    client = TestClient(app)
    admin = {"Authorization": "Bearer dependency-admin"}
    viewer = {"Authorization": "Bearer dependency-viewer"}
    base = f"/api/v1/workspaces/{workspace_id}/dependencies"
    dependency_body = {"dependencies": [
        {"name": "requests", "version": "2.32.0"},
        {"name": "pydantic", "version": "2.11.0"},
    ]}

    assert client.post(f"{base}/manifest-proposals", headers=viewer, json=dependency_body).status_code == 403
    proposed = client.post(f"{base}/manifest-proposals", headers=admin, json=dependency_body)
    assert proposed.status_code == 200
    assert proposed.json()["status"] == "proposed"
    with pytest.raises(WorkspaceNotFoundError):
        service.read_file(workspace_id, "requirements.txt")
    proposal_id = proposed.json()["proposal_id"]
    assert service.get_file_change_proposal(workspace_id, proposal_id)["content"] == (
        "pydantic==2.11.0\nrequests==2.32.0\n"
    )

    applied = service.apply_file_change_proposal(workspace_id, proposal_id)
    assert applied["status"] == "applied"
    checked = client.post(f"{base}/check", headers=admin)
    assert checked.status_code == 200
    assert checked.json()["status"] == "passed"
    assert len(calls) == 1
    assert [item["name"] for item in calls[0][0]] == ["pydantic", "requests"]


def test_dependency_check_fails_closed_when_docker_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "dependency-admin")
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("No Docker")["workspace_id"]
    service.write_file(workspace_id, "requirements.txt", "requests==2.32.0\n")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(
        workspaces_api.workspace_test_runner,
        "settings",
        lambda: (_ for _ in ()).throw(workspaces_api.TestRunnerUnavailable("Docker not configured")),
    )
    app = FastAPI()
    app.include_router(workspaces_api.router)
    response = TestClient(app).post(
        f"/api/v1/workspaces/{workspace_id}/dependencies/check",
        headers={"Authorization": "Bearer dependency-admin"},
    )
    assert response.status_code == 503


def test_dependency_install_requires_explicit_approval_and_persists_hash_lock(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "dependency-admin")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace_id = service.create("Approved dependency env") ["workspace_id"]
    service.write_file(workspace_id, "requirements.txt", "requests==2.32.0\n")
    engine = create_engine(f"sqlite:///{(tmp_path / 'dependency-env.db').as_posix()}")
    DependencyEnvironment.__table__.create(engine)
    repository = DependencyEnvironmentRepository(sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "dependency_environment_repository", repository)
    monkeypatch.setattr(workspaces_api.workspace_test_runner, "settings", lambda: ("docker", "image", "host"))
    calls = []

    async def acquire(dependencies, volume_name, config_directory):
        calls.append((dependencies, volume_name, config_directory))
        return {
            "lock": [{
                "name": "requests", "version": "2.32.0", "wheel": "requests-2.32.0-py3-none-any.whl",
                "sha256": "a" * 64,
            }],
            "lock_sha256": "b" * 64,
        }

    monkeypatch.setattr(workspaces_api.workspace_test_runner, "acquire_dependencies", acquire)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    client = TestClient(app)
    admin = {"Authorization": "Bearer dependency-admin"}
    base = f"/api/v1/workspaces/{workspace_id}/dependencies"

    request = client.post(f"{base}/install-requests", headers=admin)
    assert request.status_code == 201
    pending = request.json()
    assert pending["status"] == "pending_approval"
    assert calls == []
    approved = client.post(
        f"{base}/environments/{pending['environment_id']}/approve", headers=admin,
    )

    assert approved.status_code == 200
    assert approved.json()["status"] == "ready"
    assert approved.json()["approved_at"]
    assert approved.json()["source"] == "https://pypi.org/simple"
    assert approved.json()["lock"][0]["sha256"] == "a" * 64
    assert approved.json()["lock_sha256"] == "b" * 64
    assert len(calls) == 1
    assert calls[0][0] == [{"name": "requests", "version": "2.32.0"}]
    engine.dispose()


def test_dependency_approval_rejects_manifest_changes_and_read_only_users(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "dependency-admin")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "dependency-viewer")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace_id = service.create("Stale dependency env")["workspace_id"]
    service.write_file(workspace_id, "requirements.txt", "requests==2.32.0\n")
    engine = create_engine(f"sqlite:///{(tmp_path / 'stale-env.db').as_posix()}")
    DependencyEnvironment.__table__.create(engine)
    repository = DependencyEnvironmentRepository(sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "dependency_environment_repository", repository)
    calls = []

    async def acquire(*args):
        calls.append(args)
        return []

    monkeypatch.setattr(workspaces_api.workspace_test_runner, "settings", lambda: ("docker", "image", "host"))
    monkeypatch.setattr(workspaces_api.workspace_test_runner, "acquire_dependencies", acquire)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    client = TestClient(app)
    base = f"/api/v1/workspaces/{workspace_id}/dependencies"
    pending = client.post(
        f"{base}/install-requests", headers={"Authorization": "Bearer dependency-admin"},
    ).json()
    approval_url = f"{base}/environments/{pending['environment_id']}/approve"

    viewer_approval = client.post(approval_url, headers={"Authorization": "Bearer dependency-viewer"})
    assert viewer_approval.status_code == 403
    service.write_file(workspace_id, "requirements.txt", "requests==2.31.0\n",
                       expected_sha256=service.read_file(workspace_id, "requirements.txt")["sha256"])
    stale = client.post(approval_url, headers={"Authorization": "Bearer dependency-admin"})
    assert stale.status_code == 409
    assert calls == []
    assert repository.get(pending["environment_id"])["status"] == "pending_approval"
    engine.dispose()


def test_dependency_acquisition_command_is_isolated_and_fixed_to_pypi(monkeypatch):
    runner = WorkspaceTestRunner()
    monkeypatch.setattr(runner, "settings", lambda: ("docker", "sha256:" + "b" * 64, "unix:///docker.sock"))
    lock = [{"name": "requests", "version": "2.32.0", "wheel": "requests-2.32.0-py3-none-any.whl", "sha256": "a" * 64}]
    acquisition = {"lock": lock, "lock_sha256": "b" * 64}
    calls = []

    async def command(args, timeout, payload=None, output_limit=32000):
        calls.append((args, timeout, payload, output_limit))
        if payload is not None:
            return CommandResult(0, json.dumps(acquisition).encode(), False)
        return CommandResult(0, b"", False)

    monkeypatch.setattr(runner, "_command", command)
    acquired = asyncio.run(runner.acquire_dependencies(
        [{"name": "requests", "version": "2.32.0"}], "nads-deps-" + "c" * 32, "empty-config",
    ))

    acquisition_call = next(call for call in calls if call[2] is not None)
    command_text = " ".join(acquisition_call[0])
    network_create = next(call[0] for call in calls if "network" in call[0] and "create" in call[0])
    proxy_command = next(call[0] for call in calls if "--detach" in call[0])
    assert acquired == acquisition
    assert "--internal" in network_create
    assert "--network=bridge" in proxy_command
    acquisition_network = next(arg for arg in acquisition_call[0] if arg.startswith("--network="))
    assert acquisition_network.startswith("--network=nads-egress-")
    assert acquisition_network != "--network=bridge"
    assert "--cap-drop=ALL" in command_text
    assert "--memory=256m" in command_text and "--cpus=1" in command_text
    assert "https://pypi.org/simple" in command_text
    assert "http://nads-dependency-proxy:3128" in command_text
    assert "--only-binary=:all:" in command_text
    assert "docker.sock" not in command_text.split("run", 1)[1]
    assert acquisition_call[1] == 180


@pytest.mark.parametrize(("host", "port", "allowed"), [
    ("pypi.org", 443, True), ("FILES.PYTHONHOSTED.ORG.", 443, True),
    ("pypi.org", 80, False), ("pypi.org.evil.invalid", 443, False),
    ("evil.invalid", 443, False), ("1.1.1.1", 443, False),
])
def test_dependency_egress_proxy_allows_only_exact_https_package_hosts(host, port, allowed):
    assert dependency_proxy_target_allowed(host, port) is allowed


def test_dependency_proxy_bootstrap_has_allowlist_and_rejects_private_resolved_addresses():
    assert "ALLOWED = ('pypi.org', 'files.pythonhosted.org')" in DEPENDENCY_EGRESS_PROXY_BOOTSTRAP
    assert "port == 443" in DEPENDENCY_EGRESS_PROXY_BOOTSTRAP
    assert "not ipaddress.ip_address(address[0]).is_global" in DEPENDENCY_EGRESS_PROXY_BOOTSTRAP
    compile(DEPENDENCY_EGRESS_PROXY_BOOTSTRAP, "<dependency-proxy>", "exec")


def test_dependency_acquisition_fails_closed_if_internal_network_cannot_be_created(monkeypatch):
    runner = WorkspaceTestRunner()
    monkeypatch.setattr(runner, "settings", lambda: ("docker", "sha256:" + "b" * 64, "unix:///docker.sock"))
    calls = []

    async def command(args, timeout, payload=None, output_limit=32000):
        calls.append(args)
        if "network" in args and "create" in args:
            return CommandResult(1, b"internal networks unavailable", False)
        return CommandResult(0, b"", False)

    monkeypatch.setattr(runner, "_command", command)
    with pytest.raises(RunnerUnavailable, match="internal dependency network"):
        asyncio.run(runner.acquire_dependencies(
            [{"name": "requests", "version": "2.32.0"}], "nads-deps-" + "c" * 32, "empty-config",
        ))
    assert not any(args[:2] == ["run", "--rm"] or "--detach" in args for args in calls)


@pytest.mark.skipif(
    os.getenv("NADS_RUN_DOCKER_SMOKE") != "1",
    reason="Requires an explicitly configured local Linux Docker engine and image.",
)
def test_live_dependency_egress_proxy_blocks_unapproved_destinations():
    runner = WorkspaceTestRunner()
    docker, image, host = runner.settings()
    cli = [docker, "--host", host]
    network = "nads-egress-test-" + uuid4().hex
    proxy = "nads-egress-proxy-test-" + uuid4().hex

    async def check():
        created = await runner._command(cli + ["network", "create", "--internal", network], timeout=10)
        assert created.exit_code == 0
        try:
            started = await runner._command(cli + [
                "run", "--detach", "--name", proxy, "--pull=never", "--network=bridge",
                "--read-only", "--user=65534:65534", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--pids-limit=32", "--memory=64m",
                "--memory-swap=64m", "--cpus=0.25", "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=1m",
                "--log-driver=none", "--entrypoint=python", image, "-I", "-B", "-c",
                DEPENDENCY_EGRESS_PROXY_BOOTSTRAP,
            ], timeout=10)
            assert started.exit_code == 0
            joined = await runner._command(
                cli + ["network", "connect", "--alias", "nads-dependency-proxy", network, proxy], timeout=10,
            )
            assert joined.exit_code == 0
            for _ in range(20):
                probe = await runner._command(cli + [
                    "exec", proxy, "python", "-I", "-c",
                    "import socket; s=socket.create_connection(('127.0.0.1',3128),timeout=1); s.sendall(b'GET /\\r\\n'); s.recv(64); s.close()",
                ], timeout=2)
                if probe.exit_code == 0:
                    break
                await asyncio.sleep(0.1)
            else:
                pytest.fail("proxy did not start")
            probe_source = r'''import socket
def response(target):
    s=socket.create_connection(('nads-dependency-proxy',3128),timeout=3)
    s.sendall(('CONNECT ' + target + ' HTTP/1.1' + chr(13) + chr(10) + 'Host: ' + target + chr(13) + chr(10) + chr(13) + chr(10)).encode())
    result=s.recv(256).split(bytes([13,10]),1)[0]
    s.close()
    return result
assert response('evil.invalid:443').startswith(b'HTTP/1.1 403'), response('evil.invalid:443')
assert response('pypi.org.evil.invalid:443').startswith(b'HTTP/1.1 403')
assert response('pypi.org:80').startswith(b'HTTP/1.1 403')
assert response('127.0.0.1:443').startswith(b'HTTP/1.1 403')
assert response('pypi.org:443').startswith(b'HTTP/1.1 200')
try:
    socket.create_connection(('1.1.1.1',443),timeout=1)
except OSError:
    pass
else:
    raise AssertionError('internal acquisition network allowed direct egress')
'''
            result = await runner._command(cli + [
                "run", "--rm", "--interactive", "--pull=never", f"--network={network}",
                "--read-only", "--user=65534:65534", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--pids-limit=32", "--memory=64m",
                "--memory-swap=64m", "--cpus=0.25", "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=1m",
                "--log-driver=none", "--entrypoint=python", image, "-I", "-B", "-c", probe_source,
            ], timeout=15, payload=b"")
            assert result.exit_code == 0, result.output.decode("utf-8", errors="replace")
        finally:
            await runner._command(cli + ["rm", "-f", proxy], timeout=10)
            await runner._command(cli + ["network", "rm", network], timeout=10)

    asyncio.run(check())


def test_dependency_environment_is_mounted_read_only_into_offline_test_runner(monkeypatch):
    runner = WorkspaceTestRunner()
    monkeypatch.setattr(runner, "settings", lambda: ("docker", "sha256:" + "b" * 64, "unix:///docker.sock"))
    calls = []

    async def command(args, timeout, payload=None, output_limit=32000):
        calls.append(args)
        if "info" in args:
            return CommandResult(0, b"linux", False)
        return CommandResult(0, b"1 test passed", False)

    monkeypatch.setattr(runner, "_command", command)
    result = asyncio.run(runner.run(
        b'{"tests/test_app.py":""}',
        "empty-config",
        dependency_volume="nads-deps-" + "d" * 32,
        dependency_lock_sha256="a" * 64,
    ))

    container_command = calls[1]
    assert result["status"] == "passed"
    assert "--network=none" in container_command
    assert "--cap-drop=ALL" in container_command
    assert f"--mount=type=volume,source=nads-deps-{'d' * 32},target=/wheelhouse,readonly" in container_command
    assert "--env=NADS_DEPENDENCY_LOCK_SHA256=" + "a" * 64 in container_command
