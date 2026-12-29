import base64
import hashlib

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.execution_history as execution_api
from app.database.execution_history_repository import ExecutionHistoryRepository
from app.database.models.execution_history import ExecutionHistory
from app.database.models.execution_metering import ExecutionMetering
from app.database.usage_metering_repository import UsageMeteringRepository
from app.schemas.execution import (
    EmbeddingResult,
    ExecutionResult,
    SpeechGenerationResult,
    VideoGenerationResult,
    ExecutionUsage,
)


def create_client():
    app = FastAPI()
    app.include_router(execution_api.router)
    return TestClient(app)


def test_execution_api_is_disabled_without_nads_api_key(monkeypatch):
    monkeypatch.delenv("NADS_API_KEY", raising=False)

    response = create_client().post(
        "/api/v1/executions/generate",
        json={
            "provider": "ollama",
            "model": "test-model",
            "prompt": "Say hello",
        },
    )

    assert response.status_code == 503
    assert "NADS_API_KEY" in response.json()["detail"]


def test_execution_api_rejects_invalid_bearer_token(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")

    response = create_client().post(
        "/api/v1/executions/generate",
        headers={"Authorization": "Bearer wrong-token"},
        json={
            "provider": "ollama",
            "model": "test-model",
            "prompt": "Say hello",
        },
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_execution_api_forwards_generation_and_history_options(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            success=True,
            provider="ollama",
            model_id="test-model",
            response="Hello",
        )

    monkeypatch.setattr(execution_api.provider_manager, "generate", fake_generate)

    response = create_client().post(
        "/api/v1/executions/generate",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "provider": "ollama",
            "model": "test-model",
            "prompt": "Say hello",
            "options": {"temperature": 0.1},
            "record_history": False,
            "budget_scope_id": "project-demo-42",
        },
    )

    assert response.status_code == 200
    assert response.json()["response"] == "Hello"
    assert calls == [
        {
            "provider_name": "ollama",
            "model": "test-model",
            "prompt": "Say hello",
            "record_history": False,
            "options": {"temperature": 0.1},
            "budget_scope_id": "project-demo-42",
        }
    ]


def test_generic_provider_operation_api_forwards_dynamic_operation_and_authorization(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    calls = []

    async def fake_execute(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            provider=kwargs["provider_name"], model_id=kwargs["model"],
            response='{"route":["ridge","shelter"]}',
            metadata={"operation": kwargs["operation"], "typed_output": {"route": ["ridge", "shelter"]}},
        )

    monkeypatch.setattr(execution_api.provider_manager, "execute_operation", fake_execute)
    response = create_client().post(
        "/api/v1/executions/operation",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "provider": "private-terrain-runtime-r51",
            "model": "private-terrain-runtime-r51:survey-r51",
            "operation": "terrain_forecasting_v5",
            "input_payload": {"start": {"lat": 1.0, "lon": 2.0}},
            "input_schema": {"type": "object", "required": ["start"], "properties": {"start": {"type": "object"}}},
            "output_schema": {"type": "object", "required": ["route"], "properties": {"route": {"type": "array", "items": {"type": "string"}}}},
            "record_history": False,
            "paid_execution_authorized": True,
            "budget_scope_id": "project-general-workflow-r51",
        },
    )

    assert response.status_code == 200
    assert response.json()["metadata"]["typed_output"] == {"route": ["ridge", "shelter"]}
    assert calls == [{
        "provider_name": "private-terrain-runtime-r51",
        "model": "private-terrain-runtime-r51:survey-r51",
        "operation": "terrain_forecasting_v5",
        "input_payload": {"start": {"lat": 1.0, "lon": 2.0}},
        "input_schema": {"type": "object", "required": ["start"], "properties": {"start": {"type": "object"}}},
        "output_schema": {"type": "object", "required": ["route"], "properties": {"route": {"type": "array", "items": {"type": "string"}}}},
        "options": None,
        "max_output_tokens": 2048,
        "record_history": False,
        "paid_execution_authorized": True,
        "budget_scope_id": "project-general-workflow-r51",
    }]


def test_generic_provider_operation_api_rejects_invalid_operation_labels(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    response = create_client().post(
        "/api/v1/executions/operation",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "provider": "private-runtime", "model": "private:model", "operation": "shell;touch",
            "input_payload": {},
        },
    )
    assert response.status_code == 422


def test_generic_provider_operation_api_rejects_unsupported_schema_before_dispatch(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    monkeypatch.setattr(execution_api.provider_manager, "execute_operation", lambda **kwargs: (_ for _ in ()).throw(AssertionError("No dispatch expected")))
    response = create_client().post(
        "/api/v1/executions/operation",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "provider": "private", "model": "private:model", "operation": "future_operation",
            "input_payload": {"value": 1}, "output_schema": {"type": "object", "patternProperties": {}},
        },
    )
    assert response.status_code == 422
    assert "unsupported keywords" in response.json()["detail"][0]["msg"]


def test_embedding_api_forwards_bounded_inputs_and_history_control(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    calls = []

    async def fake_embed(**kwargs):
        calls.append(kwargs)
        return EmbeddingResult(
            provider="huggingface",
            model_id="example/embed-model",
            embeddings=[[0.1, 0.2]],
            dimensions=2,
        )

    monkeypatch.setattr(
        execution_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "huggingface" else None,
    )
    monkeypatch.setattr(execution_api.provider_manager, "embed", fake_embed)

    response = create_client().post(
        "/api/v1/executions/embeddings",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "model": "example/embed-model",
            "inputs": ["A small test sentence."],
            "record_history": False,
            "budget_scope_id": "project-demo-42",
        },
    )

    assert response.status_code == 200
    assert response.json()["embeddings"] == [[0.1, 0.2]]
    assert calls == [{
        "provider_name": "huggingface",
        "model": "example/embed-model",
        "inputs": ["A small test sentence."],
        "record_history": False,
        "budget_scope_id": "project-demo-42",
    }]


def test_image_analysis_api_validates_and_forwards_base64_image(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    calls = []

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            provider="huggingface",
            model_id="org/vision-model",
            response="A small test image.",
        )

    monkeypatch.setattr(
        execution_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "huggingface" else None,
    )
    monkeypatch.setattr(execution_api.provider_manager, "generate", fake_generate)
    image_data = base64.b64encode(b"\x89PNG\r\n\x1a\npayload").decode("ascii")

    response = create_client().post(
        "/api/v1/executions/image-analysis",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "model": "org/vision-model",
            "prompt": "Describe this image.",
            "mime_type": "image/png",
            "image_base64": image_data,
            "record_history": False,
        },
    )

    assert response.status_code == 200
    assert response.json()["response"] == "A small test image."
    assert calls[0]["provider_name"] == "huggingface"
    assert calls[0]["prompt"] == "Describe this image."
    assert calls[0]["image_data_urls"] == [
        f"data:image/png;base64,{image_data}"
    ]
    assert calls[0]["record_history"] is False


