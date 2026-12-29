import base64
import hashlib

from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.workspaces as workspace_api
from app.schemas.content import ArtifactReference
from app.schemas.model import ModelCapabilities, ModelMetadata, ModelRecord, ModelStatus
from app.workspaces.service import WorkspaceNotFoundError
from app.workspaces.service import WorkspaceService


def make_client():
    app = FastAPI()
    app.include_router(workspace_api.router)
    return TestClient(app)


def test_workspace_artifact_upload_list_and_download_are_operator_scoped(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "artifact-api-test-key")
    workspace_id = "a" * 32
    content = b"artifact fixture"
    reference = ArtifactReference(
        artifact_id="artifact:fixture01",
        sha256="2b" * 32,
        byte_length=len(content),
        media_type="application/octet-stream",
        format="custom:fixture/v1",
    )
    saved = []

    class FakeWorkspaceService:
        def get(self, requested):
            if requested != workspace_id:
                raise WorkspaceNotFoundError(requested)
            return {"workspace_id": requested}

    class FakeArtifactRepository:
        def create(self, **kwargs):
            saved.append(kwargs)
            return reference

        def list_for_workspace(self, _workspace):
            return [reference.model_dump(mode="json")]

        def get(self, requested_workspace, requested_artifact):
            if requested_workspace != workspace_id or requested_artifact != reference.artifact_id:
                return None
            return {
                "content": content,
                "sha256": reference.sha256,
                "artifact_id": reference.artifact_id,
                "format": reference.format,
                "media_type": reference.media_type,
            }

    monkeypatch.setattr(workspace_api, "workspace_service", FakeWorkspaceService())
    monkeypatch.setattr(workspace_api, "artifact_repository", FakeArtifactRepository())
    headers = {"Authorization": "Bearer artifact-api-test-key"}
    client = make_client()
    upload = client.post(
        f"/api/v1/workspaces/{workspace_id}/artifacts",
        headers=headers,
        json={
            "content_base64": base64.b64encode(content).decode("ascii"),
            "media_type": "application/octet-stream",
            "format": "custom:fixture/v1",
            "provenance": {"test": "synthetic"},
        },
    )

    assert upload.status_code == 201
    assert upload.json()["artifact"]["artifact_id"] == reference.artifact_id
    assert saved[0]["workspace_id"] == workspace_id
    listing = client.get(f"/api/v1/workspaces/{workspace_id}/artifacts", headers=headers)
    assert listing.status_code == 200
    download = client.get(
        f"/api/v1/workspaces/{workspace_id}/artifacts/{reference.artifact_id}",
        headers=headers,
    )
    assert download.content == content
    assert download.headers["etag"] == f'"{reference.sha256}"'
    assert download.headers["cache-control"] == "no-store"


def test_workspace_artifact_upload_rejects_invalid_base64_and_unknown_workspace(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "artifact-api-test-key")

    class FakeWorkspaceService:
        def get(self, workspace_id):
            if workspace_id == "b" * 32:
                raise WorkspaceNotFoundError(workspace_id)
            return {"workspace_id": workspace_id}

    monkeypatch.setattr(workspace_api, "workspace_service", FakeWorkspaceService())
    response = make_client().post(
        f"/api/v1/workspaces/{'b' * 32}/artifacts",
        headers={"Authorization": "Bearer artifact-api-test-key"},
        json={
            "content_base64": "bm90-valid!",
            "media_type": "application/octet-stream",
            "format": "raw/v1",
        },
    )
    assert response.status_code == 404
    invalid_content = make_client().post(
        f"/api/v1/workspaces/{'a' * 32}/artifacts",
        headers={"Authorization": "Bearer artifact-api-test-key"},
        json={
            "content_base64": "bm90-valid!",
            "media_type": "application/octet-stream",
            "format": "raw/v1",
        },
    )
    assert invalid_content.status_code == 422


