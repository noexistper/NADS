import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import importlib

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.finance.cost_accounting import calculate_execution_cost
from app.providers.provider_manager import ProviderExecutionNotAuthorized, ProviderManager
provider_manager_module = importlib.import_module("app.providers.provider_manager")
from app.intelligence.model_registry import model_registry
from app.schemas.model import ModelCapabilities, ModelRecord, ModelStatus
import app.api.models as models_api
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.database.connection import Base, upgrade_financial_scope_schema
from app.database.execution_history_repository import ExecutionHistoryRepository
from app.security.api_key import principal_scope
from app.database.financial_policy_repository import FinancialPolicyError, FinancialPolicyRepository
from app.database.models.financial_policy import FinancialReservationScope, FinancialScopedBudget
from app.database.models.execution_history import ExecutionHistory
from app.database.usage_metering_repository import UsageMeteringRepository
from app.schemas.execution import ExecutionUsage
import app.api.financial as financial_api


def test_cost_accounting_distinguishes_reported_estimated_and_unknown():
    estimated = calculate_execution_cost(
        provider="custom-gateway", execution_scope="external",
        usage={"prompt_tokens": 1_000_000, "completion_tokens": 500_000},
        pricing_model={
            "cost_per_million_input_tokens": 2.0,
            "cost_per_million_output_tokens": 4.0,
        },
    )
    reported = calculate_execution_cost(
        provider="custom-gateway", execution_scope="external",
        usage={"prompt_tokens": 2, "completion_tokens": 3},
        pricing_model=None, raw_result={"provider_metadata": {"cost_usd": 0.0007}},
    )
    unknown = calculate_execution_cost(
        provider="custom-gateway", execution_scope="external",
        usage={"prompt_tokens": None, "completion_tokens": None}, pricing_model=None,
    )
    local = calculate_execution_cost(
        provider="private-runtime", execution_scope="local",
        usage={"prompt_tokens": None, "completion_tokens": None}, pricing_model=None,
    )

    assert estimated["amount"] == 4.0
    assert estimated["basis"] == "pricing_estimate"
    assert reported["amount"] == 0.0007
    assert reported["basis"] == "provider_reported"
    assert unknown["amount"] is None
    assert unknown["basis"] == "unknown"
    assert local["amount"] == 0.0
    assert local["basis"] == "known_local_api_fee"


def test_operator_can_configure_model_rates_without_provider_execution(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "financial-admin-key")
    model = ModelRecord(
        model_id="custom:finance-test", name="Finance Test", provider="custom",
        provider_type="custom", status=ModelStatus.DISCOVERED,
        capabilities=ModelCapabilities(),
    )
    saved = []
    audited = []

    class FakeRepository:
        def get(self, model_id):
            return model.model_dump(mode="json") if model_id == model.model_id else None

        def save_many(self, models):
            saved.extend(models)

    monkeypatch.setattr(models_api, "model_repository", FakeRepository())
    monkeypatch.setattr(models_api, "model_change_repository", type(
        "Audit", (), {"save_many": lambda self, items: audited.extend(items)}
    )())
    monkeypatch.setattr(models_api, "model_registry", type("Registry", (), {"register": lambda self, item: item})())
    app = FastAPI()
    app.include_router(models_api.router)
    response = TestClient(app).put(
        f"/api/v1/models/{model.model_id}/pricing",
        headers={"Authorization": "Bearer financial-admin-key"},
        json={
            "currency": "USD",
            "input_cost_per_million_tokens": 0.25,
            "output_cost_per_million_tokens": 1.5,
        },
    )

    assert response.status_code == 200
    assert response.json()["source"] == "operator_configured"
    assert saved[0].cost_per_million_input_tokens == 0.25
    assert saved[0].cost_per_million_output_tokens == 1.5
    assert audited[0]["change_type"] == "pricing_updated"
    assert audited[0]["previous_value"]["source"] == "unknown"