def test_image_analysis_api_allocates_confirmed_vision_model_when_unspecified(
    monkeypatch,
):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    calls = []
    allocation_calls = []
    allocation = {
        "status": "allocated",
        "candidate_count": 2,
        "selected_model": {
            "provider": "private-vision-gateway",
            "model_id": "vision-lab/model-r17",
        },
    }
    monkeypatch.setattr(
        execution_api.model_allocator,
        "allocate",
        lambda **kwargs: allocation_calls.append(kwargs) or allocation,
    )
    monkeypatch.setattr(
        execution_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "private-vision-gateway" else None,
    )

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            provider="private-vision-gateway",
            model_id="vision-lab/model-r17",
            response="A small test image.",
        )

    monkeypatch.setattr(execution_api.provider_manager, "generate", fake_generate)
    image_data = base64.b64encode(b"\x89PNG\r\n\x1a\npayload").decode("ascii")
    response = create_client().post(
        "/api/v1/executions/image-analysis",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "prompt": "Describe this image.",
            "mime_type": "image/png",
            "image_base64": image_data,
        },
    )

    assert response.status_code == 200
    assert response.json()["model_id"] == "vision-lab/model-r17"
    assert response.json()["metadata"]["model_selection"] == {
        "method": "capability_allocator",
        "required_capabilities": ["vision"],
        "candidate_count": 2,
    }
    assert allocation_calls == [{
        "required_capabilities": ["vision"],
        "provider_name": None,
        "min_context_length": None,
        "require_execution_adapter": True,
        "required_operation": "generation",
    }]
    assert calls[0]["provider_name"] == "private-vision-gateway"
    assert calls[0]["model"] == "vision-lab/model-r17"


