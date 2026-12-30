import json
import io
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.workspaces as workspaces_api
from app.schemas.execution import ExecutionResult
from app.workspaces.service import (
    WorkspaceConflictError,
    WorkspaceNotFoundError,
    WorkspaceService,
)


def test_workspace_creation_uses_unique_isolated_directories(tmp_path):
    service = WorkspaceService(tmp_path / "workspaces")

    first = service.create(
        "Project One",
        "A project brief.",
    )
    second = service.create("Project Two")

    assert first["workspace_id"] != second["workspace_id"]
    assert first["status"] == "initialized"
    assert first["description"] == "A project brief."

    first_path = service.root / first["workspace_id"]
    first_readme = first_path / "README.md"
    assert first_readme.read_text(encoding="utf-8").startswith(
        "# Project One\n\nA project brief."
    )
    assert json.loads(
        (first_path / ".nads" / "workspace.json").read_text(encoding="utf-8")
    )["workspace_id"] == first["workspace_id"]
    assert {item["workspace_id"] for item in service.list_all()} == {
        first["workspace_id"],
        second["workspace_id"],
    }
    assert not any(
        item.name.startswith(".creating-")
        for item in service.root.iterdir()
    )


def test_architecture_plans_are_new_reviewable_workspace_files(tmp_path):
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Plan Project")

    plan = service.save_plan(
        workspace_id=workspace["workspace_id"],
        contents="## Components\n\nUse a small API and database.",
        provider="ollama",
        model="test-model",
    )
    stored = service.get_plan(workspace["workspace_id"], plan["plan_id"])
    updated_workspace = service.get(workspace["workspace_id"])

    assert stored["contents"].startswith("# Architecture Plan")
    assert "Use a small API and database." in stored["contents"]
    assert updated_workspace["plan_count"] == 1
    assert updated_workspace["plans"][0]["plan_id"] == plan["plan_id"]


def test_workspace_file_updates_use_hashes_and_preserve_backups(tmp_path):
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("File Project")
    workspace_id = workspace["workspace_id"]

    created = service.write_file(
        workspace_id,
        "src/main.py",
        "print('first')\n",
    )
    assert created["created"] is True
    first_read = service.read_file(workspace_id, "src/main.py")
    assert first_read["sha256"] == created["sha256"]
    assert [file["path"] for file in service.list_files(workspace_id)] == [
        "README.md",
        "src/main.py",
    ]

    updated = service.write_file(
        workspace_id,
        "src/main.py",
        "print('second')\n",
        expected_sha256=first_read["sha256"],
    )
    assert updated["updated"] is True
    assert updated["backup_path"] is not None
    backup_path = service.root / updated["backup_path"]
    backup = json.loads(backup_path.read_text(encoding="utf-8"))
    assert backup["content"] == "print('first')\n"
    assert service.read_file(workspace_id, "src/main.py")["content"] == (
        "print('second')\n"
    )

    with pytest.raises(WorkspaceConflictError):
        service.write_file(
            workspace_id,
            "src/main.py",
            "print('stale update')\n",
            expected_sha256=first_read["sha256"],
        )
    assert service.read_file(workspace_id, "src/main.py")["content"] == (
        "print('second')\n"
    )


def test_workspace_file_paths_reject_traversal_secrets_and_platform_aliases(
    tmp_path,
):
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Safe Paths")
    invalid_paths = (
        "../outside.txt",
        "src/../outside.txt",
        ".nads/workspace.json",
        ".env.local",
        "src/CON.txt",
        "src/name.",
        "src/name ",
        "src/bad?.txt",
    )

    for relative_path in invalid_paths:
        with pytest.raises(ValueError):
            service.write_file(
                workspace["workspace_id"],
                relative_path,
                "not written",
            )


