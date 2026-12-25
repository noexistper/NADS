"""Offline acceptance using the actual manager, API routes, leases and SQLite artifacts."""
import asyncio
import base64
import hashlib
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import benchmarks, workspaces
from app.database import artifact_repository as artifacts, benchmark_repository as history
from app.database.agent_job_repository import AgentJobRepository
from app.database.benchmark_definition_repository import BenchmarkDefinitionRepository
from app.database.connection import Base
from app.providers.base import BaseProvider
from app.providers.provider_manager import ProviderManager
from app.workspaces.artifact_dispatch import ArtifactDispatchService
from app.workspaces.service import WorkspaceService


WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + bytes(28)
MP4 = b"\x00\x00\x00\x14ftypisom" + bytes(8)
PNG = b"\x89PNG\r\n\x1a\n" + bytes(40)


class MediaLab(BaseProvider):
    execution_scope = "local"
    provider_name = "field-lab-39"
    supports_image_input = True

    def __init__(self):
        self.calls = []
        self.fail = False

    async def is_available(self):
        return True

    async def discover_models(self):
        return []

    async def generate(self, model, prompt, **options):
        self.calls.append("vision")
        assert options["image_data_urls"][0].endswith(base64.b64encode(PNG).decode())
        return {"response": "purple", "input_tokens": 6, "output_tokens": 1}

    async def synthesize_speech(self, model, text, voice, response_format):
        self.calls.append("speech")
        assert voice == "alto" and response_format == "wav"
        return {"audio": b"wrong" if self.fail else WAV, "mime_type": "audio/wav", "input_tokens": 2,
                "model": "voice"}

    async def generate_video(self, **kwargs):
        self.calls.append("video")
        return {"video": MP4, "mime_type": "video/mp4"}

    async def transcribe_audio(self, model, audio, **kwargs):
        self.calls.append("transcript")
        assert audio == WAV
        if self.fail:
            raise RuntimeError("private provider failure")
        return {"response": "purple"}


@pytest.fixture
def lab(tmp_path, monkeypatch):
    db = create_engine(f"sqlite:///{tmp_path / 'acceptance.sqlite'}")
    Base.metadata.create_all(db)
    sessions = sessionmaker(bind=db)
    for module in [artifacts, history]:
        monkeypatch.setattr(module, "SessionLocal", sessions)
        monkeypatch.setattr(module, "create_database", lambda: None)
    monkeypatch.setenv("NADS_API_KEY", "test-admin")
    monkeypatch.setenv("NADS_OPERATOR_API_KEY", "test-operator")
    workspace = WorkspaceService(tmp_path / "projects")
    wid = workspace.create("Media")["workspace_id"]
    provider = MediaLab()
    manager = ProviderManager()
    manager.register(provider)
    monkeypatch.setattr(manager, "_record_execution", lambda *args, **kwargs: None)
    definitions = BenchmarkDefinitionRepository(sessions, lambda: None)
    records = history.BenchmarkRepository()
    for module in (benchmarks, workspaces):
        monkeypatch.setattr(module, "benchmark_definition_repository", definitions)
        monkeypatch.setattr(module, "benchmark_repository", records)
    store = artifacts.ArtifactRepository()
    jobs = AgentJobRepository(sessions)
    for attr, value in dict(workspace_service=workspace, artifact_repository=store,
                            provider_manager=manager, agent_job_repository=jobs,
                            artifact_dispatch_service=ArtifactDispatchService(store, manager)).items():
        monkeypatch.setattr(workspaces, attr, value)
    def model(mid):
        return dict(model_id=mid, provider=provider.provider_name, name=mid, provider_type="unknown",
                    capabilities=dict(vision=True, audio=True, speech_generation=True, video_generation=True),
                    metadata=dict(input_contracts=[dict(format=f, supports_artifact_reference=True)
                                                   for f in ("text/plain", "image/png", "audio/wav")],
                                  output_formats=["text/plain", "audio/wav", "video/mp4"]))
    monkeypatch.setattr(workspaces, "model_repository", SimpleNamespace(get=model))
    app = FastAPI()
    app.include_router(benchmarks.router)
    app.include_router(workspaces.router)
    with TestClient(app, headers={"Authorization": "Bearer test-admin"}) as client:
        yield SimpleNamespace(client=client, wid=wid, path="/api/v1/workspaces/" + wid, provider=provider,
                              store=store, jobs=jobs, sessions=sessions, workspace=workspace)
    db.dispose()