def test_audio_transcription_api_validates_and_forwards_audio(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    calls = []

    async def fake_transcribe_audio(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            provider="huggingface",
            model_id="org/asr-model",
            response="A mocked audio transcript.",
        )

    monkeypatch.setattr(
        execution_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "huggingface" else None,
    )
    monkeypatch.setattr(
        execution_api.provider_manager,
        "transcribe_audio",
        fake_transcribe_audio,
    )
    audio = b"RIFF1234WAVEmock-audio"
    encoded_audio = base64.b64encode(audio).decode("ascii")

    response = create_client().post(
        "/api/v1/executions/audio-transcription",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "model": "org/asr-model",
            "mime_type": "audio/wav",
            "audio_base64": encoded_audio,
            "language": "en",
            "record_history": False,
        },
    )

    assert response.status_code == 200
    assert response.json()["response"] == "A mocked audio transcript."
    assert calls == [{
        "provider_name": "huggingface",
        "model": "org/asr-model",
        "audio": audio,
        "mime_type": "audio/wav",
        "language": "en",
        "record_history": False,
    }]


def test_audio_transcription_api_allocates_confirmed_audio_model_when_unspecified(
    monkeypatch,
):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    allocation_calls = []
    transcribe_calls = []
    allocation = {
        "status": "allocated",
        "candidate_count": 1,
        "selected_model": {
            "provider": "private-audio-runtime",
            "model_id": "asr-lab/model-s12",
        },
    }
    monkeypatch.setattr(
        execution_api.model_allocator,
        "allocate",
        lambda **kwargs: allocation_calls.append(kwargs) or allocation,
    )
    monkeypatch.setattr(
        execution_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "private-audio-runtime" else None,
    )

    async def fake_transcribe_audio(**kwargs):
        transcribe_calls.append(kwargs)
        return ExecutionResult(
            provider="private-audio-runtime",
            model_id="asr-lab/model-s12",
            response="A mocked audio transcript.",
        )

    monkeypatch.setattr(
        execution_api.provider_manager,
        "transcribe_audio",
        fake_transcribe_audio,
    )
    audio = base64.b64encode(b"RIFF1234WAVEmock-audio").decode("ascii")
    response = create_client().post(
        "/api/v1/executions/audio-transcription",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "mime_type": "audio/wav",
            "audio_base64": audio,
        },
    )

    assert response.status_code == 200
    assert response.json()["metadata"]["model_selection"] == {
        "method": "capability_allocator",
        "required_capabilities": ["audio"],
        "candidate_count": 1,
    }
    assert allocation_calls == [{
        "required_capabilities": ["audio"],
        "provider_name": None,
        "min_context_length": None,
        "require_execution_adapter": True,
        "required_operation": "audio_transcription",
    }]
    assert transcribe_calls[0]["provider_name"] == "private-audio-runtime"
    assert transcribe_calls[0]["model"] == "asr-lab/model-s12"


def test_audio_transcription_api_rejects_mime_mismatch(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    response = create_client().post(
        "/api/v1/executions/audio-transcription",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "model": "org/asr-model",
            "mime_type": "audio/wav",
            "audio_base64": base64.b64encode(b"not a wave file").decode("ascii"),
        },
    )

    assert response.status_code == 422


def test_speech_generation_api_forwards_text_voice_and_history_control(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    calls = []

    async def fake_synthesize_speech(**kwargs):
        calls.append(kwargs)
        return SpeechGenerationResult(
            provider="huggingface",
            model_id="org/tts-model",
            audio_base64="SUQz",
            mime_type="audio/mpeg",
            audio_bytes=3,
        )

    monkeypatch.setattr(
        execution_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "huggingface" else None,
    )
    monkeypatch.setattr(
        execution_api.provider_manager,
        "synthesize_speech",
        fake_synthesize_speech,
    )
    response = create_client().post(
        "/api/v1/executions/speech-generation",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "model": "org/tts-model",
            "text": "Hello from NADS.",
            "voice": "af_heart",
            "response_format": "mp3",
            "record_history": False,
        },
    )

    assert response.status_code == 200
    assert response.json()["audio_base64"] == "SUQz"
    assert calls == [{
        "provider_name": "huggingface",
        "model": "org/tts-model",
        "text": "Hello from NADS.",
        "voice": "af_heart",
        "response_format": "mp3",
        "record_history": False,
    }]


