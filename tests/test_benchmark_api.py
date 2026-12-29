from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.benchmarks as benchmark_api
from app.database.connection import Base
from app.database.benchmark_definition_repository import BenchmarkDefinitionRepository
from app.database.benchmark_repository import BenchmarkRepository
from app.security.api_key import principal_scope


RUN = {
    "benchmark_id": "bench-test-1",
    "provider": "ollama",
    "model_id": "ollama:test-model",
    "total_tests": 2,
    "successful_tests": 2,
    "failed_tests": 0,
    "passed_tests": 1,
    "scored_failed_tests": 1,
    "score_percent": 50.0,
    "category_scores": {"reasoning": 50.0},
    "duration_ms": 20.0,
    "scoring_method": "deterministic_reference_v1",
    "results": [],
    "started_at": "2026-01-01T00:00:00+00:00",
    "completed_at": "2026-01-01T00:00:01+00:00",
}


class FakeEngine:
    def __init__(self):
        self.calls = []

    async def run_benchmark(self, **kwargs):
        self.calls.append(kwargs)
        return dict(RUN)


class FakeRepository:
    def __init__(self):
        self.saved = []
        self.comparison_requests = []
        self.trend_requests = []

    def create(self, run):
        self.saved.append(run)
        return run

    def get(self, benchmark_id):
        return next(
            (run for run in self.saved if run["benchmark_id"] == benchmark_id),
            None,
        )

    def owner_id(self, benchmark_id):
        return None

    def list_all(self, **kwargs):
        return list(self.saved)

    def compare(self, model_ids, category=None, owner_id=None):
        self.comparison_requests.append((model_ids, category))
        return [{"model_id": model_id} for model_id in model_ids]

    def trend(self, model_id, category, limit=20, owner_id=None):
        self.trend_requests.append((model_id, category, limit))
        return [{"model_id": model_id, "category": category, "score_percent": 75.0}]


def create_client():
    app = FastAPI()
    app.include_router(benchmark_api.router)
    return TestClient(app)


