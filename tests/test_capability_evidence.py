from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import models as models_api
from app.database.connection import Base, upgrade_model_record_schema
from app.database.model_repository import ModelRepository
from app.intelligence.model_registry import ModelRegistry
from app.schemas.model import ModelCapabilities, ModelRecord, ModelStatus


def test_expired_open_capability_evidence_is_unknown_to_evaluator_and_dispatch_readiness():
    from app.intelligence.model_evaluator import ModelEvaluator

    model = ModelRecord(
        model_id="private-runtime:expired-capability",
        name="Expired capability record", provider="private-runtime", provider_type="custom",
        status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(terrain_forecasting=True),
        capability_evidence={"terrain_forecasting": "verified"},
        capability_evidence_details={"terrain_forecasting": {
            "source": "measured-evaluation:run-1",
            "observed_at": datetime.now(timezone.utc) - timedelta(days=3),
            "expires_at": datetime.now(timezone.utc) - timedelta(days=1),
        }},
    )
    assert model.capability_evidence_status("terrain_forecasting") == "expired"
    evaluated = ModelEvaluator().evaluate(model)
    assert evaluated["capability_evidence"]["terrain_forecasting"]["status"] == "unknown"
    assert evaluated["capability_evidence"]["terrain_forecasting"]["source"] == "expired_capability_evidence"


def test_capability_evidence_details_persist_across_repository_reopen(tmp_path, monkeypatch):
    repository_module = __import__("app.database.model_repository", fromlist=["SessionLocal"])
    engine = create_engine(f"sqlite:///{(tmp_path / 'evidence.db').as_posix()}")
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(repository_module, "SessionLocal", sessions)
    monkeypatch.setattr(repository_module, "create_database", lambda: (
        Base.metadata.create_all(engine), upgrade_model_record_schema(engine),
    ))
    repository = ModelRepository()
    observed = datetime.now(timezone.utc) - timedelta(minutes=1)
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    model = ModelRecord(
        model_id="private-runtime:scoped-capability", name="Scoped capability",
        provider="private-runtime", provider_type="custom", status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(trajectory_forecasting=True),
        capability_evidence={"trajectory_forecasting": "declared"},
        capability_evidence_details={"trajectory_forecasting": {
            "source": "operator-contract-review", "observed_at": observed, "expires_at": expires,
        }},
    )
    repository.save_many([model])
    engine.dispose()
    engine = create_engine(f"sqlite:///{(tmp_path / 'evidence.db').as_posix()}")
    sessions.configure(bind=engine)
    repository._database_initialized = False
    reopened = repository.get(model.model_id)
    assert reopened["capability_evidence_details"]["trajectory_forecasting"]["source"] == "operator-contract-review"
    assert ModelRecord.model_validate(reopened).capability_evidence_status("trajectory_forecasting") == "declared"


def test_operator_can_record_audited_open_capability_evidence_with_expiry(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "capability-evidence-admin")
    model = ModelRecord(
        model_id="private:custom-model", name="Custom model", provider="private",
        provider_type="custom", capabilities=ModelCapabilities(),
    )

    class Repository:
        value = model.model_dump(mode="json")

        def get(self, model_id):
            return self.value if model_id == model.model_id else None

        def save_many(self, models):
            self.value = models[0].model_dump(mode="json")
            return {"updated": 1}

    changes = []

    class ChangeRepository:
        def save_many(self, events):
            changes.extend(events)

    registry = ModelRegistry()
    registry.register(model)
    monkeypatch.setattr(models_api, "model_repository", Repository())
    monkeypatch.setattr(models_api, "model_registry", registry)
    monkeypatch.setattr(models_api, "model_change_repository", ChangeRepository())
    app = FastAPI()
    app.include_router(models_api.router)
    response = TestClient(app).put(
        "/api/v1/models/capabilities/trajectory_forecasting/evidence",
        headers={"Authorization": "Bearer capability-evidence-admin"},
        json={
            "model_id": model.model_id, "status": "declared", "source": "operator-contract-review",
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        },
    )
    assert response.status_code == 200
    assert response.json()["evidence"] == "declared"
    assert response.json()["details"]["source"] == "operator-contract-review"
    assert changes[0]["change_type"] == "capability_evidence_updated"
    assert registry.get(model.model_id).capability_evidence_details["trajectory_forecasting"].expires_at is not None
