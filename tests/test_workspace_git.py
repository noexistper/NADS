import shutil

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import workspaces as workspaces_api
from app.workspaces.git import WorkspaceGitService
from app.workspaces.service import WorkspaceService


pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="Git executable is unavailable.")


def test_workspace_git_checkpoints_diff_and_safe_revert(tmp_path):
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Local Git project")
    workspace_id = workspace["workspace_id"]
    service.write_file(workspace_id, "main.py", "VALUE = 1\n")
    git = WorkspaceGitService(service)

    assert git.status(workspace_id)["initialized"] is False
    initialized = git.initialize(workspace_id)
    assert initialized["initialized"] is True
    assert all(not item["path"].startswith(".git/") for item in service.list_files(workspace_id))

    first = git.checkpoint(workspace_id, "Initial project files")
    original = service.read_file(workspace_id, "main.py")
    service.write_file(workspace_id, "main.py", "VALUE = 2\n", expected_sha256=original["sha256"])
    diff = git.diff(workspace_id)
    assert diff["paths"] == ["main.py"]
    assert "-VALUE = 1" in diff["diff"] and "+VALUE = 2" in diff["diff"]
    second = git.checkpoint(workspace_id, "Update value")
    assert second["commit"] != first["commit"]
    assert len(git.history(workspace_id, 10)) == 2

    reverted = git.rollback(workspace_id, second["commit"])
    assert reverted["commit"] not in {first["commit"], second["commit"]}
    assert service.read_file(workspace_id, "main.py")["content"] == "VALUE = 1\n"
    assert len(git.history(workspace_id, 10)) == 3
    (service._workspace_directory(workspace_id) / "main.py").unlink()
    deletion = git.checkpoint(workspace_id, "Remove main module")
    assert deletion["commit"] and git.status(workspace_id)["changes"] == []


def test_git_checkpoint_never_tracks_secret_files_and_refuses_dirty_revert(tmp_path):
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Secret-safe Git project")
    workspace_id = workspace["workspace_id"]
    service.write_file(workspace_id, "main.py", "VALUE = 1\n")
    git = WorkspaceGitService(service)
    git.initialize(workspace_id)
    (service._workspace_directory(workspace_id) / ".env").write_text("API_KEY=private\n", encoding="utf-8")
    checkpoint = git.checkpoint(workspace_id, "Safe project files")
    root = service._workspace_directory(workspace_id)
    tracked = git._run(root, ["ls-tree", "-r", "--name-only", checkpoint["commit"]]).splitlines()
    assert ".env" not in tracked
    current = service.read_file(workspace_id, "main.py")
    service.write_file(workspace_id, "main.py", "VALUE = 3\n", expected_sha256=current["sha256"])
    with pytest.raises(ValueError, match="clean workspace checkpoint"):
        git.rollback(workspace_id, checkpoint["commit"])


def test_git_checkpoint_rejects_newlines_and_git_init_is_not_repeatable(tmp_path):
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Git validation")
    git = WorkspaceGitService(service)
    git.initialize(workspace["workspace_id"])
    with pytest.raises(ValueError, match="already contains"):
        git.initialize(workspace["workspace_id"])
    with pytest.raises(ValueError, match="printable line"):
        git.checkpoint(workspace["workspace_id"], "unsafe\nsecond line")


def test_git_api_is_operator_protected_and_supports_local_checkpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "git-admin-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "git-reader-key")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Git API project")
    service.write_file(workspace["workspace_id"], "main.py", "VALUE = 1\n")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    base = f"/api/v1/workspaces/{workspace['workspace_id']}/git"
    with TestClient(app) as client:
        denied = client.post(f"{base}/init", headers={"Authorization": "Bearer git-reader-key"})
        admin = {"Authorization": "Bearer git-admin-key"}
        created = client.post(f"{base}/init", headers=admin)
        checkpoint = client.post(f"{base}/checkpoints", headers=admin, json={"message": "Reviewable start"})
    assert denied.status_code == 403
    assert created.status_code == 201 and created.json()["initialized"] is True
    assert checkpoint.status_code == 201
    assert checkpoint.json()["message"] == "Reviewable start"


def test_workspace_git_does_not_operate_on_a_parent_repository(tmp_path):
    parent = tmp_path / "project"
    parent.mkdir()
    import subprocess

    subprocess.run([shutil.which("git"), "init", str(parent)], capture_output=True, check=True)
    service = WorkspaceService(parent / "workspaces")
    workspace = service.create("Nested workspace")
    service.write_file(workspace["workspace_id"], "main.py", "VALUE = 1\n")
    git = WorkspaceGitService(service)
    assert git.status(workspace["workspace_id"])["initialized"] is False
    assert git.initialize(workspace["workspace_id"])["initialized"] is True
    assert git.checkpoint(workspace["workspace_id"], "Nested local checkpoint")["commit"]


def test_git_rejects_configured_external_content_filters(tmp_path):
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Filter protection")
    service.write_file(workspace["workspace_id"], "main.py", "VALUE = 1\n")
    git = WorkspaceGitService(service)
    git.initialize(workspace["workspace_id"])
    root = service._workspace_directory(workspace["workspace_id"])
    git._run(root, ["config", "--local", "filter.external.clean", "write-something"])
    with pytest.raises(ValueError, match="filters are not allowed"):
        git.checkpoint(workspace["workspace_id"], "Reject external filter")