def test_benchmark_api_runs_persists_and_compares(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-nads-key")
    engine = FakeEngine()
    repository = FakeRepository()
    monkeypatch.setattr(benchmark_api, "benchmark_engine", engine)
    monkeypatch.setattr(benchmark_api, "benchmark_repository", repository)
    monkeypatch.setattr(
        benchmark_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "ollama" else None,
    )
    client = create_client()
    headers = {"Authorization": "Bearer test-nads-key"}

    run_response = client.post(
        "/api/v1/benchmarks/run",
        headers=headers,
        json={
            "provider": "ollama",
            "model_id": "ollama:test-model",
            "categories": ["reasoning"],
            "budget_scope_id": "project-benchmark-r3",
        },
    )

    assert run_response.status_code == 200
    assert run_response.json()["score_percent"] == 50.0
    assert repository.saved == [RUN]
    assert engine.calls == [{
        "provider": "ollama",
        "model_id": "ollama:test-model",
        "categories": ["reasoning"],
        "budget_scope_id": "project-benchmark-r3",
    }]

    list_response = client.get("/api/v1/benchmarks/", headers=headers)
    comparison_response = client.get(
        "/api/v1/benchmarks/compare?model_ids=ollama%3Atest-model",
        headers=headers,
    )

    assert list_response.status_code == 200
    assert list_response.json()["count"] == 1
    assert comparison_response.status_code == 200
    assert comparison_response.json()["comparison"] == [
        {"model_id": "ollama:test-model"}
    ]

    category_response = client.get(
        "/api/v1/benchmarks/compare?model_ids=ollama%3Atest-model&category=coding",
        headers=headers,
    )
    assert category_response.status_code == 200
    assert repository.comparison_requests[-1] == (["ollama:test-model"], "coding")

    trend_response = client.get(
        "/api/v1/benchmarks/trends?model_id=ollama%3Atest-model&category=reasoning&limit=12",
        headers=headers,
    )
    assert trend_response.status_code == 200
    assert trend_response.json()["count"] == 1
    assert repository.trend_requests[-1] == (
        "ollama:test-model",
        "reasoning",
        12,
    )


def test_benchmark_api_rejects_unknown_provider(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-nads-key")
    monkeypatch.setattr(
        benchmark_api.provider_manager,
        "get_provider",
        lambda provider: None,
    )

    response = create_client().post(
        "/api/v1/benchmarks/run",
        headers={"Authorization": "Bearer test-nads-key"},
        json={"provider": "missing", "model_id": "model"},
    )

    assert response.status_code == 404


def test_benchmark_history_is_credential_scoped_and_admin_visible(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "benchmark-admin-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", "benchmark-reader-key")
    requested_owners = []

    class OwnedRepository(FakeRepository):
        def __init__(self):
            super().__init__()
            self.saved = [RUN]

        def owner_id(self, benchmark_id):
            return "credential_owner_a" if benchmark_id == RUN["benchmark_id"] else None

        def list_all(self, **kwargs):
            requested_owners.append(kwargs.get("owner_id"))
            owner_id = kwargs.get("owner_id")
            return [run for run in self.saved if owner_id is None or self.owner_id(run["benchmark_id"]) == owner_id]

        def compare(self, model_ids, category=None, owner_id=None):
            requested_owners.append(owner_id)
            return []

        def trend(self, model_id, category, limit=20, owner_id=None):
            requested_owners.append(owner_id)
            return []

    repository = OwnedRepository()
    monkeypatch.setattr(benchmark_api, "benchmark_repository", repository)
    principal = "credential_owner_a"
    monkeypatch.setattr(benchmark_api, "get_current_principal_id", lambda: principal)
    client = create_client()
    reader = {"Authorization": "Bearer benchmark-reader-key"}

    assert client.get("/api/v1/benchmarks/", headers=reader).json()["count"] == 1
    assert client.get("/api/v1/benchmarks/bench-test-1", headers=reader).status_code == 200
    client.get("/api/v1/benchmarks/compare?model_ids=ollama%3Atest-model", headers=reader)
    client.get("/api/v1/benchmarks/trends?model_id=ollama%3Atest-model&category=reasoning", headers=reader)
    assert requested_owners == [principal, principal, principal]

    principal = "credential_owner_b"
    assert client.get("/api/v1/benchmarks/bench-test-1", headers=reader).status_code == 404
    assert client.get("/api/v1/benchmarks/bench-legacy", headers=reader).status_code == 404
    assert client.get("/api/v1/benchmarks/", headers=reader).json()["benchmarks"] == []
    admin = {"Authorization": "Bearer benchmark-admin-key"}
    assert client.get("/api/v1/benchmarks/bench-test-1", headers=admin).status_code == 200
    assert client.get("/api/v1/benchmarks/", headers=admin).json()["count"] == 1


def test_benchmark_repository_persists_and_filters_private_owner(tmp_path, monkeypatch):
    import app.database.benchmark_repository as repository_module

    engine = create_engine(f"sqlite:///{tmp_path / 'owned-benchmarks.sqlite'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(repository_module, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(repository_module, "create_database", lambda: None)
    repository = BenchmarkRepository()
    with principal_scope("credential_owner_a"):
        owned = repository.create(dict(RUN))
    legacy_run = {**RUN, "benchmark_id": "bench-legacy"}
    with principal_scope(None):
        legacy = repository.create(legacy_run)

    assert "owner_id" not in owned
    assert repository.owner_id("bench-test-1") == "credential_owner_a"
    assert repository.owner_id("bench-legacy") is None
    visible = repository.list_all(owner_id="credential_owner_a")
    assert {item["benchmark_id"] for item in visible} == {"bench-test-1"}
    assert repository.list_all(owner_id="credential_owner_b") == []
    assert {item["benchmark_id"] for item in repository.list_all()} == {"bench-test-1", "bench-legacy"}
    assert repository.owner_id("bench-test-1") not in owned
    engine.dispose()


def test_custom_benchmark_definition_is_operator_managed_and_persistent(tmp_path, monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-admin-benchmark-key")
    engine = create_engine(f"sqlite:///{tmp_path / 'custom-benchmarks.sqlite'}")
    Base.metadata.create_all(engine)
    repository = BenchmarkDefinitionRepository(
        session_factory=sessionmaker(bind=engine), initializer=lambda: None,
    )
    monkeypatch.setattr(benchmark_api, "benchmark_definition_repository", repository)
    client = create_client()
    definition = {
        "name": "Private spatial capability",
        "description": "Deterministic custom evaluation",
        "capability": "spatial_reasoning_v2",
        "prompts": [{
            "prompt": "A private test prompt", "evaluation_method": "rubric",
            "rubric": [{"label": "mentions axes", "any_of": ["three axes", "x y z"]}],
        }],
    }
    try:
        response = client.put(
            "/api/v1/benchmarks/definitions/spatial-reasoning-v2",
            headers={"Authorization": "Bearer test-admin-benchmark-key"}, json=definition,
        )
        listed = client.get(
            "/api/v1/benchmarks/definitions",
            headers={"Authorization": "Bearer test-admin-benchmark-key"},
        )
        assert response.status_code == 200
        assert listed.status_code == 200
        assert listed.json()["custom"]["spatial-reasoning-v2"]["capability"] == "spatial_reasoning_v2"
        assert repository.get("spatial-reasoning-v2")["prompts"][0]["evaluation_method"] == "rubric"
        denied = client.put(
            "/api/v1/benchmarks/definitions/other-capability",
            headers={"Authorization": "Bearer read-only"}, json=definition,
        )
        assert denied.status_code == 401
    finally:
        engine.dispose()


def test_custom_benchmark_definition_rejects_unsupported_scoring_configuration(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "test-admin-benchmark-key")
    response = create_client().put(
        "/api/v1/benchmarks/definitions/custom-probe",
        headers={"Authorization": "Bearer test-admin-benchmark-key"},
        json={"name": "Bad", "prompts": [{"prompt": "x", "evaluation_method": "python_exec"}]},
    )
    assert response.status_code == 400


def test_custom_benchmark_definition_accepts_bounded_operational_metrics():
    validated = benchmark_api._validate_definition(
        "runtime-profile",
        benchmark_api.BenchmarkDefinitionRequest(
            name="Runtime profile",
            capability="custom.runtime.v2",
            prompts=[
                {"prompt": "latency", "evaluation_method": "latency_slo", "maximum_execution_time_ms": 250},
                {"prompt": "tokens", "evaluation_method": "token_budget", "maximum_input_tokens": 500},
                {"prompt": "cost", "evaluation_method": "cost_ceiling", "maximum_cost": 0.02},
            ],
        ),
    )
    assert [case["evaluation_method"] for case in validated["prompts"]] == [
        "latency_slo", "token_budget", "cost_ceiling",
    ]
    assert validated["prompts"][1]["maximum_input_tokens"] == 500

    try:
        benchmark_api._validate_definition(
            "invalid-profile",
            benchmark_api.BenchmarkDefinitionRequest(
                name="Unknown cost", prompts=[
                    {"prompt": "cost", "evaluation_method": "cost_ceiling", "maximum_cost": float("inf")},
                ],
            ),
        )
    except Exception as error:
        assert getattr(error, "status_code", None) == 400
    else:
        raise AssertionError("Non-finite budget criteria must fail validation")