def test_workspace_artifact_retrieval_requires_operator_role(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "artifact-admin-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "artifact-reader-key")
    response = make_client().get(
        f"/api/v1/workspaces/{'a' * 32}/artifacts",
        headers={"Authorization": "Bearer artifact-reader-key"},
    )
    assert response.status_code == 403


def test_workspace_owner_is_private_and_enforced_for_non_admin_credentials(monkeypatch, tmp_path):
    monkeypatch.setenv("NADS_OPERATOR_API_KEY", "workspace-owner-a")
    monkeypatch.setenv("NADS_API_KEY", "workspace-admin")
    monkeypatch.delenv("NADS_READONLY_API_KEY", raising=False)
    service = WorkspaceService(tmp_path / "workspaces")
    monkeypatch.setattr(workspace_api, "workspace_service", service)
    client = make_client()

    created = client.post(
        "/api/v1/workspaces/", headers={"Authorization": "Bearer workspace-owner-a"},
        json={"name": "Private workspace"},
    )
    assert created.status_code == 200
    workspace = created.json()
    assert "owner_id" not in workspace
    legacy_workspace = service.create("Legacy workspace")

    monkeypatch.setenv("NADS_OPERATOR_API_KEY", "workspace-owner-b")
    denied = client.get(
        f"/api/v1/workspaces/{workspace['workspace_id']}",
        headers={"Authorization": "Bearer workspace-owner-b"},
    )
    assert denied.status_code == 403
    listing = client.get("/api/v1/workspaces/", headers={"Authorization": "Bearer workspace-owner-b"})
    assert listing.status_code == 200
    assert listing.json()["workspaces"] == []
    assert client.get(
        f"/api/v1/workspaces/{workspace['workspace_id']}/artifacts",
        headers={"Authorization": "Bearer workspace-owner-b"},
    ).status_code == 403
    assert client.post(
        f"/api/v1/workspaces/{workspace['workspace_id']}/artifacts",
        headers={"Authorization": "Bearer workspace-owner-b"},
        json={"content_base64": "dGVzdA==", "media_type": "text/plain", "format": "text/plain"},
    ).status_code == 403
    assert client.get(
        f"/api/v1/workspaces/{legacy_workspace['workspace_id']}",
        headers={"Authorization": "Bearer workspace-owner-b"},
    ).status_code == 403
    assert legacy_workspace["workspace_id"] not in {
        item["workspace_id"] for item in service.list_for_owner("credential_non_admin")
    }

    admin = client.get(
        f"/api/v1/workspaces/{workspace['workspace_id']}",
        headers={"Authorization": "Bearer workspace-admin"},
    )
    assert admin.status_code == 200
    assert client.get(
        f"/api/v1/workspaces/{legacy_workspace['workspace_id']}",
        headers={"Authorization": "Bearer workspace-admin"},
    ).status_code == 200


def test_workspace_artifact_dispatch_forwards_two_explicit_approval_flags(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "artifact-admin-key")
    workspace_id = "c" * 32
    model = ModelRecord(
        model_id="private:model-r17", name="R17", provider="private",
        provider_type="custom", status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(),
        metadata=ModelMetadata(input_formats=["text/plain"], output_formats=["text/plain"]),
    )

    class FakeWorkspaceService:
        def get(self, requested):
            assert requested == workspace_id
            return {"workspace_id": requested}

    class FakeModelRepository:
        def get(self, model_id):
            return model.model_dump(mode="json") if model_id == model.model_id else None

    class FakeDispatchService:
        async def dispatch(self, **kwargs):
            self.kwargs = kwargs
            return {"success": True}

    dispatch = FakeDispatchService()
    monkeypatch.setattr(workspace_api, "workspace_service", FakeWorkspaceService())
    monkeypatch.setattr(workspace_api, "model_repository", FakeModelRepository())
    monkeypatch.setattr(workspace_api, "artifact_dispatch_service", dispatch)
    response = make_client().post(
        f"/api/v1/workspaces/{workspace_id}/artifacts/dispatch",
        headers={"Authorization": "Bearer artifact-admin-key"},
        json={
            "model_id": model.model_id,
            "input": {"parts": [{
                "content_kind": "text", "format": "text/plain", "inline_data": "task data",
            }]},
            "data_sharing_authorized": True,
            "paid_execution_authorized": True,
            "output_format": "text/plain",
        },
    )

    assert response.status_code == 200
    assert dispatch.kwargs["data_sharing_authorized"] is True
    assert dispatch.kwargs["paid_execution_authorized"] is True
    assert dispatch.kwargs["output_format"] == "text/plain"


def test_workspace_artifact_pipeline_is_operator_gated_and_forwards_consent_per_chain(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "artifact-admin-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "artifact-reader-key")
    workspace_id = "d" * 32
    models = {
        model_id: ModelRecord(
            model_id=model_id, name=model_id, provider="private", provider_type="custom",
            status=ModelStatus.AVAILABLE, capabilities=ModelCapabilities(),
            metadata=ModelMetadata(input_formats=["text/plain"], output_formats=["text/plain"]),
        )
        for model_id in ("private:model-a", "private:model-b")
    }

    class FakeWorkspaceService:
        def get(self, requested):
            assert requested == workspace_id
            return {"workspace_id": requested}

    class FakeModelRepository:
        def get(self, model_id):
            return models[model_id].model_dump(mode="json") if model_id in models else None

    class FakeDispatchService:
        async def dispatch_pipeline(self, **kwargs):
            self.kwargs = kwargs
            return {"success": True}

    dispatch = FakeDispatchService()
    monkeypatch.setattr(workspace_api, "workspace_service", FakeWorkspaceService())
    monkeypatch.setattr(workspace_api, "model_repository", FakeModelRepository())
    monkeypatch.setattr(workspace_api, "artifact_dispatch_service", dispatch)
    payload = {
        "input": {"parts": [{
            "content_kind": "text", "format": "text/plain", "inline_data": "handover objective",
        }]},
        "stages": [{"model_id": "private:model-a", "depends_on": []},
                   {"model_id": "private:model-b", "depends_on": [0],
                    "input_conversions": {"0": "synthetic-converter-r1"}}],
        "data_sharing_authorized": True,
        "paid_execution_authorized": True,
    }
    headers = {"Authorization": "Bearer artifact-admin-key"}
    path = f"/api/v1/workspaces/{workspace_id}/artifacts/dispatch-pipeline"

    denied = make_client().post(
        path, headers={"Authorization": "Bearer artifact-reader-key"}, json=payload,
    )
    assert denied.status_code == 403
    response = make_client().post(path, headers=headers, json=payload)

    assert response.status_code == 200
    assert [model.model_id for model in dispatch.kwargs["models"]] == list(models)
    assert dispatch.kwargs["data_sharing_authorized"] is True
    assert dispatch.kwargs["paid_execution_authorized"] is True
    assert dispatch.kwargs["output_formats"] == ["text/plain", "text/plain"]
    assert dispatch.kwargs["stage_dependencies"] == [[], [0]]
    assert dispatch.kwargs["handover_conversions"] == [{}, {0: "synthetic-converter-r1"}]


def test_persistent_artifact_pipeline_requires_artifact_input_and_enqueues_no_inline_content(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "artifact-admin-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "artifact-reader-key")
    workspace_id = "e" * 32
    raw = b"persisted objective"
    reference = ArtifactReference(
        artifact_id="artifact:stored-objective", sha256=hashlib.sha256(raw).hexdigest(),
        byte_length=len(raw), media_type="text/plain", format="text/plain",
    )
    model = ModelRecord(
        model_id="private:model-r31", name="R31", provider="private", provider_type="custom",
        status=ModelStatus.AVAILABLE, capabilities=ModelCapabilities(),
        metadata=ModelMetadata(input_formats=["text/plain"], output_formats=["text/plain"]),
    )

    class FakeWorkspaceService:
        def get(self, requested):
            assert requested == workspace_id
            return {"workspace_id": requested}

    class FakeArtifactRepository:
        def get(self, requested_workspace, artifact_id):
            if requested_workspace != workspace_id or artifact_id != reference.artifact_id:
                return None
            return {
                "sha256": reference.sha256, "byte_length": reference.byte_length,
                "media_type": reference.media_type, "format": reference.format,
            }

    class FakeModelRepository:
        def get(self, model_id):
            return model.model_dump(mode="json") if model_id == model.model_id else None

    class FakeJobRepository:
        def __init__(self):
            self.calls = 0

        def enqueue(self, payload):
            self.calls += 1
            self.payload = payload
            return {"job_id": "pipeline-job", "status": "queued"}

    jobs = FakeJobRepository()
    monkeypatch.setattr(workspace_api, "workspace_service", FakeWorkspaceService())
    monkeypatch.setattr(workspace_api, "artifact_repository", FakeArtifactRepository())
    monkeypatch.setattr(workspace_api, "model_repository", FakeModelRepository())
    monkeypatch.setattr(workspace_api, "agent_job_repository", jobs)
    monkeypatch.setattr(workspace_api.provider_manager, "authorize_execution", lambda *args: None)
    client = make_client()
    path = f"/api/v1/workspaces/{workspace_id}/artifacts/dispatch-pipeline/jobs"
    headers = {"Authorization": "Bearer artifact-admin-key"}
    body = {
        "input": {"parts": [{
            "content_kind": "text", "format": "text/plain", "artifact": reference.model_dump(),
        }]},
        "stages": [{"model_id": model.model_id, "depends_on": []},
                   {"model_id": model.model_id, "depends_on": [0],
                    "input_conversions": {"0": "synthetic-converter-r2"}}],
        "data_sharing_authorized": True,
    }

    denied = client.post(path, headers={"Authorization": "Bearer artifact-reader-key"}, json=body)
    assert denied.status_code == 403
    consent_required = client.post(path, headers=headers, json={**body, "data_sharing_authorized": False})
    assert consent_required.status_code == 403
    invalid_graph = {
        **body,
        "stages": [
            {"model_id": model.model_id, "depends_on": [1]},
            {"model_id": model.model_id, "depends_on": [0]},
        ],
    }
    assert client.post(path, headers=headers, json=invalid_graph).status_code == 422
    assert jobs.calls == 0
    accepted = client.post(path, headers=headers, json=body)

    assert accepted.status_code == 202
    assert jobs.payload["job_type"] == "artifact_pipeline"
    assert jobs.payload["input"]["parts"][0]["inline_data"] is None
    assert jobs.payload["stages"][0]["provider"] == "private"
    assert [stage["depends_on"] for stage in jobs.payload["stages"]] == [[], [0]]
    assert jobs.payload["stage_dependencies"] == [[], [0]]
    assert jobs.payload["stages"][1]["input_conversions"] == {0: "synthetic-converter-r2"}
    assert jobs.calls == 1