@pytest.mark.parametrize("operation,fixture,output,expected", [
    ("image_input", ("image/png", PNG), "text/plain", b"purple"),
    ("audio_transcription", ("audio/wav", WAV), "text/plain", b"purple"),
    ("speech_generation", None, "audio/wav", WAV),
    ("video_generation", None, "video/mp4", MP4),
])
def test_media_benchmark_authorization_storage_and_history(lab, operation, fixture, output, expected):
    client = lab.client
    test = {"prompt": "purple", "evaluation_method": "rubric", "rubric": [{"any_of": ["purple"]}]}
    if not fixture:
        test = {"prompt": "purple", "evaluation_method": "media_contract",
                "expected_sha256": hashlib.sha256(expected).hexdigest()}
    definition = dict(name="Media test", operation=operation, capability="private.signal.v3",
                      output_format=output, prompts=[test])
    if output == "audio/wav":
        definition["voice"] = "alto"
    assert client.put("/api/v1/benchmarks/definitions/probe", json=definition).status_code == 200
    body = dict(category="probe", model_id="unseen")
    if fixture:
        body["fixture"] = lab.store.create(lab.wid, fixture[1], fixture[0], fixture[0], {}).model_dump()
    url = lab.path + "/benchmarks"
    assert client.post(url, json=body).status_code == 403
    body["data_sharing_authorized"] = True
    if fixture:
        private = lab.workspace.create("Other", owner_id="another")["workspace_id"]
        assert client.post(url.replace(lab.wid, private), json=body,
                           headers={"Authorization": "Bearer test-operator"}).status_code == 403
        invalid = {**body, "fixture": {**body["fixture"], "sha256": "0" * 64}}
        assert client.post(url, json=invalid).status_code == 422
    lab.provider.execution_scope = "external"
    assert client.post(url, json=body).status_code == 403
    assert lab.provider.calls == []
    lab.provider.execution_scope = "local"
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    run = client.get("/api/v1/benchmarks/" + response.json()["benchmark_id"]).json()
    assert run["score_percent"] == 100 and len(lab.provider.calls) == 1
    case = run["results"][0]
    assert case["response"] is None and case["operation"] == operation
    measurement = case["metadata"]["measurement"]
    assert measurement["workspace_id"] == lab.wid and measurement["host_available_bytes_before"] > 0
    assert lab.store.get(lab.wid, measurement["output"]["artifact_id"])["content"] == expected
    assert run["cost_accounting"]["amount"] == 0


def test_durable_speech_handover_restart_and_fencing(lab):
    ref = lab.store.create(lab.wid, b"purple", "text/plain", "text/plain", {})
    body = {"input": {"parts": [{"content_kind": "text", "format": "text/plain", "artifact": ref.model_dump()}]},
            "stages": [{"model_id": "voice", "output_format": "audio/wav", "voice": "alto"},
                       {"model_id": "listener"}], "data_sharing_authorized": True}
    queued = lab.client.post(lab.path + "/artifacts/dispatch-pipeline/jobs", json=body)
    assert queued.status_code == 202, queued.text
    jid, payload = lab.jobs.claim_next(900)
    original = lab.jobs.checkpoint_pipeline_stage
    def interrupt(*args):
        assert original(*args)
        raise RuntimeError("interruption")
    lab.jobs.checkpoint_pipeline_stage = interrupt
    with pytest.raises(RuntimeError, match="interruption"):
        asyncio.run(workspaces.run_queued_artifact_pipeline(dict(payload, job_id=jid)))
    restarted = AgentJobRepository(lab.sessions)
    workspaces.agent_job_repository = restarted
    restarted.finish(jid, "interrupted", lease_id=payload["_lease_id"])
    assert restarted.resume(jid)
    _, fresh = restarted.claim_next(900)
    assert not original(jid, payload["_lease_id"], fresh["completed_stages"][0])
    assert restarted.claim_next(900) is None
    result = asyncio.run(workspaces.run_queued_artifact_pipeline(dict(fresh, job_id=jid)))
    assert lab.provider.calls == ["speech", "transcript"]
    assert result["output"]["parts"][0]["format"] == "text/plain"


def test_invalid_speech_bytes_are_never_persisted(lab):
    lab.provider.fail = True
    body = {"input": {"parts": [{"content_kind": "text", "format": "text/plain", "inline_data": "purple"}]},
            "model_id": "voice", "output_format": "audio/wav", "voice": "alto"}
    assert lab.client.post(lab.path + "/artifacts/dispatch", json=body).status_code == 422
    assert lab.store.list_for_workspace(lab.wid) == []


