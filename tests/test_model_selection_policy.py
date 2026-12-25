import asyncio
import hashlib
import importlib

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import pytest

import app.api.models as models_api
import app.api.intelligence as intelligence_api
import app.api.agents as agents_api
import app.intelligence.model_allocator as allocator_module
from app.database.connection import Base
from app.database.models.financial_policy import WorkflowProject
from app.database.model_selection_policy_repository import ModelSelectionPolicyRepository
from app.intelligence.model_registry import ModelRegistry
from app.providers.provider_manager import ProviderExecutionNotAuthorized, ProviderManager
from app.security.api_key import principal_scope
from app.schemas.model import ModelRecord, ModelStatus


def test_selection_policy_and_actor_history_persist_in_additive_tables(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'selection.sqlite'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    repository = ModelSelectionPolicyRepository(sessions, initializer=lambda: None)
    values = {
        "selection_mode": "manual",
        "allowed_provider_names": ["private-lab"],
        "preferred_model_ids": ["lab:model-b", "lab:model-a"],
        "pinned_model_ids": ["lab:model-a"],
        "excluded_model_ids": ["lab:retired"],
        "local_only": True,
    }
    try:
        saved = repository.update_policy(values=values, actor_role="operator")
        assert repository.get_policy() == saved
        history = repository.list_history()
        assert history[0]["actor_role"] == "operator"
        assert history[0]["snapshot"]["pinned_model_ids"] == ["lab:model-a"]

        user_values = {
            **values, "allowed_provider_names": ["private-user-provider"],
            "pinned_model_ids": [], "excluded_model_ids": [], "local_only": False,
        }
        user_saved = repository.update_policy(
            values=user_values, actor_role="operator", owner_id="credential_owner_a",
        )
        assert repository.get_policy("credential_owner_a") == user_saved
        assert repository.get_policy("credential_owner_b") == saved
        assert repository.list_history(owner_id="credential_owner_a")[0]["snapshot"] == user_saved
        assert all(
            item["snapshot"] != user_saved
            for item in repository.list_history(owner_id="credential_owner_b")
        )
        with principal_scope("credential_owner_a"):
            assert repository.permission_reason(
                provider_name="private-user-provider", model_id="any:model", execution_scope="external",
            ) is None
            assert repository.permission_reason(
                provider_name="private-lab", model_id="lab:model-a", execution_scope="local",
            ) is not None
    finally:
        engine.dispose()


def test_selection_policy_api_is_operator_writable_and_readable(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "selection-admin")
    monkeypatch.setenv("NADS_OPERATOR_API_KEY", "selection-operator")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "selection-reader")

    class Repository:
        def __init__(self):
            self.saved = None
            self.requested_owners = []

        def get_policy(self, owner_id=None, project_id=None):
            self.requested_owners.append((owner_id, project_id))
            return {"selection_mode": "authorized_auto", "allowed_provider_names": []}

        def list_history(self, limit, owner_id=None, project_id=None):
            self.requested_owners.append((owner_id, project_id))
            return [{"action": "selection_policy_updated", "actor_role": "admin"}]

        def update_policy(self, *, values, actor_role, owner_id=None, project_id=None):
            self.saved = (values, actor_role, owner_id, project_id)
            return values

    repository = Repository()
    monkeypatch.setattr(models_api, "model_selection_policy_repository", repository)
    app = FastAPI()
    app.include_router(models_api.router)
    client = TestClient(app)
    request = {
        "selection_mode": "recommend_then_confirm",
        "allowed_provider_names": [" private-lab ", "PRIVATE-LAB"],
        "preferred_model_ids": ["lab:model-a"],
        "pinned_model_ids": [],
        "excluded_model_ids": [],
        "local_only": True,
    }
    reader = {"Authorization": "Bearer selection-reader"}
    admin = {"Authorization": "Bearer selection-admin"}
    operator = {"Authorization": "Bearer selection-operator"}

    assert client.get("/api/v1/models/selection-policy", headers=reader).status_code == 200
    assert client.get("/api/v1/models/selection-policy", headers=operator).status_code == 200
    assert client.put("/api/v1/models/selection-policy", headers=reader, json=request).status_code == 403
    saved = client.put("/api/v1/models/selection-policy", headers=admin, json=request)
    assert saved.status_code == 200
    assert saved.json()["allowed_provider_names"] == ["private-lab"]
    assert repository.saved[1:] == ("admin", None, None)
    user_saved = client.put("/api/v1/models/selection-policy", headers=operator, json=request)
    assert user_saved.status_code == 200
    assert repository.saved[1] == "operator"
    assert repository.saved[2].startswith("credential_")
    assert repository.requested_owners[0][0].startswith("credential_")
    assert repository.requested_owners[2][0].startswith("credential_")
    assert repository.requested_owners[0][0] != repository.requested_owners[2][0]