def test_execution_cost_summary_keeps_cost_bases_separate_and_skips_denials():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with sessions() as db:
            repo = ExecutionHistoryRepository(db)
            repo.create("local", "local:m", True, "prompt", prompt_tokens=10,
                        completion_tokens=5, total_tokens=15, principal_id="credential_owner_a",
                        execution_metadata={
                "cost": {"basis": "known_local_api_fee", "amount": 0.0},
            })
            repo.create("cloud", "cloud:m", True, "prompt", prompt_tokens=20,
                        completion_tokens=8, total_tokens=28, principal_id="credential_owner_a",
                        execution_metadata={
                "cost": {"basis": "provider_reported", "amount": 0.004},
            })
            repo.create("cloud", "cloud:m", True, "prompt", principal_id="credential_owner_a",
                        execution_metadata={
                "cost": {"basis": "pricing_estimate", "amount": 0.006},
            })
            repo.create("cloud", "cloud:m", False, "[authorization denied] generation was not started.",
                        principal_id="credential_owner_a",
                        execution_metadata={"authorization": {"approved": False}})
            repo.create("cloud", "other:m", True, "prompt", prompt_tokens=900,
                        completion_tokens=900, total_tokens=1800, principal_id="credential_owner_b")
            summary = repo.get_cost_summary(limit=10, principal_id="credential_owner_a")
        assert summary["totals"]["provider_reported"] == 0.004
        assert summary["totals"]["pricing_estimate"] == 0.006
        assert summary["counts"]["known_local_api_fee"] == 1
        assert summary["counts"]["unknown"] == 0
        assert summary["recorded_rows"] == 4
        assert summary["token_usage"] == {
            "input_tokens": 30, "output_tokens": 13, "total_tokens": 43,
            "recorded_executions": 2, "unknown_executions": 1,
            "input_token_records": 2, "output_token_records": 2, "total_token_records": 2,
            "input_token_unknown": 1, "output_token_unknown": 1, "total_token_unknown": 1,
        }
    finally:
        engine.dispose()


def test_content_free_metering_is_aggregated_without_prompt_or_response_history():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with sessions() as db:
            UsageMeteringRepository(db).create(
                provider="synthetic-local", model_id="never-hardcoded-model", operation="generation",
                principal_id="credential_usage_owner", project_id="project_usage_a", success=True,
                usage=ExecutionUsage(prompt_tokens=12, completion_tokens=8, total_tokens=20),
                execution_time_ms=42.0,
                cost={"basis": "pricing_estimate", "amount": 0.0004},
            )
            summary = ExecutionHistoryRepository(db).get_cost_summary(
                limit=10, principal_id="credential_usage_owner",
            )
            assert db.query(ExecutionHistory).count() == 0
        assert summary["recorded_rows"] == 1
        assert summary["total_matching_rows"] == 1
        assert summary["token_usage"]["input_tokens"] == 12
        assert summary["token_usage"]["output_tokens"] == 8
        assert summary["token_usage"]["total_tokens"] == 20
        assert summary["counts"]["pricing_estimate"] == 1
    finally:
        engine.dispose()


def test_financial_policy_persists_history_and_enforces_reservations():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    policy = FinancialPolicyRepository(sessions, initializer=lambda: None)
    try:
        initial = policy.get_policy()
        assert initial["external_execution_enabled"] is False
        configured = policy.update_policy(enabled=True, max_spend_usd=1.0, actor_role="operator")
        assert configured["remaining_usd"] == 1.0
        reservation = policy.reserve(provider="custom", model_id="custom:test", amount_usd=0.7)
        with pytest.raises(FinancialPolicyError, match="budget is exhausted"):
            policy.reserve(provider="custom", model_id="custom:test", amount_usd=0.4)
        settled = policy.settle(reservation, 0.5, "provider_reported")
        assert settled["spent_usd"] == 0.5
        assert settled["reserved_usd"] == 0.0
        assert settled["remaining_usd"] == 0.5
        history = policy.list_history()
        assert history[0]["actor_role"] == "operator"
        assert history[0]["snapshot"]["max_spend_usd"] == 1.0
        unknown_reservation = policy.reserve(provider="custom", model_id="custom:test", amount_usd=0.3)
        held = policy.settle(unknown_reservation, None, "unknown")
        assert held["reserved_usd"] == 0.3
        reconciled = policy.reconcile(unknown_reservation, 0.2, "provider_reported", "admin")
        assert reconciled["spent_usd"] == 0.7
        assert reconciled["reserved_usd"] == 0.0
        assert policy.list_reservations()[0]["status"] == "reconciled"
    finally:
        engine.dispose()