class Extractor(MediaLab):
    provider_name = "wave-lens"

    async def embed(self, model, inputs):
        self.calls.append(inputs)
        return {"embeddings": [[0.25, 0.75]]}


class Analyst(MediaLab):
    provider_name = "spectra-grid"

    async def generate(self, model, prompt, **kwargs):
        self.calls.append((model, prompt))
        if "embedding input" in prompt:
            assert "[0.25,0.75]" in prompt
        return {"response": "conflict" if self.fail and model == "mirror" else "agree"}


def test_heterogeneous_recommend_confirm_verify_and_recover(lab, monkeypatch):
    from app.intelligence import model_allocator as allocation
    from app.intelligence.model_registry import model_registry
    from app.schemas.model import ModelRecord
    import hashlib

    manager = workspaces.provider_manager
    feature, analyst = Extractor(), Analyst()
    for provider in (feature, analyst):
        manager.register(provider)
    monkeypatch.setattr(allocation, "provider_manager", manager)
    monkeypatch.setattr(model_registry, "_models", {})
    vector = "application/vnd.nads.vector+json"
    formats = [("embedding", vector), ("code", "text/x-source"),
               ("code", "text/x-source"), ("document", "text/markdown")]
    stages = []
    for index, (mid, ins, deps) in enumerate([
        ("sensor", "text/plain", []), ("principal", vector, [0]),
        ("mirror", vector, [0]), ("editor", "text/x-source", [1, 2]),
    ]):
        kind, fmt = formats[index]
        model_registry.register(ModelRecord(
            model_id=mid, provider=(feature if not index else analyst).provider_name,
            provider_type="unseen-runtime", name=mid, status="available",
            capabilities={"embeddings": index == 0, "field.v8": True},
            metadata={"input_contracts": [{"format": ins, "supports_artifact_reference": True}],
                      "output_formats": [fmt]},
        ))
        stages.append(dict(output_content_kind=kind, output_format=fmt, depends_on=deps,
                           require_agreement=index == 3, capabilities=["field.v8"]))
    monkeypatch.setattr(workspaces, "model_repository", SimpleNamespace(
        get=lambda mid: model_registry.get(mid).model_dump()))
    goal = dict(input_format="text/plain", input_content_kind="text", stages=stages)
    path = lab.path + "/artifacts/"
    team = lab.client.post(path+"recommend", json=goal)
    assert team.status_code == 200, team.text
    assert not feature.calls and not analyst.calls
    choices = [s["selected"]["model_id"] for s in team.json()["stages"]]
    assert choices[0] == "sensor" and choices[-1] == "editor" and set(choices[1:3]) == {"mirror", "principal"}
    for spec, mid in zip(stages, choices):
        spec.pop("capabilities")
        spec["model_id"] = mid
    stages[-1]["expected_sha256"] = hashlib.sha256(b"agree").hexdigest()
    ref = lab.store.create(lab.wid, b"frequency", "text/plain", "text/plain", {})
    body = dict(input={"parts": [dict(content_kind="text", format="text/plain", artifact=ref.model_dump())]},
                stages=stages, data_sharing_authorized=True)
    queued = lab.client.post(path+"dispatch-pipeline/jobs", json=body)
    assert queued.status_code == 202, queued.text
    jid, payload = lab.jobs.claim_next(900)
    result = asyncio.run(workspaces.run_queued_artifact_pipeline(dict(payload, job_id=jid)))
    assert result["stages"][-1]["verification"]["independent_agreement"]
    assert feature.calls == [["frequency"]]
    assert len(analyst.calls) == 3
    assert "code input" in analyst.calls[-1][1]
    analyst.fail = True
    conflict = lab.client.post(path+"dispatch-pipeline", json=body)
    assert conflict.status_code == 422 and "conflicting" in conflict.text
    assert len(analyst.calls) == 5
    stages[0]["expected_sha256"] = "0" * 64
    stored_before = len(lab.store.list_for_workspace(lab.wid))
    denied = lab.client.post(path+"dispatch-pipeline", json=body)
    assert denied.status_code == 422 and "digest" in denied.text
    assert len(analyst.calls) == 5
    assert len(lab.store.list_for_workspace(lab.wid)) == stored_before