def test_file_change_proposals_wait_for_apply_and_detect_stale_files(tmp_path):
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Proposal Project")
    workspace_id = workspace["workspace_id"]
    original = service.read_file(workspace_id, "README.md")

    proposal = service.propose_file_change(
        workspace_id,
        "README.md",
        "# Reviewed Project\n",
        expected_sha256=original["sha256"],
    )
    review = service.get_file_change_proposal(workspace_id, proposal["proposal_id"])

    assert proposal["status"] == "proposed"
    assert "-# " in review["diff"] or "+# Reviewed Project" in review["diff"]
    assert review["content"] == "# Reviewed Project\n"
    assert service.read_file(workspace_id, "README.md")["sha256"] == original["sha256"]

    applied = service.apply_file_change_proposal(workspace_id, proposal["proposal_id"])
    assert applied["status"] == "applied"
    assert service.read_file(workspace_id, "README.md")["content"] == (
        "# Reviewed Project\n"
    )
    with pytest.raises(WorkspaceConflictError):
        service.apply_file_change_proposal(workspace_id, proposal["proposal_id"])

    second = service.propose_file_change(
        workspace_id,
        "README.md",
        "# Proposed Version\n",
        expected_sha256=applied["apply_result"]["sha256"],
    )
    current = service.read_file(workspace_id, "README.md")
    service.write_file(
        workspace_id,
        "README.md",
        "# Concurrent Edit\n",
        expected_sha256=current["sha256"],
    )
    with pytest.raises(WorkspaceConflictError):
        service.apply_file_change_proposal(workspace_id, second["proposal_id"])
    assert service.read_file(workspace_id, "README.md")["content"] == (
        "# Concurrent Edit\n"
    )


