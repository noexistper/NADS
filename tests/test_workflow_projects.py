import asyncio
import hashlib
import importlib
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from app.api import access, agents, financial
from app.database.agent_job_repository import AgentJobRepository
from app.database.connection import Base, upgrade_financial_scope_schema
from app.database.financial_policy_repository import FinancialPolicyError, FinancialPolicyRepository
from app.providers.base import BaseProvider
from app.providers.provider_manager import ProviderExecutionNotAuthorized, ProviderManager
from app.security.api_key import principal_scope


class Private(BaseProvider):
    provider_name = "private-meter"
    execution_scope = "local"

    def __init__(self):
        self.calls = 0

    async def is_available(self):
        return True

    async def discover_models(self):
        return []

    async def generate(self, **kwargs):
        self.calls += 1
        return {"response": "ok", "cost_usd": 0.02}


class ExternalMeter(Private):
    provider_name = "external-meter"
    execution_scope = "external"


def credentials(char):
    return {"Authorization": "Bearer " + char * 40}


def configure(monkeypatch, **names):
    monkeypatch.setenv("NADS_OPERATOR_IDENTITIES", json.dumps({
        name: hashlib.sha256((char * 40).encode()).hexdigest() for name, char in names.items()
    }))


@pytest.fixture
def project_app(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'projects.db'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    repo = FinancialPolicyRepository(sessions, lambda: None)
    manager = ProviderManager()
    manager.register(Private())
    monkeypatch.setattr(manager, "_record_execution", lambda *a, **k: None)
    monkeypatch.setattr(importlib.import_module("app.providers.provider_manager"), "financial_policy_repository", repo)
    monkeypatch.setattr(financial, "financial_policy_repository", repo)
    jobs = AgentJobRepository(sessions)
    monkeypatch.setattr(agents, "agent_job_repository", jobs)
    configure(monkeypatch, north="a", south="b")
    app = FastAPI()
    for module in (financial, access, agents):
        app.include_router(module.router)
    with TestClient(app, headers=credentials("a")) as client:
        yield client, repo, manager, jobs
    engine.dispose()


def test_project_control_rotation_and_policy_recheck(project_app, monkeypatch):
    client, repo, manager, _ = project_app
    url = "/api/v1/financial/projects"
    body = {"name": "Lab", "objective": "Study a signal"}
    created = client.post(url, json=body)
    assert created.status_code == 201
    pid = created.json()["project_id"]
    assert client.get(url, headers=credentials("b")).json() == {"projects": []}
    assert client.put(url + "/" + pid, json=body, headers=credentials("b")).status_code == 404
    configure(monkeypatch, north="c", south="b")
    assert client.get(url).status_code == 401
    assert client.get(url, headers=credentials("c")).json()["projects"][0]["project_id"] == pid
    provider = manager.get_provider("private-meter")

    def run(owner="user_north"):
        with principal_scope(owner):
            return asyncio.run(manager.generate("private-meter", "meter-v4", "measure", record_history=False,
                                                budget_scope_id=pid))

    assert run().metadata["project_id"] == pid
    with principal_scope("user_north"):
        scoped = asyncio.run(manager.generate(
            "private-meter", "meter-v4", "measure", record_history=False,
            budget_scope_id="workspace-a", additional_budget_scope_ids=[pid],
        ))
    assert scoped.success
    with principal_scope("user_south"):
        with pytest.raises(ProviderExecutionNotAuthorized):
            asyncio.run(manager.generate(
                "private-meter", "meter-v4", "measure", record_history=False,
                budget_scope_id="workspace-a", additional_budget_scope_ids=[pid],
            ))
    with pytest.raises(ProviderExecutionNotAuthorized):
        run("user_south")
    for policy in ({"excluded_models": ["meter-v4"]}, {"allowed_providers": ["different"]}, {"paused": True}):
        assert client.put(url + "/" + pid, json=dict(body, policy=policy), headers=credentials("c")).status_code == 200
        with pytest.raises(ProviderExecutionNotAuthorized):
            run()
    configure(monkeypatch, south="b")
    with pytest.raises(ProviderExecutionNotAuthorized, match="no longer"):
        run()
    assert provider.calls == 2


def test_project_reservation_attribution_without_ceiling_and_enforced_scope(project_app):
    client, repo, manager, _ = project_app
    url = "/api/v1/financial/projects"
    body = {"name": "Lab", "objective": "Compare sensors"}
    pid = client.post(url, json=body).json()["project_id"]
    repo.update_policy(enabled=True, max_spend_usd=2, actor_role="admin")
    kw = dict(provider="private-meter", model_id="meter", user_id="user_north", project_id=pid, amount_usd=0.4)
    with pytest.raises(FinancialPolicyError, match="local"):
        repo.reserve(**kw)
    assert client.put(url + "/" + pid, json=dict(body, policy={"local_only": False})).status_code == 200
    rid = repo.reserve(**kw)
    assert repo.list_reservations()[0]["project_id"] == pid
    repo.settle(rid, .3, "provider_reported")
    assert not client.get("/api/v1/financial/reservations", headers=credentials("b")).json()["reservations"]
    assert client.put("/api/v1/financial/budgets", json={
        "scope_type": "project", "scope_id": pid, "max_spend_usd": .2,
    }).status_code == 200
    with pytest.raises(FinancialPolicyError, match="project spending"):
        repo.reserve(**kw)
    with pytest.raises(FinancialPolicyError, match="not found"):
        repo.reserve(**dict(kw, user_id="user_south"))
    assert repo.get_policy()["reserved_usd"] == 0


def test_reservation_enforces_workspace_and_owned_project_budgets_together(project_app):
    client, repo, _, _ = project_app
    project_url = "/api/v1/financial/projects"
    project_id = client.post(project_url, json={
        "name": "Linked workspace", "objective": "Keep both policy scopes active.",
        "policy": {"local_only": False},
    }).json()["project_id"]
    owner = "user_north"
    repo.update_policy(enabled=True, max_spend_usd=2, actor_role="admin")
    budget_url = "/api/v1/financial/budgets"
    def configure(scope_id, maximum):
        response = client.put(budget_url, json={
            "scope_type": "project", "scope_id": scope_id, "max_spend_usd": maximum,
        })
        assert response.status_code == 200, response.text

    configure("workspace-a", .2)
    configure(project_id, .5)
    base = {"provider": "private-meter", "model_id": "meter", "user_id": owner,
            "project_id": "workspace-a", "additional_project_ids": [project_id], "amount_usd": .3}
    with pytest.raises(FinancialPolicyError, match="project spending"):
        repo.reserve(**base)
    configure("workspace-a", .5)
    reservation_id = repo.reserve(**base)
    budgets = {(item["scope_type"], item["scope_id"]): item for item in repo.list_budgets()}
    assert budgets[("project", "workspace-a")]["reserved_usd"] == .3
    assert budgets[("project", project_id)]["reserved_usd"] == .3
    repo.settle(reservation_id, .2, "provider_reported")
    budgets = {(item["scope_type"], item["scope_id"]): item for item in repo.list_budgets()}
    assert budgets[("project", "workspace-a")]["spent_usd"] == .2
    assert budgets[("project", project_id)]["spent_usd"] == .2
    with pytest.raises(FinancialPolicyError, match="not found"):
        repo.reserve(**dict(base, user_id="user_south"))


def test_external_model_call_reserves_and_settles_both_linked_scopes(project_app):
    client, repo, manager, _ = project_app
    project_id = client.post("/api/v1/financial/projects", json={
        "name": "External review", "objective": "Exercise synthetic accounting.",
        "policy": {"local_only": False},
    }).json()["project_id"]
    repo.update_policy(enabled=True, max_spend_usd=.5, actor_role="admin")
    for scope_id in ("workspace-b", project_id):
        configured = client.put("/api/v1/financial/budgets", json={
            "scope_type": "project", "scope_id": scope_id, "max_spend_usd": .5,
        })
        assert configured.status_code == 200, configured.text
    provider = ExternalMeter()
    manager.register(provider)

    with principal_scope("user_north"):
        with pytest.raises(ProviderExecutionNotAuthorized):
            asyncio.run(manager.generate(
                "external-meter", "private-version", "measure", record_history=False,
                budget_scope_id="workspace-b", additional_budget_scope_ids=[project_id],
            ))
        result = asyncio.run(manager.generate(
            "external-meter", "private-version", "measure", record_history=False,
            paid_execution_authorized=True, budget_scope_id="workspace-b",
            additional_budget_scope_ids=[project_id],
        ))
    assert result.success
    budgets = {(item["scope_type"], item["scope_id"]): item for item in repo.list_budgets()}
    assert budgets[("project", "workspace-b")]["reserved_usd"] == 0
    assert budgets[("project", project_id)]["reserved_usd"] == 0
    assert budgets[("project", "workspace-b")]["spent_usd"] == .02
    assert budgets[("project", project_id)]["spent_usd"] == .02
    assert provider.calls == 1


def test_priority_owner_filter_and_cancellation(project_app):
    client, repo, manager, jobs = project_app
    with principal_scope("user_north"):
        first = jobs.enqueue({"budget_scope_id": "dev"})
        second = jobs.enqueue({"budget_scope_id": "field"})
    path = "/api/v1/agents/jobs"
    priority = path + "/" + second["job_id"] + "/priority?priority=8"
    assert client.put(priority, headers=credentials("b")).status_code == 404
    assert client.put(priority).json()["priority"] == 8
    assert client.get(path + "?project_id=field").json()["count"] == 1
    assert jobs.claim_next(90)[0] == second["job_id"]
    assert client.put(priority).status_code == 409
    assert jobs.pause(first["job_id"])
    assert jobs.cancel(first["job_id"])
    assert jobs.claim_next(90) is None


def test_project_migration_keeps_legacy_rows(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as db:
        db.exec_driver_sql("CREATE TABLE financial_reservations (reservation_id TEXT PRIMARY KEY)")
        db.exec_driver_sql("INSERT INTO financial_reservations VALUES ('old')")
    for _ in range(2):
        upgrade_financial_scope_schema(engine)
    assert "project_id" in {column["name"] for column in inspect(engine).get_columns("financial_reservations")}
    with engine.begin() as db:
        assert db.exec_driver_sql("SELECT reservation_id, project_id FROM financial_reservations").one() == ("old", None)
    engine.dispose()