def test_provider_model_and_project_budgets_reserve_settle_and_reconcile(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'scoped-finance.sqlite'}", connect_args={"timeout": 10})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    policy = FinancialPolicyRepository(sessions, initializer=lambda: None)
    policy.update_policy(enabled=True, max_spend_usd=5.0, actor_role="operator")
    policy.configure_budget(scope_type="provider", scope_id="Custom-Gateway", max_spend_usd=2.0,
                            actor_role="operator")
    policy.configure_budget(scope_type="provider", scope_id="custom-gateway", max_spend_usd=0.8,
                            actor_role="operator", period="daily")
    policy.configure_budget(scope_type="model", scope_id="private:model-r3", max_spend_usd=1.0,
                            actor_role="operator")
    policy.configure_budget(scope_type="project", scope_id="project-a", max_spend_usd=0.8,
                            actor_role="operator")
    reservation = policy.reserve(provider="custom-gateway", model_id="private:model-r3",
                                 project_id="project-a", amount_usd=0.7)
    with pytest.raises(FinancialPolicyError, match="provider spending budget"):
        policy.reserve(provider="custom-gateway", model_id="private:model-r3",
                       project_id="project-a", amount_usd=0.2)
    policy.settle(reservation, None, "unknown")
    budgets = {f"{row['scope_type']}:{row['scope_id']}": row for row in policy.list_budgets()}
    assert budgets["provider:custom-gateway"]["reserved_usd"] == pytest.approx(0.7)
    daily = next(row for row in policy.list_budgets()
                 if row["scope_type"] == "provider" and row["period"] == "daily")
    assert daily["reserved_usd"] == pytest.approx(0.7)
    assert daily["window_key"] == datetime.now(timezone.utc).strftime("%Y-%m-%d")
    assert budgets["model:private:model-r3"]["reserved_usd"] == pytest.approx(0.7)
    assert budgets["project:project-a"]["reserved_usd"] == pytest.approx(0.7)
    policy.reconcile(reservation, 0.6, "provider_reported", "operator")
    budgets = {f"{row['scope_type']}:{row['scope_id']}": row for row in policy.list_budgets()}
    assert budgets["provider:custom-gateway"]["spent_usd"] == pytest.approx(0.6)
    assert budgets["model:private:model-r3"]["reserved_usd"] == 0
    assert budgets["project:project-a"]["remaining_usd"] == pytest.approx(0.2)
    engine.dispose()


def test_periodic_budget_keys_advance_by_utc_day_and_month():
    first = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    next_day = datetime(2027, 1, 1, 0, 1, tzinfo=timezone.utc)
    assert FinancialPolicyRepository._scope_key("provider", "gateway", "daily", first) != \
           FinancialPolicyRepository._scope_key("provider", "gateway", "daily", next_day)
    assert FinancialPolicyRepository._scope_key("provider", "gateway", "monthly", first) != \
           FinancialPolicyRepository._scope_key("provider", "gateway", "monthly", next_day)
    assert FinancialPolicyRepository._scope_key("provider", "gateway", "lifetime", first) == \
           FinancialPolicyRepository._scope_key("provider", "gateway", "lifetime", next_day)
    legacy_lifetime = FinancialPolicyRepository._scope_key("model", "a:daily:2026-01-01", "lifetime")
    periodic = FinancialPolicyRepository._scope_key("model", "a", "daily", first)
    assert legacy_lifetime != periodic