def test_workspace_change_proposal_api_requires_auth_and_explicit_apply(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("NADS_API_KEY", "workspace-test-key")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Proposal API Project")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    client = create_client()
    endpoint = f"/api/v1/workspaces/{workspace['workspace_id']}/proposals"
    payload = {
        "path": "src/main.py",
        "content": "print('reviewed')\n",
    }
    unauthorized = client.post(endpoint, json=payload)
    assert unauthorized.status_code == 401

    headers = {"Authorization": "Bearer workspace-test-key"}
    created = client.post(endpoint, headers=headers, json=payload)
    assert created.status_code == 200
    proposal = created.json()
    assert proposal["status"] == "proposed"
    assert service.read_file(workspace["workspace_id"], "README.md")
    with pytest.raises(WorkspaceNotFoundError):
        service.read_file(workspace["workspace_id"], "src/main.py")

    review = client.get(
        f"{endpoint}/{proposal['proposal_id']}",
        headers=headers,
    )
    applied = client.post(
        f"{endpoint}/{proposal['proposal_id']}/apply",
        headers=headers,
    )

    assert review.status_code == 200
    assert review.json()["content"] == payload["content"]
    assert applied.status_code == 200
    assert applied.json()["status"] == "applied"
    assert service.read_file(workspace["workspace_id"], "src/main.py")["content"] == (
        payload["content"]
    )


def test_workspace_file_api_requires_hash_to_replace_existing_file(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("NADS_API_KEY", "workspace-test-key")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Conflict API Project")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    client = create_client()
    endpoint = f"/api/v1/workspaces/{workspace['workspace_id']}/files/README.md"
    headers = {"Authorization": "Bearer workspace-test-key"}

    missing_hash = client.put(endpoint, headers=headers, json={"content": "new"})
    current = service.read_file(workspace["workspace_id"], "README.md")
    stale_hash = client.put(
        endpoint,
        headers=headers,
        json={
            "content": "new",
            "expected_sha256": "0" * 64,
        },
    )

    assert missing_hash.status_code == 409
    assert stale_hash.status_code == 409
    assert service.read_file(workspace["workspace_id"], "README.md") == current


def test_workspace_file_api_requires_safe_paths_and_authenticated_writes(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("NADS_API_KEY", "workspace-test-key")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("File API Project")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    client = create_client()
    endpoint = f"/api/v1/workspaces/{workspace['workspace_id']}/files/src/main.py"
    headers = {"Authorization": "Bearer workspace-test-key"}

    unauthorized = client.put(endpoint, json={"content": "print('test')"})
    assert unauthorized.status_code == 401

    created = client.put(
        endpoint,
        headers=headers,
        json={"content": "print('test')\n"},
    )
    assert created.status_code == 200
    assert created.json()["created"] is True

    read = client.get(endpoint, headers=headers)
    assert read.status_code == 200
    assert read.json()["content"] == "print('test')\n"

    secret_write = client.put(
        f"/api/v1/workspaces/{workspace['workspace_id']}/files/.env",
        headers=headers,
        json={"content": "NO_SECRET=written"},
    )
    assert secret_write.status_code == 400


def test_workspace_lookup_rejects_path_traversal_and_invalid_metadata(tmp_path):
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Project")

    with pytest.raises(WorkspaceNotFoundError):
        service.get("../outside")

    metadata_path = (
        service.root
        / workspace["workspace_id"]
        / ".nads"
        / "workspace.json"
    )
    metadata_path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        service.get(workspace["workspace_id"])


def create_client():
    app = FastAPI()
    app.include_router(workspaces_api.router)
    return TestClient(app)


def test_workspace_export_contains_project_files_but_excludes_metadata_and_secrets(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "workspace-export-key")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Exported project", "Safe export test.")
    service.write_file(workspace["workspace_id"], "src/main.py", "print('safe')\n")
    workspace_path = service.root / workspace["workspace_id"]
    (workspace_path / ".env").write_text("DO_NOT_EXPORT=secret", encoding="utf-8")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)

    response = create_client().get(
        f"/api/v1/workspaces/{workspace['workspace_id']}/export",
        headers={"Authorization": "Bearer workspace-export-key"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert set(archive.namelist()) == {"README.md", "src/main.py", "NADS_EXPORT_REPORT.txt"}
        assert archive.read("src/main.py").decode() == "print('safe')\n"
        assert "DO_NOT_EXPORT" not in archive.read("NADS_EXPORT_REPORT.txt").decode()


def test_delivery_report_is_generated_as_unapplied_proposal_only_for_validated_session(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "workspace-report-key")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Validated CLI", "A small JSON validation CLI.")
    service.write_file(workspace["workspace_id"], "main.py", "print('ready')\n")
    service.write_file(workspace["workspace_id"], "tests/test_cli.py", "# passing isolated test\n")
    service.save_plan(workspace["workspace_id"], "Use a small standard-library CLI.", "ollama", "qwen3.5:9b")
    session = {
        "session_id": "a" * 32,
        "workspace_id": workspace["workspace_id"],
        "status": "completed",
        "objective": "Build a JSON validation CLI.",
        "updated_at": "2026-12-23T12:00:00+00:00",
        "requirements": ["Reject malformed JSON."],
        "requirement_validation": [{
            "requirement_id": "R1", "text": "Reject malformed JSON.", "status": "validated",
            "task_ids": ["validate"],
            "evidence": [{
                "task_id": "validate", "job_id": "b" * 32, "test_status": "passed",
                "tested_paths": ["main.py", "tests/test_cli.py"], "repaired_paths": ["main.py"],
                "proposal_ids": ["c" * 32],
            }],
        }],
        "tasks": [{
            "task_id": "validate", "title": "Implement and validate the CLI", "status": "completed",
            "depends_on": [],
            "result": {"status": "proposed", "initial_test": {"status": "failed"},
                       "attempts": [{"status": "passed"}], "tested_paths": ["main.py", "tests/test_cli.py"]},
        }],
    }

    class SessionRepository:
        def get(self, session_id):
            return session if session_id == session["session_id"] else None

    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api, "development_session_repository", SessionRepository())
    client = create_client()
    response = client.post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/sessions/{session['session_id']}/delivery-report",
        headers={"Authorization": "Bearer workspace-report-key"},
    )

    assert response.status_code == 200
    assert "R1 — validated" in response.json()["report"]
    assert "python -m pip install -r requirements.txt" not in response.json()["report"]
    assert "python main.py" in response.json()["report"]
    assert "tests/test_cli.py" in response.json()["report"]
    proposal_id = response.json()["proposal"]["proposal_id"]
    with pytest.raises(WorkspaceNotFoundError):
        service.read_file(workspace["workspace_id"], "NADS_DELIVERY_REPORT.md")
    assert service.apply_file_change_proposal(workspace["workspace_id"], proposal_id)["status"] == "applied"


def test_delivery_report_refuses_session_with_unverified_requirements(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "workspace-report-key")
    workspace = WorkspaceService(tmp_path / "workspaces").create("Incomplete")

    class SessionRepository:
        def get(self, session_id):
            return {
                "session_id": session_id, "workspace_id": workspace["workspace_id"],
                "status": "validation_required", "tasks": [],
                "requirement_validation": [{"requirement_id": "R1", "status": "unverified"}],
            }

    monkeypatch.setattr(workspaces_api, "workspace_service", WorkspaceService(tmp_path / "workspaces"))
    monkeypatch.setattr(workspaces_api, "development_session_repository", SessionRepository())
    response = create_client().post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/sessions/{'d' * 32}/delivery-report",
        headers={"Authorization": "Bearer workspace-report-key"},
    )
    assert response.status_code == 409


def test_workspace_api_is_key_gated_and_uses_configured_workspace_root(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("NADS_API_KEY", "workspace-test-key")
    monkeypatch.setattr(
        workspaces_api,
        "workspace_service",
        WorkspaceService(tmp_path / "workspaces"),
    )
    client = create_client()

    unauthorized = client.post(
        "/api/v1/workspaces/",
        json={"name": "Project"},
    )
    assert unauthorized.status_code == 401

    headers = {"Authorization": "Bearer workspace-test-key"}
    created = client.post(
        "/api/v1/workspaces/",
        headers=headers,
        json={
            "name": "Local Project",
            "description": "A test workspace.",
        },
    )

    assert created.status_code == 200
    workspace_id = created.json()["workspace_id"]
    fetched = client.get(
        f"/api/v1/workspaces/{workspace_id}",
        headers=headers,
    )
    listed = client.get("/api/v1/workspaces/", headers=headers)

    assert fetched.status_code == 200
    assert fetched.json()["name"] == "Local Project"
    assert listed.status_code == 200
    assert listed.json()["count"] == 1


def test_workspace_plan_api_uses_mocked_provider_and_persists_plan(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("NADS_API_KEY", "workspace-test-key")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Plan API Project", "Build a local tool.")
    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            success=True,
            provider="ollama",
            model_id="test-model",
            response="## Architecture\n\nKeep the system modular.",
            execution_time_ms=8.0,
        )

    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(
        workspaces_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "ollama" else None,
    )
    monkeypatch.setattr(
        workspaces_api.provider_manager,
        "generate",
        fake_generate,
    )
    client = create_client()

    response = client.post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/plans",
        headers={"Authorization": "Bearer workspace-test-key"},
        json={
            "provider": "ollama",
            "model": "test-model",
            "requirements": "Include persistence and tests.",
        },
    )

    assert response.status_code == 200
    plan_id = response.json()["plan"]["plan_id"]
    assert service.get_plan(workspace["workspace_id"], plan_id)["contents"].endswith(
        "Keep the system modular.\n"
    )
    assert calls[0]["record_history"] is True
    assert "Include persistence and tests." in calls[0]["prompt"]


def test_workspace_generated_file_proposal_uses_mocked_provider_without_applying(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("NADS_API_KEY", "workspace-test-key")
    service = WorkspaceService(tmp_path / "workspaces")
    workspace = service.create("Generated File Project", "Build a tiny CLI.")
    plan = service.save_plan(
        workspace["workspace_id"],
        "Use a small Python command line entry point.",
        "ollama",
        "test-model",
    )
    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            success=True,
            provider="ollama",
            model_id="test-model",
            response="def main():\n    print('ready')\n",
            execution_time_ms=9.0,
        )

    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(
        workspaces_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "ollama" else None,
    )
    monkeypatch.setattr(workspaces_api.provider_manager, "generate", fake_generate)
    client = create_client()

    response = client.post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/proposals/generate",
        headers={"Authorization": "Bearer workspace-test-key"},
        json={
            "path": "src/main.py",
            "provider": "ollama",
            "model": "test-model",
            "instructions": "Implement the main entry point.",
            "plan_id": plan["plan_id"],
        },
    )

    assert response.status_code == 200
    proposal = service.get_file_change_proposal(
        workspace["workspace_id"],
        response.json()["proposal"]["proposal_id"],
    )
    assert proposal["content"] == "def main():\n    print('ready')\n"
    assert proposal["generator"] == {"provider": "ollama", "model": "test-model"}
    assert "Use a small Python command line entry point." in calls[0]["prompt"]
    assert calls[0]["record_history"] is True
    with pytest.raises(WorkspaceNotFoundError):
        service.read_file(workspace["workspace_id"], "src/main.py")

    apply_response = client.post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/proposals/"
        f"{proposal['proposal_id']}/apply",
        headers={"Authorization": "Bearer workspace-test-key"},
    )
    assert apply_response.status_code == 200
    assert apply_response.json()["status"] == "applied"
    assert service.read_file(workspace["workspace_id"], "src/main.py")[
        "content"
    ] == "def main():\n    print('ready')\n"


