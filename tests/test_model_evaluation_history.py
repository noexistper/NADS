from fastapi import FastAPI
from fastapi.testclient import TestClient
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.evaluation as evaluation_api
from app.database.connection import Base
from app.database.model_evaluation_repository import ModelEvaluationRepository
from app.intelligence.model_registry import ModelRegistry
from app.schemas.model import ModelRecord, ModelStatus


def test_model_evaluation_history_persists_and_deduplicates_identical_snapshots(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'evaluation.sqlite'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    repository = ModelEvaluationRepository(sessions, initializer=lambda: None)
    result = {"model_id": "unlisted:private-v42", "capability_evidence": {"navigation": {"status": "declared"}}}
    try:
        first = repository.record("unlisted:private-v42", result)
        repeated = repository.record("unlisted:private-v42", result)
        updated = repository.record("unlisted:private-v42", {**result, "revision": 2})
        history = repository.list_for_model("unlisted:private-v42")
        assert first["changed"] is True
        assert repeated["changed"] is False
        assert updated["changed"] is True
        assert [row["event_id"] for row in history] == [updated["event_id"], first["event_id"]]
        assert history[0]["evaluation"]["revision"] == 2
    finally:
        engine.dispose()


def test_concurrent_identical_evaluations_create_one_history_event(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'evaluation-race.sqlite'}", connect_args={"timeout": 10})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    repositories = [
        ModelEvaluationRepository(sessions, initializer=lambda: None),
        ModelEvaluationRepository(sessions, initializer=lambda: None),
    ]
    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(
                lambda repository: repository.record("parallel:model", {"result": "same"}),
                repositories,
            ))
        assert sum(result["changed"] for result in results) == 1
        assert len(repositories[0].list_for_model("parallel:model")) == 1
    finally:
        engine.dispose()


def test_evaluation_api_records_snapshots_and_exposes_history(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "evaluation-key")
    registry = ModelRegistry()
    model = ModelRecord(
        model_id="custom-lab:unknown-v42", name="Unknown V42",
        provider="custom-lab", provider_type="private-runtime", status=ModelStatus.AVAILABLE,
    )
    registry.register(model)

    class Evaluator:
        def evaluate(self, _model, execution_evidence=None):
            return {"model_id": model.model_id, "assessment": {"evaluation_method": "evidence_based"}}

    class Benchmarks:
        def execution_evidence(self, model_id, owner_id=None):
            assert model_id == model.model_id
            return [{"category": "coding", "benchmark_runs": 1, "total_tests": 1, "passed_tests": 1}]

    class Repository:
        def __init__(self):
            self.events = []

        def record(self, model_id, evaluation, method="evidence_based"):
            self.events.append((model_id, evaluation, method))
            return {"event_id": len(self.events), "changed": True}

        def list_for_model(self, model_id, limit=50, before_id=None):
            return [{"event_id": len(self.events), "model_id": model_id, "method": "evidence_based"}][:limit]

    repository = Repository()
    monkeypatch.setattr(evaluation_api, "model_registry", registry)
    monkeypatch.setattr(evaluation_api, "model_evaluator", Evaluator())
    monkeypatch.setattr(evaluation_api, "benchmark_repository", Benchmarks())
    monkeypatch.setattr(evaluation_api, "model_evaluation_repository", repository)
    app = FastAPI()
    app.include_router(evaluation_api.router)
    client = TestClient(app)
    headers = {"Authorization": "Bearer evaluation-key"}

    evaluated = client.get(f"/api/v1/evaluation/models/{model.model_id}", headers=headers)
    history = client.get(
        f"/api/v1/evaluation/history?model_id={model.model_id}", headers=headers,
    )
    assert evaluated.status_code == 200
    assert evaluated.json()["history"]["changed"] is True
    assert history.status_code == 200
    assert history.json()["evaluations"][0]["method"] == "evidence_based"
    assert len(repository.events) == 1