def test_periodic_budget_ceiling_recurs_and_retains_prior_window_usage(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'recurring-budget.sqlite'}", connect_args={"timeout": 10})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    now = [datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)]
    policy = FinancialPolicyRepository(sessions, initializer=lambda: None, clock=lambda: now[0])
    policy.update_policy(enabled=True, max_spend_usd=10.0, actor_role="operator")
    policy.configure_budget(scope_type="provider", scope_id="gateway", max_spend_usd=1.0,
                            actor_role="operator", period="daily")
    prior = policy.reserve(provider="gateway", model_id="private:m", amount_usd=0.8)
    policy.settle(prior, 0.8, "provider_reported")

    now[0] = datetime(2027, 1, 1, 0, 1, tzinfo=timezone.utc)
    next_window = policy.reserve(provider="gateway", model_id="private:m", amount_usd=0.8)
    with pytest.raises(FinancialPolicyError, match="provider spending budget"):
        policy.reserve(provider="gateway", model_id="private:m", amount_usd=0.3)

    daily_windows = [row for row in policy.list_budgets()
                     if row["scope_type"] == "provider" and row["period"] == "daily"]
    assert {row["window_key"] for row in daily_windows} == {"2026-12-31", "2027-01-01"}
    by_window = {row["window_key"]: row for row in daily_windows}
    assert by_window["2026-12-31"]["spent_usd"] == pytest.approx(0.8)
    assert by_window["2027-01-01"]["reserved_usd"] == pytest.approx(0.8)
    policy.settle(next_window, 0.8, "provider_reported")
    engine.dispose()


def test_financial_scope_period_schema_upgrade_preserves_existing_rows(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy-budget.sqlite'}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE financial_scoped_budgets (scope_key VARCHAR(600) PRIMARY KEY, "
            "scope_type VARCHAR(24) NOT NULL, scope_id VARCHAR(512) NOT NULL, "
            "max_spend_usd FLOAT NOT NULL, spent_usd FLOAT NOT NULL, reserved_usd FLOAT NOT NULL, "
            "updated_at DATETIME NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT INTO financial_scoped_budgets VALUES "
            "('provider:legacy', 'provider', 'legacy', 3.0, 0.5, 0.25, '2026-12-24')"
        )
        connection.exec_driver_sql(
            "CREATE TABLE financial_reservations (reservation_id VARCHAR(32) PRIMARY KEY, "
            "provider VARCHAR(100) NOT NULL, model_id VARCHAR(512) NOT NULL, "
            "amount_usd FLOAT NOT NULL, status VARCHAR(24) NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT INTO financial_reservations VALUES ('legacy-reservation', 'provider-a', 'model-a', 0.2, 'reserved')"
        )
    upgrade_financial_scope_schema(engine)
    with engine.connect() as connection:
        row = connection.exec_driver_sql(
            "SELECT scope_key, spent_usd, reserved_usd, period, window_key "
            "FROM financial_scoped_budgets"
        ).one()
        reservation_id = connection.exec_driver_sql(
            "SELECT reservation_id FROM financial_reservations"
        ).scalar_one()
        reservation_columns = {column[1] for column in connection.exec_driver_sql(
            "PRAGMA table_info('financial_reservations')"
        ).all()}
    assert tuple(row) == ("provider:legacy", 0.5, 0.25, "lifetime", "all")
    assert reservation_id == "legacy-reservation"
    assert "user_id" in reservation_columns
    engine.dispose()


def test_periodic_key_migration_preserves_reservation_scope_links():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    old_key = "provider:gateway:daily:2026-12-24"
    with engine.begin() as connection:
        connection.execute(FinancialScopedBudget.__table__.insert().values(
            scope_key=old_key, scope_type="provider", scope_id="gateway", max_spend_usd=2.0,
            spent_usd=0.1, reserved_usd=0.3, period="daily", window_key="2026-12-24",
        ))
        connection.execute(FinancialReservationScope.__table__.insert().values(
            reservation_id="reservation-a", scope_key=old_key, amount_usd=0.3,
        ))
    upgrade_financial_scope_schema(engine)
    expected = FinancialPolicyRepository._scope_key(
        "provider", "gateway", "daily", datetime(2026, 12, 24, tzinfo=timezone.utc),
    )
    with engine.connect() as connection:
        budget_key = connection.execute(FinancialScopedBudget.__table__.select()).scalar_one()
        link_key = connection.execute(FinancialReservationScope.__table__.select()).scalar_one_or_none()
    assert budget_key == expected
    assert link_key == "reservation-a"
    with engine.connect() as connection:
        row = connection.execute(FinancialReservationScope.__table__.select()).one()
    assert row.scope_key == expected
    engine.dispose()