def test_project_generation_saves_plan_and_reviewable_proposals(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "workspace-test-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "workspace-viewer")
    service = WorkspaceService(tmp_path / "workspaces")
    calls = []

    async def generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            provider="ollama",
            model_id="test-model",
            response=json.dumps({
                "plan": "Build a local CLI with unit tests.",
                "files": [
                    {"path": "src/tool.py", "content": "VALUE = 42\n"},
                    {"path": "tests/test_tool.py", "content": "from src.tool import VALUE\n"},
                ],
            }),
        )

    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    monkeypatch.setattr(workspaces_api.provider_manager, "get_provider", lambda _: object())
    monkeypatch.setattr(workspaces_api.provider_manager, "generate", generate)
    client = create_client()
    request = {"name": "Local CLI", "description": "Create a tiny tool.",
               "provider": "ollama", "model": "test-model"}
    viewer = {"Authorization": "Bearer workspace-viewer"}
    admin = {"Authorization": "Bearer workspace-test-key"}
    assert client.post("/api/v1/workspaces/generate", json=request, headers=viewer).status_code == 403
    response = client.post("/api/v1/workspaces/generate", json=request, headers=admin)
    assert response.status_code == 201
    assert len(calls) == 1
    assert calls[0]["record_history"] is False
    assert calls[0]["max_output_tokens"] == 1200
    assert calls[0]["format"]["required"] == ["plan", "files"]
    assert calls[0]["options"] == {"temperature": 0}
    draft = response.json()
    workspace_id = draft["workspace"]["workspace_id"]
    assert draft["workspace"]["plan_count"] == 1
    path = f"/api/v1/workspaces/{workspace_id}/proposals"
    assert client.get(path, headers=viewer).status_code == 403
    proposals = client.get(path, headers=admin).json()["proposals"]
    assert {item["path"] for item in proposals} == {"src/tool.py", "tests/test_tool.py"}
    assert all(item["status"] == "proposed" for item in proposals)
    first = draft["proposals"][0]
    url = f"{path}/{first['proposal_id']}"
    assert client.get(url, headers=admin).json()["content"] == "VALUE = 42\n"
    with pytest.raises(WorkspaceNotFoundError):
        service.read_file(workspace_id, "src/tool.py")
    assert client.post(f"{url}/apply", headers=admin).status_code == 200
    assert service.read_file(workspace_id, "src/tool.py")["content"] == "VALUE = 42\n"