def test_project_policy_api_persists_owned_scope_and_history(tmp_path, monkeypatch):
    key = "project-policy-operator-key"
    monkeypatch.setenv("NADS_OPERATOR_API_KEY", key)
    monkeypatch.setenv("NADS_API_KEY", "project-policy-admin-key")
    owner = "credential_" + hashlib.sha256(key.encode()).hexdigest()
    project_id = "project_" + "e" * 32
    engine = create_engine(f"sqlite:///{tmp_path / 'project-policy-api.sqlite'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    repository = ModelSelectionPolicyRepository(sessions, initializer=lambda: None)
    with sessions.begin() as db:
        db.add(WorkflowProject(
            project_id=project_id, owner_id=owner, name="owned project", objective="objective",
            policy={"paused": False, "local_only": True, "allowed_providers": [], "excluded_models": []},
        ))
    monkeypatch.setattr(models_api, "model_selection_policy_repository", repository)
    app = FastAPI()
    app.include_router(models_api.router)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {key}"}
    body = {
        "project_id": project_id, "selection_mode": "manual",
        "allowed_provider_names": ["private-endpoint"], "preferred_model_ids": ["custom:model"],
        "pinned_model_ids": ["custom:model"], "excluded_model_ids": [], "local_only": True,
    }
    assert client.put("/api/v1/models/selection-policy", headers=headers, json=body).status_code == 200
    response = client.get(
        "/api/v1/models/selection-policy", params={"project_id": project_id}, headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["policy"]["pinned_model_ids"] == ["custom:model"]
    assert response.json()["history"][0]["snapshot"]["selection_mode"] == "manual"
    engine.dispose()


def test_project_selection_policy_is_owned_persistent_and_enforced(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'project-selection.sqlite'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    repository = ModelSelectionPolicyRepository(sessions, initializer=lambda: None)
    project_id = "project_" + "c" * 32
    owner = "credential_project_owner"
    with sessions.begin() as db:
        db.add(WorkflowProject(
            project_id=project_id, owner_id=owner, name="private", objective="test",
            policy={"paused": False, "local_only": True, "allowed_providers": [], "excluded_models": []},
        ))
    values = {
        "selection_mode": "manual", "allowed_provider_names": ["private-node"],
        "preferred_model_ids": ["unknown-model"], "pinned_model_ids": ["unknown-model"],
        "excluded_model_ids": [], "local_only": True,
    }
    saved = repository.update_policy(
        values=values, actor_role="operator", owner_id=owner, project_id=project_id,
    )
    assert repository.get_policy(owner, project_id=project_id) == saved
    with pytest.raises(PermissionError, match="access denied"):
        repository.get_policy("another-owner", project_id=project_id)
    with pytest.raises(PermissionError, match="access denied"):
        repository.list_history(owner_id="another-owner", project_id=project_id)
    with principal_scope(owner):
        assert repository.permission_reason(
            provider_name="private-node", model_id="unknown-model", execution_scope="local",
            project_id=project_id,
        ) is None
        assert "outside the pinned" in repository.permission_reason(
            provider_name="private-node", model_id="different-model", execution_scope="local",
            project_id=project_id,
        )
    reopened = ModelSelectionPolicyRepository(sessions, initializer=lambda: None)
    assert reopened.get_policy(owner, project_id=project_id)["pinned_model_ids"] == ["unknown-model"]
    assert reopened.list_history(owner_id=owner, project_id=project_id)[0]["snapshot"] == saved
    engine.dispose()


def test_allocator_obeys_saved_pins_provider_scope_and_local_only(monkeypatch):
    registry = ModelRegistry()
    registry.register_many([
        ModelRecord(model_id="lab:model-a", name="A", provider="private-lab", provider_type="custom", status=ModelStatus.AVAILABLE),
        ModelRecord(model_id="remote:model-b", name="B", provider="remote-lab", provider_type="custom", status=ModelStatus.AVAILABLE),
    ])

    class LocalAdapter:
        execution_scope = "local"

    class Policy:
        def get_policy(self, owner_id=None):
            return {
                "selection_mode": "authorized_auto",
                "allowed_provider_names": ["private-lab"],
                "preferred_model_ids": [],
                "pinned_model_ids": ["lab:model-a"],
                "excluded_model_ids": [],
                "local_only": True,
            }

    monkeypatch.setattr(allocator_module, "model_registry", registry)
    monkeypatch.setattr(allocator_module.provider_manager, "get_provider", lambda provider: LocalAdapter() if provider == "private-lab" else None)
    result = allocator_module.ModelAllocator(Policy()).allocate(required_capabilities=[])
    assert result["selected_model"]["model_id"] == "lab:model-a"
    assert any(item["model_id"] == "remote:model-b" for item in result["rejected_models"])


def test_central_provider_manager_fails_closed_on_saved_local_only_policy(monkeypatch):
    provider_manager_module = importlib.import_module("app.providers.provider_manager")

    class Policy:
        def permission_reason(self, **_kwargs):
            return "The saved model-selection policy permits local execution only."

    monkeypatch.setattr(provider_manager_module, "model_selection_policy_repository", Policy())
    calls = []

    class ExternalProvider:
        provider_name = "remote-lab"
        execution_scope = "external"

        async def is_available(self):
            return True

        async def generate(self, **_kwargs):
            calls.append(True)
            return {"model": "remote:model", "response": "should not run"}

    manager = ProviderManager()
    manager.register(ExternalProvider())
    monkeypatch.setattr(manager, "_record_execution", lambda *_args, **_kwargs: None)
    with pytest.raises(ProviderExecutionNotAuthorized, match="local execution only"):
        asyncio.run(manager.generate(
            "remote-lab", "remote:model", "test", paid_execution_authorized=True,
        ))
    assert calls == []


def test_project_selection_policy_denial_stops_before_provider_probe(monkeypatch):
    provider_manager_module = importlib.import_module("app.providers.provider_manager")
    calls = []

    class ProjectPolicy:
        def permission_reason(self, **kwargs):
            assert kwargs["project_id"] == "project_" + "d" * 32
            return "Model is outside the pinned selection."

    class Projects:
        def authorize_project(self, **_kwargs):
            return None

    class LocalProvider:
        provider_name = "private-runtime"
        execution_scope = "local"

        async def is_available(self):
            calls.append("probe")
            return True

        async def generate(self, **_kwargs):
            calls.append("generate")
            return {"response": "unexpected"}

    monkeypatch.setattr(provider_manager_module, "model_selection_policy_repository", ProjectPolicy())
    monkeypatch.setattr(provider_manager_module, "financial_policy_repository", Projects())
    manager = ProviderManager()
    manager.register(LocalProvider())
    with principal_scope("credential_project_owner"):
        with pytest.raises(ProviderExecutionNotAuthorized, match="pinned selection"):
            asyncio.run(manager.generate(
                "private-runtime", "unselected-model", "do work",
                budget_scope_id="project_" + "d" * 32,
            ))
    assert calls == []


def test_manual_policy_requires_model_choice_before_intelligence_execution(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "selection-admin")

    class Policy:
        def get_policy(self, owner_id=None):
            return {"selection_mode": "manual"}

    monkeypatch.setattr(intelligence_api, "model_selection_policy_repository", Policy())
    app = FastAPI()
    app.include_router(intelligence_api.router)
    response = TestClient(app).post(
        "/api/v1/intelligence/execute",
        headers={"Authorization": "Bearer selection-admin"},
        json={"task": "summarize a short note"},
    )
    assert response.status_code == 409
    assert "choose a model" in response.json()["detail"]["message"]


def test_manual_policy_blocks_unconfirmed_automatic_agent_team(monkeypatch):
    class Policy:
        def get_policy(self, owner_id=None):
            return {"selection_mode": "recommend_then_confirm"}

    monkeypatch.setattr(agents_api, "model_selection_policy_repository", Policy())
    request = agents_api.CollaborationRequest(task="summarize a public report")
    with pytest.raises(HTTPException) as error:
        agents_api.prepare_collaboration(request)
    assert error.value.status_code == 409
    assert "confirmed model team" in error.value.detail["message"]