def test_scoped_budget_api_is_operator_only_and_audited(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "finance-admin")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "finance-reader")

    class FakePolicy:
        def __init__(self):
            self.saved = []
            self.list_request = None

        def list_budgets(self, **kwargs):
            self.list_request = kwargs
            return [{"scope_type": "provider", "scope_id": "gateway", "max_spend_usd": 2.0}]

        def configure_budget(self, **kwargs):
            self.saved.append(kwargs)
            return kwargs

    repository = FakePolicy()
    monkeypatch.setattr(financial_api, "financial_policy_repository", repository)
    app = FastAPI()
    app.include_router(financial_api.router)
    client = TestClient(app)
    reader_budgets = client.get("/api/v1/financial/budgets", headers={
        "Authorization": "Bearer finance-reader",
    })
    assert reader_budgets.status_code == 200
    assert repository.list_request["include_all_users"] is False
    assert repository.list_request["user_id"].startswith("credential_")
    denied = client.put("/api/v1/financial/budgets", headers={
        "Authorization": "Bearer finance-reader",
    }, json={"scope_type": "provider", "scope_id": "gateway", "max_spend_usd": 2})
    assert denied.status_code == 403
    saved = client.put("/api/v1/financial/budgets", headers={
        "Authorization": "Bearer finance-admin",
    }, json={"scope_type": "provider", "scope_id": "gateway", "max_spend_usd": 2})
    assert saved.status_code == 200
    assert repository.saved[0]["actor_role"] == "admin"
    user_saved = client.put("/api/v1/financial/budgets", headers={
        "Authorization": "Bearer finance-admin",
    }, json={"scope_type": "user", "scope_id": "credential_test", "max_spend_usd": 1})
    assert user_saved.status_code == 200
    assert repository.saved[1]["scope_type"] == "user"
    assert client.get("/api/v1/financial/budgets", headers={
        "Authorization": "Bearer finance-admin",
    }).status_code == 200
    assert repository.list_request["include_all_users"] is True