def test_speech_generation_auto_selects_unknown_provider_and_model(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    allocation_calls = []
    execution_calls = []
    monkeypatch.setattr(
        execution_api.model_allocator,
        "allocate",
        lambda **kwargs: allocation_calls.append(kwargs) or {
            "status": "allocated",
            "candidate_count": 1,
            "selected_model": {
                "provider": "private-voice-runtime",
                "model_id": "lab-voice/model-z3",
            },
        },
    )
    monkeypatch.setattr(
        execution_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "private-voice-runtime" else None,
    )

    async def fake_synthesize_speech(**kwargs):
        execution_calls.append(kwargs)
        return SpeechGenerationResult(
            provider="private-voice-runtime",
            model_id="lab-voice/model-z3",
            audio_base64="SUQz",
            mime_type="audio/mpeg",
            audio_bytes=3,
        )

    monkeypatch.setattr(
        execution_api.provider_manager, "synthesize_speech", fake_synthesize_speech,
    )
    response = create_client().post(
        "/api/v1/executions/speech-generation",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "provider": "private-voice-runtime",
            "text": "Hello.", "voice": "voice-a", "record_history": False,
        },
    )

    assert response.status_code == 200
    assert response.json()["metadata"]["model_selection"]["required_capabilities"] == [
        "speech_generation"
    ]
    assert allocation_calls[0]["provider_name"] == "private-voice-runtime"
    assert allocation_calls[0]["required_operation"] == "speech_generation"
    assert execution_calls[0]["provider_name"] == "private-voice-runtime"
    assert execution_calls[0]["model"] == "lab-voice/model-z3"


def test_video_generation_api_forwards_bounded_generation_options(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    calls = []

    async def fake_generate_video(**kwargs):
        calls.append(kwargs)
        return VideoGenerationResult(
            provider="huggingface",
            model_id="org/video-model",
            video_base64="AAAAGGZ0eXBtcDQy",
            mime_type="video/mp4",
            video_bytes=12,
        )

    monkeypatch.setattr(
        execution_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "huggingface" else None,
    )
    monkeypatch.setattr(
        execution_api.provider_manager,
        "generate_video",
        fake_generate_video,
    )
    response = create_client().post(
        "/api/v1/executions/video-generation",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "model": "org/video-model",
            "prompt": "A calm forest with a slow camera pan.",
            "negative_prompt": ["blurry"],
            "num_frames": 17,
            "num_inference_steps": 20,
            "guidance_scale": 5.0,
            "seed": 42,
            "record_history": False,
        },
    )

    assert response.status_code == 200
    assert response.json()["mime_type"] == "video/mp4"
    assert calls == [{
        "provider_name": "huggingface",
        "model": "org/video-model",
        "prompt": "A calm forest with a slow camera pan.",
        "negative_prompt": ["blurry"],
        "num_frames": 17,
        "num_inference_steps": 20,
        "guidance_scale": 5.0,
        "seed": 42,
        "record_history": False,
    }]


def test_video_generation_auto_selects_unknown_provider_and_model(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "configured-test-token")
    allocation_calls = []
    execution_calls = []
    monkeypatch.setattr(
        execution_api.model_allocator,
        "allocate",
        lambda **kwargs: allocation_calls.append(kwargs) or {
            "status": "allocated",
            "candidate_count": 1,
            "selected_model": {
                "provider": "private-motion-gateway",
                "model_id": "motion-lab/model-v8",
            },
        },
    )
    monkeypatch.setattr(
        execution_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "private-motion-gateway" else None,
    )

    async def fake_generate_video(**kwargs):
        execution_calls.append(kwargs)
        return VideoGenerationResult(
            provider="private-motion-gateway",
            model_id="motion-lab/model-v8",
            video_base64="AAAAGGZ0eXBtcDQy",
            mime_type="video/mp4",
            video_bytes=12,
        )

    monkeypatch.setattr(execution_api.provider_manager, "generate_video", fake_generate_video)
    response = create_client().post(
        "/api/v1/executions/video-generation",
        headers={"Authorization": "Bearer configured-test-token"},
        json={
            "provider": "private-motion-gateway",
            "prompt": "A moving red cube", "record_history": False,
        },
    )

    assert response.status_code == 200
    assert response.json()["metadata"]["model_selection"]["required_capabilities"] == [
        "video_generation"
    ]
    assert allocation_calls[0]["provider_name"] == "private-motion-gateway"
    assert allocation_calls[0]["required_operation"] == "video_generation"
    assert execution_calls[0]["provider_name"] == "private-motion-gateway"
    assert execution_calls[0]["model"] == "motion-lab/model-v8"


