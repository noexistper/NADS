from app.workspaces.context import WorkspaceContextRetriever
from app.workspaces.service import WorkspaceService
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api import workspaces as workspaces_api


def test_context_retrieval_ranks_relevant_safe_files_and_respects_budget(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Context retrieval")['workspace_id']
    service.write_file(workspace_id, "src/auth_config.py", "AUTH_MODE = 'local'\n" * 40)
    service.write_file(workspace_id, "docs/unrelated.md", "Unrelated documentation.\n")
    result = WorkspaceContextRetriever(max_files=3, max_file_chars=300).retrieve(
        service, workspace_id, "auth config", max_chars=220,
    )
    assert [item["path"] for item in result["files"]] == ["src/auth_config.py"]
    assert result["characters"] <= 220
    assert len(result["files"][0]["sha256"]) == 64
    assert all(item["path"] != ".env" for item in result["files"])


def test_context_retrieval_can_exclude_files_already_in_task_snapshot(tmp_path):
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("Context exclusion")['workspace_id']
    service.write_file(workspace_id, "src/calculator.py", "def add(a, b): return a + b\n")
    result = WorkspaceContextRetriever().retrieve(
        service, workspace_id, "calculator addition", {"src/calculator.py", "README.md"},
    )
    assert result["files"] == []


def test_context_api_uses_operator_auth_and_returns_file_hashes(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    service = WorkspaceService(tmp_path)
    workspace_id = service.create("API context")['workspace_id']
    service.write_file(workspace_id, "src/cache_store.py", "CACHE_ENABLED = True\n")
    monkeypatch.setattr(workspaces_api, "workspace_service", service)
    app = FastAPI()
    app.include_router(workspaces_api.router)
    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/workspaces/{workspace_id}/context",
            headers={"Authorization": "Bearer test-admin"},
            json={"query": "cache store", "max_chars": 500},
        )
    assert response.status_code == 200
    assert response.json()["files"][0]["path"] == "src/cache_store.py"
    assert len(response.json()["files"][0]["sha256"]) == 64