def test_provider_manager_requires_both_explicit_approval_and_persistent_budget(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    policy = FinancialPolicyRepository(sessions, initializer=lambda: None)
    monkeypatch.setattr(provider_manager_module, "financial_policy_repository", policy)
    model_id = "budget-fixture:private-r17"
    model_registry.register(ModelRecord(
        model_id=model_id, name="Budget Fixture", provider="budget-fixture",
        provider_type="custom", status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(),
        cost_per_million_input_tokens=1.0,
        cost_per_million_output_tokens=1.0,
    ))
    calls = []

    class ExternalProvider:
        provider_name = "budget-fixture"
        execution_scope = "external"

        async def is_available(self):
            return True

        async def generate(self, **kwargs):
            calls.append(kwargs)
            return {
                "model": model_id,
                "response": "mocked response",
                "usage": {"prompt_tokens": 5, "completion_tokens": 3},
                "cost_usd": 0.000008,
            }

    manager = ProviderManager()
    manager.register(ExternalProvider())
    monkeypatch.setattr(manager, "_record_execution", lambda *args, **kwargs: None)
    try:
        with pytest.raises(ProviderExecutionNotAuthorized, match="persistent financial policy"):
            asyncio.run(manager.generate(
                "budget-fixture", model_id, "mock only", paid_execution_authorized=True,
            ))
        assert calls == []
        policy.update_policy(enabled=True, max_spend_usd=1.0, actor_role="operator")
        result = asyncio.run(manager.generate(
            "budget-fixture", model_id, "mock only", paid_execution_authorized=True,
        ))
        assert len(calls) == 1
        assert result.metadata["financial_policy"]["reservation_status"] == "settled"
        assert policy.get_policy()["spent_usd"] == 0.000008
    finally:
        engine.dispose()


def test_provider_manager_blocks_dispatch_when_model_scope_is_exhausted(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    policy = FinancialPolicyRepository(sessions, initializer=lambda: None)
    monkeypatch.setattr(provider_manager_module, "financial_policy_repository", policy)
    model_id = "scoped-fixture:private-r4"
    model_registry.register(ModelRecord(
        model_id=model_id, name="Scoped Fixture", provider="scoped-fixture",
        provider_type="custom", status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(),
        cost_per_million_input_tokens=1.0,
        cost_per_million_output_tokens=1.0,
    ))
    calls = []

    class ExternalProvider:
        provider_name = "scoped-fixture"
        execution_scope = "external"

        async def is_available(self):
            return True

        async def generate(self, **kwargs):
            calls.append(kwargs)
            return {"model": model_id, "response": "must not run"}

    manager = ProviderManager()
    manager.register(ExternalProvider())
    monkeypatch.setattr(manager, "_record_execution", lambda *args, **kwargs: None)
    policy.update_policy(enabled=True, max_spend_usd=1.0, actor_role="operator")
    policy.configure_budget(scope_type="model", scope_id=model_id, max_spend_usd=0.000001,
                            actor_role="operator")
    try:
        with pytest.raises(ProviderExecutionNotAuthorized, match="model spending budget"):
            asyncio.run(manager.generate(
                "scoped-fixture", model_id, "mock-only request", paid_execution_authorized=True,
            ))
        assert calls == []
        assert policy.list_reservations() == []
    finally:
        engine.dispose()


def test_user_budget_is_atomic_and_visible_only_to_its_owner(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'user-budget.sqlite'}", connect_args={"timeout": 10})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    policy = FinancialPolicyRepository(sessions, initializer=lambda: None)
    policy.update_policy(enabled=True, max_spend_usd=2.0, actor_role="operator")
    owner = "credential_" + "a" * 64
    other = "credential_" + "b" * 64
    policy.configure_budget(scope_type="user", scope_id=owner, max_spend_usd=0.5,
                            actor_role="operator", period="daily")
    reservation = policy.reserve(
        provider="synthetic", model_id="unknown-private-model", amount_usd=0.4, user_id=owner,
    )
    with pytest.raises(FinancialPolicyError, match="user spending budget"):
        policy.reserve(provider="synthetic", model_id="unknown-private-model",
                       amount_usd=0.2, user_id=owner)
    assert policy.list_budgets(user_id=other, include_all_users=False) == []
    visible = policy.list_budgets(user_id=owner, include_all_users=False)
    assert visible[0]["scope_type"] == "user"
    assert visible[0]["reserved_usd"] == pytest.approx(0.4)
    policy.settle(reservation, 0.3, "provider_reported")
    assert policy.list_budgets(user_id=owner, include_all_users=False)[0]["spent_usd"] == pytest.approx(0.3)
    assert policy.list_reservations(user_id=owner, include_all_users=False)[0]["user_id"] == owner
    assert policy.list_reservations(user_id=other, include_all_users=False) == []
    engine.dispose()


def test_provider_manager_applies_authenticated_user_budget(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    policy = FinancialPolicyRepository(sessions, initializer=lambda: None)
    monkeypatch.setattr(provider_manager_module, "financial_policy_repository", policy)
    model_id = "user-budget-fixture:unknown-r6"
    model_registry.register(ModelRecord(
        model_id=model_id, name="Unknown User Model", provider="user-budget-fixture",
        provider_type="custom", status=ModelStatus.AVAILABLE, capabilities=ModelCapabilities(),
        cost_per_million_input_tokens=1.0, cost_per_million_output_tokens=1.0,
    ))
    calls = []

    class ExternalProvider:
        provider_name = "user-budget-fixture"
        execution_scope = "external"

        async def is_available(self):
            return True

        async def generate(self, **kwargs):
            calls.append(kwargs)
            return {"response": "unexpected", "usage": {"prompt_tokens": 2, "completion_tokens": 2}}

    manager = ProviderManager()
    manager.register(ExternalProvider())
    monkeypatch.setattr(manager, "_record_execution", lambda *args, **kwargs: None)
    policy.update_policy(enabled=True, max_spend_usd=1.0, actor_role="operator")
    owner = "credential_" + "c" * 64
    policy.configure_budget(scope_type="user", scope_id=owner, max_spend_usd=0.000001,
                            actor_role="operator")
    try:
        with principal_scope(owner), pytest.raises(ProviderExecutionNotAuthorized, match="user spending budget"):
            asyncio.run(manager.generate(
                "user-budget-fixture", model_id, "mock-only", paid_execution_authorized=True,
            ))
        assert calls == []
        assert policy.list_reservations() == []
    finally:
        engine.dispose()


def test_financial_reservations_are_serialized_across_repository_instances(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'financial-race.sqlite'}", connect_args={"timeout": 10})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    first = FinancialPolicyRepository(sessions, initializer=lambda: None)
    second = FinancialPolicyRepository(sessions, initializer=lambda: None)
    first.update_policy(enabled=True, max_spend_usd=1.0, actor_role="operator")

    def reserve(repository):
        try:
            return repository.reserve(provider="custom", model_id="race:model", amount_usd=0.7)
        except FinancialPolicyError:
            return None

    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            reservations = list(workers.map(reserve, (first, second)))
        assert sum(reservation is not None for reservation in reservations) == 1
        policy = first.get_policy()
        assert policy["reserved_usd"] == pytest.approx(0.7)
        assert policy["remaining_usd"] == pytest.approx(0.3)
    finally:
        engine.dispose()


def test_financial_policy_api_requires_operator_and_returns_durable_policy_history(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "financial-admin")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "financial-reader")

    class FakePolicy:
        def __init__(self):
            self.history = []
            self.reconciled = []

        def get_policy(self):
            return {"external_execution_enabled": False, "max_spend_usd": 0.0}

        def update_policy(self, **kwargs):
            self.history.append(kwargs)
            return {"external_execution_enabled": kwargs["enabled"], "max_spend_usd": kwargs["max_spend_usd"]}

        def list_history(self, limit):
            return [{"actor_role": "admin", "action": "policy_updated"}][:limit]

        def list_reservations(self, limit, **kwargs):
            return [{"reservation_id": "held-1", "status": "unknown_held"}][:limit]

        def reconcile(self, reservation_id, amount_usd, basis, actor_role):
            self.reconciled.append((reservation_id, amount_usd, basis, actor_role))
            return {"reservation_id": reservation_id, "status": "reconciled"}

    monkeypatch.setattr(financial_api, "financial_policy_repository", FakePolicy())
    app = FastAPI()
    app.include_router(financial_api.router)
    client = TestClient(app)
    reader = {"Authorization": "Bearer financial-reader"}
    admin = {"Authorization": "Bearer financial-admin"}

    denied = client.put("/api/v1/financial/policy", headers=reader, json={
        "external_execution_enabled": True, "max_spend_usd": 10,
    })
    updated = client.put("/api/v1/financial/policy", headers=admin, json={
        "external_execution_enabled": True, "max_spend_usd": 10,
    })
    history = client.get("/api/v1/financial/policy/history", headers=reader)
    reservations = client.get("/api/v1/financial/reservations", headers=reader)
    denied_reconcile = client.post("/api/v1/financial/reservations/held-1/reconcile", headers=reader, json={
        "amount_usd": 0.25, "basis": "provider_reported",
    })
    reconciled = client.post("/api/v1/financial/reservations/held-1/reconcile", headers=admin, json={
        "amount_usd": 0.25, "basis": "provider_reported",
    })

    assert denied.status_code == 403
    assert updated.status_code == 200
    assert updated.json()["max_spend_usd"] == 10
    assert history.json()["events"][0]["action"] == "policy_updated"
    assert reservations.json()["reservations"][0]["status"] == "unknown_held"
    assert denied_reconcile.status_code == 403
    assert reconciled.status_code == 200
    assert reconciled.json()["status"] == "reconciled"