def test_read_only_execution_history_is_scoped_to_authenticated_credential(
    monkeypatch, tmp_path,
):
    reader_key = "history-reader-key"
    operator_key = "history-operator-key"
    monkeypatch.setenv("NADS_API_KEY", "history-admin-key")
    monkeypatch.setenv("NADS_READONLY_API_KEY", reader_key)
    monkeypatch.setenv("NADS_OPERATOR_API_KEY", operator_key)
    principal_a = "credential_" + hashlib.sha256(reader_key.encode()).hexdigest()
    principal_b = "credential_" + hashlib.sha256(b"another-user-key").hexdigest()
    engine = create_engine(f"sqlite:///{(tmp_path / 'history.sqlite3').as_posix()}")
    ExecutionHistory.__table__.create(engine)
    ExecutionMetering.__table__.create(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with sessions() as db:
        repository = ExecutionHistoryRepository(db)
        first = repository.create(
            provider="private-provider", model_id="model-a", success=True,
            prompt="private prompt A", response="private response A", total_tokens=7,
            principal_id=principal_a,
            execution_metadata={"cost": {"basis": "pricing_estimate", "amount": 0.02}},
        )
        first_id = first.id
        repository.create(
            provider="private-provider", model_id="model-b", success=True,
            prompt="private prompt B", response="private response B", total_tokens=13,
            principal_id=principal_b,
        )
        repository.create(
            provider="private-provider", model_id="legacy-model", success=True,
            prompt="unowned legacy prompt", response="legacy response", total_tokens=2,
        )
        metering = UsageMeteringRepository(db)
        metering.create(
            provider="private-provider", model_id="model-a", operation="generation",
            principal_id=principal_a, project_id="private-project-a", success=True,
            usage=ExecutionUsage(prompt_tokens=2, completion_tokens=3, total_tokens=5),
            execution_time_ms=5.0, cost={"basis": "unknown", "amount": None},
        )
        metering.create(
            provider="private-provider", model_id="model-b", operation="generation",
            principal_id=principal_b, project_id="private-project-b", success=True,
            usage=ExecutionUsage(prompt_tokens=800, completion_tokens=900, total_tokens=1700),
            execution_time_ms=5.0, cost={"basis": "unknown", "amount": None},
        )

    app = FastAPI()
    app.include_router(execution_api.router)

    def override_get_db():
        with sessions() as db:
            yield db

    app.dependency_overrides[execution_api.get_db] = override_get_db
    with TestClient(app) as client:
        reader_headers = {"Authorization": f"Bearer {reader_key}"}
        reader_list = client.get("/api/v1/executions/", headers=reader_headers).json()
        reader_stats = client.get("/api/v1/executions/statistics", headers=reader_headers).json()
        reader_costs = client.get("/api/v1/executions/cost-summary", headers=reader_headers).json()
        reader_performance = client.get("/api/v1/executions/performance", headers=reader_headers).json()
        reader_comparison = client.post(
            "/api/v1/executions/compare", headers=reader_headers,
            json={"model_ids": ["model-a", "model-b", "legacy-model"]},
        ).json()
        own_detail = client.get(
            f"/api/v1/executions/{first_id}", headers=reader_headers,
        )
        other_detail = client.get(
            f"/api/v1/executions/{first_id + 1}", headers=reader_headers,
        )
        operator_list = client.get(
            "/api/v1/executions/",
            headers={"Authorization": f"Bearer {operator_key}"},
        ).json()

    engine.dispose()
    assert reader_list["total"] == 1
    assert [item["prompt"] for item in reader_list["executions"]] == ["private prompt A"]
    assert reader_stats["total_executions"] == 1
    assert reader_costs["counts"]["pricing_estimate"] == 1
    assert reader_costs["token_usage"] == {
        "input_tokens": 2, "output_tokens": 3, "total_tokens": 12,
        "recorded_executions": 2, "unknown_executions": 0,
        "input_token_records": 1, "output_token_records": 1, "total_token_records": 2,
        "input_token_unknown": 1, "output_token_unknown": 1, "total_token_unknown": 0,
    }
    assert [item["model_id"] for item in reader_performance["performance"]] == ["model-a"]
    assert [item["model_id"] for item in reader_comparison["comparison"]] == ["model-a"]
    assert own_detail.status_code == 200
    assert other_detail.status_code == 404
    assert operator_list["total"] == 3