@pytest.mark.parametrize("paths", [
    ["src/tool.py", "../outside.py"],
    ["src/tool.py", "SRC/TOOL.py"],
    ["src", "src/tool.py"],
    [".env"],
])
def test_invalid_draft_never_publishes_workspace(tmp_path, paths):
    service = WorkspaceService(tmp_path / "workspaces")
    existing = service.create("Existing project")
    with pytest.raises(ValueError):
        service.create_project_proposal(
            "Invalid", "A brief", "A plan", [(path, "generated") for path in paths],
            "ollama", "test-model",
        )
    assert service.list_all() == [existing]
    assert [path.name for path in service.root.iterdir()] == [existing["workspace_id"]]


def test_workspace_checkpoint_restore_creates_reviewable_hash_guarded_proposals(
    monkeypatch, tmp_path,
):
    monkeypatch.setenv("NADS_API_KEY", "workspace-test-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "workspace-viewer")
    service = WorkspaceService(tmp_path / "workspaces")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    workspace = service.create("Checkpoint project")
    workspace_id = workspace["workspace_id"]
    service.write_file(workspace_id, "app.py", "VALUE = 1\n")
    service.write_file(workspace_id, "tests/test_app.py", "# selected test\n")
    client = create_client()
    admin = {"Authorization": "Bearer workspace-test-key"}
    viewer = {"Authorization": "Bearer workspace-viewer"}
    checkpoint_url = f"/api/v1/workspaces/{workspace_id}/checkpoints"

    request = {"label": "Passing baseline", "paths": ["app.py", "tests/test_app.py"]}
    assert client.post(checkpoint_url, headers=viewer, json=request).status_code == 403
    created = client.post(checkpoint_url, headers=admin, json=request)
    assert created.status_code == 201
    checkpoint = created.json()
    assert checkpoint["file_count"] == 2
    assert "content" not in checkpoint
    checkpoint_id = checkpoint["checkpoint_id"]
    assert client.get(checkpoint_url, headers=viewer).status_code == 403
    assert client.get(checkpoint_url, headers=admin).json()["count"] == 1

    current = service.read_file(workspace_id, "app.py")
    service.write_file(
        workspace_id, "app.py", "VALUE = 2\n", expected_sha256=current["sha256"],
    )
    restore_url = f"{checkpoint_url}/{checkpoint_id}/restore-proposals"
    assert client.post(restore_url, headers=viewer).status_code == 403
    restored = client.post(restore_url, headers=admin)
    assert restored.status_code == 200
    assert restored.json()["proposal_count"] == 1
    proposal = restored.json()["proposals"][0]
    assert service.get_file_change_proposal(
        workspace_id, proposal["proposal_id"],
    )["content"] == "VALUE = 1\n"
    assert service.read_file(workspace_id, "app.py")["content"] == "VALUE = 2\n"
    applied = client.post(
        f"/api/v1/workspaces/{workspace_id}/proposals/{proposal['proposal_id']}/apply",
        headers=admin,
    )
    assert applied.status_code == 200
    assert service.read_file(workspace_id, "app.py")["content"] == "VALUE = 1\n"
    assert service.read_file(workspace_id, "tests/test_app.py")["content"] == "# selected test\n"


def test_planner_dependency_normalization_drops_forward_cycle_and_unknown_edges():
    generated = {"tasks": [
        {"task_id": "first", "depends_on": ["second", "missing", "first"]},
        {"task_id": "second", "depends_on": ["first", "first"]},
    ]}
    corrected = workspaces_api._normalize_generated_dependencies(generated)
    assert corrected == 4
    assert generated["tasks"][0]["depends_on"] == []
    assert generated["tasks"][1]["depends_on"] == ["first"]


def test_runtime_repair_plan_targets_source_and_preserves_test_oracle_and_manifest():
    plan = workspaces_api.DevelopmentSessionCreateRequest(
        objective="Build Node task manager.", requirements=["Task titles are validated."], tasks=[
            {"task_id": "requirements", "title": "Analyze", "task_type": "requirements_analysis"},
            {"task_id": "implementation", "title": "Implement", "task_type": "implementation",
             "requirement_ids": ["R1"], "target_paths": ["src/app.js", "package.json"]},
            {"task_id": "tests", "title": "Test", "task_type": "isolated_test",
             "depends_on": ["implementation"], "target_paths": ["tests/app.test.js"]},
            {"task_id": "repair", "title": "Repair", "task_type": "debug_repair",
             "depends_on": ["tests"], "target_paths": ["src/app.js"]},
            {"task_id": "docs", "title": "Document", "task_type": "documentation",
             "target_paths": ["README.md"]},
        ],
    )
    repaired = workspaces_api._complete_incomplete_lifecycle_plan(plan)
    repair = next(task for task in repaired.tasks if task.task_type == "debug_repair")
    assert repair.target_paths == ["src/app.js"]
    assert "tests/app.test.js" not in repair.target_paths
    assert "package.json" not in repair.target_paths


def test_incomplete_rust_plan_adds_required_cargo_manifest_as_implementation_target():
    plan = workspaces_api.DevelopmentSessionCreateRequest.model_validate({
        "objective": "Build a tested Rust task manager.",
        "requirements": ["Task titles are validated."],
        "tasks": [
            {"task_id": "requirements", "title": "Analyze", "task_type": "requirements_analysis"},
            {"task_id": "architecture", "title": "Design", "task_type": "architecture",
             "depends_on": ["requirements"]},
            {"task_id": "implementation", "title": "Implement", "task_type": "implementation",
             "depends_on": ["architecture"], "requirement_ids": ["R1"],
             "target_paths": ["src/main.rs"]},
            {"task_id": "test", "title": "Test", "task_type": "isolated_test",
             "depends_on": ["implementation"], "requirement_ids": ["R1"],
             "target_paths": ["src/main.rs"]},
            {"task_id": "repair", "title": "Repair", "task_type": "debug_repair",
             "depends_on": ["test"], "target_paths": ["src/main.rs"]},
            {"task_id": "final_test", "title": "Verify", "task_type": "isolated_test",
             "depends_on": ["repair"], "requirement_ids": ["R1"],
             "target_paths": ["src/main.rs"]},
            {"task_id": "docs", "title": "Document", "task_type": "documentation",
             "depends_on": ["final_test"], "target_paths": ["README.md"]},
            {"task_id": "validate", "title": "Validate", "task_type": "requirement_validation",
             "depends_on": ["requirements", "architecture", "implementation", "test", "repair",
                            "final_test", "docs"]},
        ],
    })

    repaired = workspaces_api._complete_incomplete_lifecycle_plan(plan)
    workspaces_api._validate_lifecycle_plan(repaired)

    implementation = next(task for task in repaired.tasks if task.task_type == "implementation")
    assert "Cargo.toml" in implementation.target_paths


def test_lifecycle_repair_compacts_split_implementation_within_ten_task_bound():
    from app.api.workspaces import DevelopmentSessionCreateRequest, _complete_incomplete_lifecycle_plan

    plan = DevelopmentSessionCreateRequest.model_validate({
        "objective": "Build a tested Python task manager.",
        "requirements": ["Persist tasks and reject blank titles."],
        "tasks": [
            {"task_id": "requirements", "title": "Analyze requirements",
             "task_type": "requirements_analysis"},
            {"task_id": "architecture", "title": "Design architecture",
             "task_type": "architecture", "depends_on": ["requirements"]},
            {"task_id": "implementation_core", "title": "Implement task store",
             "description": "Persist task data in SQLite.",
             "task_type": "implementation", "depends_on": ["architecture"],
             "requirement_ids": ["R1"], "target_paths": ["task_manager.py"]},
            {"task_id": "implementation_tests", "title": "Implement tests",
             "description": "Test persistence and blank-title rejection.",
             "task_type": "implementation", "depends_on": ["implementation_core"],
             "requirement_ids": ["R1"], "target_paths": ["tests/test_task_manager.py"]},
            {"task_id": "dependencies", "title": "Inspect dependencies",
             "task_type": "dependency_inspection", "depends_on": ["architecture"]},
            {"task_id": "initial_test", "title": "Run tests",
             "task_type": "isolated_test", "depends_on": ["implementation_tests", "dependencies"],
             "requirement_ids": ["R1"], "target_paths": ["tests/test_task_manager.py"]},
            {"task_id": "repair", "title": "Repair failures",
             "task_type": "debug_repair", "depends_on": ["initial_test"],
             "target_paths": ["task_manager.py"]},
            {"task_id": "security", "title": "Review security",
             "task_type": "security_review", "depends_on": ["repair"]},
            {"task_id": "final_test", "title": "Verify repair",
             "task_type": "isolated_test", "depends_on": ["security"],
             "requirement_ids": ["R1"], "target_paths": ["tests/test_task_manager.py"]},
        ],
    })

    repaired = _complete_incomplete_lifecycle_plan(plan)
    workspaces_api._validate_lifecycle_plan(repaired)
    assert len(repaired.tasks) == 10
    implementations = [task for task in repaired.tasks if task.task_type == "implementation"]
    assert len(implementations) == 1
    assert set(implementations[0].target_paths) == {"task_manager.py", "tests/test_task_manager.py"}
    assert implementations[0].requirement_ids == ["R1"]
    assert "Persist task data in SQLite." in implementations[0].description
    assert "Test persistence and blank-title rejection." in implementations[0].description


def test_large_generation_task_splits_into_bounded_dependency_ordered_workers():
    from app.api.workspaces import DevelopmentSessionCreateRequest, _split_large_generation_tasks

    paths = ["Cargo.toml", "src/main.rs", "src/task.rs", "src/persistence.rs",
             "src/validation.rs", "tests/task.rs", "tests/persistence.rs"]
    plan = DevelopmentSessionCreateRequest.model_validate({
        "objective": "Build and test a Rust task manager.",
        "requirements": ["Persist tasks and validate titles."],
        "tasks": [
            {"task_id": "requirements", "title": "Analyze", "task_type": "requirements_analysis"},
            {"task_id": "architecture", "title": "Design", "task_type": "architecture",
             "depends_on": ["requirements"]},
            {"task_id": "implement", "title": "Implement all files", "task_type": "implementation",
             "depends_on": ["architecture"], "requirement_ids": ["R1"], "target_paths": paths},
            {"task_id": "test", "title": "Run tests", "task_type": "isolated_test",
             "depends_on": ["implement"], "requirement_ids": ["R1"], "target_paths": paths},
            {"task_id": "repair", "title": "Repair", "task_type": "debug_repair",
             "depends_on": ["test"], "target_paths": paths},
            {"task_id": "final_test", "title": "Verify", "task_type": "isolated_test",
             "depends_on": ["repair"], "requirement_ids": ["R1"], "target_paths": paths},
            {"task_id": "docs", "title": "Document", "task_type": "documentation",
             "depends_on": ["final_test"], "target_paths": ["README.md"]},
            {"task_id": "validate", "title": "Validate", "task_type": "requirement_validation",
             "depends_on": ["requirements", "architecture", "implement", "test", "repair",
                            "final_test", "docs"]},
        ],
    })

    split = _split_large_generation_tasks(plan)
    implementation = [task for task in split.tasks if task.task_type == "implementation"]
    initial_test = next(task for task in split.tasks if task.task_id == "test")
    assert [len(task.target_paths) for task in implementation] == [3, 3, 1]
    assert [path for task in implementation for path in task.target_paths] == paths
    assert set(implementation[1].depends_on) == {implementation[0].task_id, "architecture"}
    assert set(implementation[2].depends_on) == {implementation[1].task_id, "architecture"}
    assert set(initial_test.depends_on) >= {task.task_id for task in implementation}


def test_oversized_raw_implementation_paths_split_before_schema_validation():
    from app.api.workspaces import (
        DevelopmentSessionCreateRequest,
        _split_generated_implementation_targets,
        _split_large_generation_tasks,
        _validate_lifecycle_plan,
    )

    paths = [f"src/module_{index}.py" for index in range(10)] + ["tests/test_app.py"]
    generated = {
        "objective": "Build and test a Python application.",
        "requirements": ["The application is tested."],
        "tasks": [
            {"task_id": "requirements", "title": "Analyze", "task_type": "requirements_analysis"},
            {"task_id": "architecture", "title": "Design", "task_type": "architecture",
             "depends_on": ["requirements"]},
            {"task_id": "implement", "title": "Implement", "task_type": "implementation",
             "depends_on": ["architecture"], "requirement_ids": ["R1"], "target_paths": paths},
            {"task_id": "test", "title": "Test", "task_type": "isolated_test",
             "depends_on": ["implement"], "requirement_ids": ["R1"], "target_paths": ["tests/test_app.py"]},
            {"task_id": "repair", "title": "Repair", "task_type": "debug_repair",
             "depends_on": ["test"], "target_paths": paths[:-1]},
            {"task_id": "final_test", "title": "Final test", "task_type": "isolated_test",
             "depends_on": ["repair"], "requirement_ids": ["R1"], "target_paths": ["tests/test_app.py"]},
            {"task_id": "docs", "title": "Document", "task_type": "documentation",
             "depends_on": ["final_test"], "target_paths": ["README.md"]},
            {"task_id": "validate", "title": "Validate", "task_type": "requirement_validation",
             "depends_on": ["requirements", "architecture", "implement", "test", "repair",
                            "final_test", "docs"]},
        ],
    }

    _split_generated_implementation_targets(generated)
    plan = _split_large_generation_tasks(DevelopmentSessionCreateRequest.model_validate(generated))
    implementation = [task for task in plan.tasks if task.task_type == "implementation"]
    first_test = next(task for task in plan.tasks if task.task_id == "test")
    _validate_lifecycle_plan(plan)
    assert len(plan.tasks) == 10
    assert [len(task.target_paths) for task in implementation] == [4, 4, 3]
    assert [path for task in implementation for path in task.target_paths] == paths
    assert {task.task_id for task in implementation} <= set(first_test.depends_on)
