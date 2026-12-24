from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.intelligence as intelligence_api
from app.schemas.execution import (
    EmbeddingResult,
    ExecutionResult,
    VideoGenerationResult,
)


def create_client():
    app = FastAPI()
    app.include_router(intelligence_api.router)
    return TestClient(app)


def test_task_execution_routes_to_allocated_model_and_preserves_history_option(
    monkeypatch,
):
    monkeypatch.setenv("NADS_API_KEY", "task-test-key")
    calls = []
    allocation = {
        "status": "allocated",
        "selected_model": {
            "provider": "ollama",
            "model_id": "local-coder",
        },
    }

    monkeypatch.setattr(
        intelligence_api.model_allocator,
        "allocate",
        lambda **kwargs: allocation,
    )
    monkeypatch.setattr(
        intelligence_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "ollama" else None,
    )

    async def fake_generate(**kwargs):
        calls.append(kwargs)
        return ExecutionResult(
            success=True,
            provider="ollama",
            model_id="local-coder",
            response="def answer(): return 42",
            execution_time_ms=12.0,
        )

    monkeypatch.setattr(intelligence_api.provider_manager, "generate", fake_generate)

    response = create_client().post(
        "/api/v1/intelligence/execute",
        headers={"Authorization": "Bearer task-test-key"},
        json={
            "task": "Write a Python script that returns 42.",
            "instructions": "Return code only.",
            "max_output_tokens": 300,
            "options": {"temperature": 0.1},
            "record_history": False,
            "budget_scope_id": "project-objective-r5",
        },
    )

    assert response.status_code == 200
    assert response.json()["execution"]["response"] == "def answer(): return 42"
    assert calls == [
        {
            "provider_name": "ollama",
            "model": "local-coder",
            "prompt": "Write a Python script that returns 42.",
            "instructions": "Return code only.",
            "max_output_tokens": 300,
            "options": {"temperature": 0.1},
            "record_history": False,
            "budget_scope_id": "project-objective-r5",
        }
    ]


def test_task_execution_forwards_user_selected_model_to_allocator(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "task-test-key")
    allocation_calls = []
    monkeypatch.setattr(
        intelligence_api.model_allocator,
        "allocate",
        lambda **kwargs: allocation_calls.append(kwargs) or {
            "status": "no_suitable_model",
            "selected_model": None,
            "candidate_count": 0,
        },
    )

    response = create_client().post(
        "/api/v1/intelligence/execute",
        headers={"Authorization": "Bearer task-test-key"},
        json={"task": "Summarise this report.", "model_id": "local:chosen"},
    )

    assert response.status_code == 422
    assert allocation_calls[0]["preferred_model_id"] == "local:chosen"


def test_task_execution_forwards_open_vocabulary_capability_requirements(monkeypatch):
    monkeypatch.setenv("NADS_API_KEY", "task-test-key")
    allocation_calls = []
    monkeypatch.setattr(
        intelligence_api.model_allocator,
        "allocate",
        lambda **kwargs: allocation_calls.append(kwargs) or {
            "status": "no_suitable_model",
            "selected_model": None,
            "candidate_count": 0,
        },
    )

    response = create_client().post(
        "/api/v1/intelligence/execute",
        headers={"Authorization": "Bearer task-test-key"},
        json={
            "task": "Coordinate the research robot.",
            "required_capabilities": ["robotics_navigation"],
        },
    )

    assert response.status_code == 422
    assert "robotics_navigation" in allocation_calls[0]["required_capabilities"]
    assert allocation_calls[0]["require_execution_adapter"] is True


def test_task_execution_rejects_unsupported_modalities_without_provider_call(
    monkeypatch,
):
    monkeypatch.setenv("NADS_API_KEY", "task-test-key")
    called = False

    async def fake_generate(**kwargs):
        nonlocal called
        called = True
        raise AssertionError("Unsupported task must not call a provider.")

    monkeypatch.setattr(intelligence_api.provider_manager, "generate", fake_generate)

    response = create_client().post(
        "/api/v1/intelligence/execute",
        headers={"Authorization": "Bearer task-test-key"},
        json={"task": "Analyze this image and extract the text."},
    )

    assert response.status_code == 422
    assert "unsupported_categories" in response.json()["detail"]
    assert called is False


def test_task_execution_returns_allocation_failure_without_provider_call(
    monkeypatch,
):
    monkeypatch.setenv("NADS_API_KEY", "task-test-key")
    monkeypatch.setattr(
        intelligence_api.model_allocator,
        "allocate",
        lambda **kwargs: {
            "status": "no_suitable_model",
            "selected_model": None,
            "candidate_count": 0,
        },
    )
    monkeypatch.setattr(
        intelligence_api.provider_manager,
        "generate",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("No provider should be called without allocation.")
        ),
    )

    response = create_client().post(
        "/api/v1/intelligence/execute",
        headers={"Authorization": "Bearer task-test-key"},
        json={"task": "Write a Python script that returns 42."},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["model_allocation"]["status"] == (
        "no_suitable_model"
    )


def test_task_execution_routes_embedding_tasks_to_embedding_capability(
    monkeypatch,
):
    monkeypatch.setenv("NADS_API_KEY", "task-test-key")
    allocation_calls = []
    embedding_calls = []
    monkeypatch.setattr(
        intelligence_api.model_allocator,
        "allocate",
        lambda **kwargs: allocation_calls.append(kwargs) or {
            "status": "allocated",
            "selected_model": {
                "provider": "huggingface",
                "model_id": "huggingface:org/embed-model",
            },
        },
    )
    monkeypatch.setattr(
        intelligence_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "huggingface" else None,
    )

    async def fake_embed(**kwargs):
        embedding_calls.append(kwargs)
        return EmbeddingResult(
            provider="huggingface",
            model_id="org/embed-model",
            embeddings=[[0.2, 0.8]],
            dimensions=2,
        )

    monkeypatch.setattr(intelligence_api.provider_manager, "embed", fake_embed)
    monkeypatch.setattr(
        intelligence_api.provider_manager,
        "generate",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("Embedding tasks must use the embedding path.")
        ),
    )

    response = create_client().post(
        "/api/v1/intelligence/execute",
        headers={"Authorization": "Bearer task-test-key"},
        json={
            "task": "Generate embeddings for this sentence.",
            "record_history": False,
            "budget_scope_id": "project-objective-r5",
        },
    )

    assert response.status_code == 200
    assert response.json()["execution"]["embeddings"] == [[0.2, 0.8]]
    assert allocation_calls[0]["required_capabilities"] == ["embeddings"]
    assert embedding_calls == [{
        "provider_name": "huggingface",
        "model": "huggingface:org/embed-model",
        "inputs": ["Generate embeddings for this sentence."],
        "record_history": False,
        "budget_scope_id": "project-objective-r5",
    }]


def test_task_execution_allocates_video_capability_and_generates_video(
    monkeypatch,
):
    monkeypatch.setenv("NADS_API_KEY", "task-test-key")
    allocation_calls = []
    video_calls = []
    task = "Generate a video of a calm forest at sunrise."
    allocation = {
        "status": "allocated",
        "selected_model": {
            "provider": "huggingface",
            "model_id": "huggingface:org/video-model",
        },
    }
    monkeypatch.setattr(
        intelligence_api.model_allocator,
        "allocate",
        lambda **kwargs: allocation_calls.append(kwargs) or allocation,
    )
    monkeypatch.setattr(
        intelligence_api.provider_manager,
        "get_provider",
        lambda provider: object() if provider == "huggingface" else None,
    )

    async def fake_generate_video(**kwargs):
        video_calls.append(kwargs)
        return VideoGenerationResult(
            provider="huggingface",
            model_id="org/video-model",
            video_base64="AAAAGGZ0eXBtcDQy",
            mime_type="video/mp4",
            video_bytes=12,
        )

    monkeypatch.setattr(
        intelligence_api.provider_manager,
        "generate_video",
        fake_generate_video,
    )
    monkeypatch.setattr(
        intelligence_api.provider_manager,
        "generate",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("Video tasks must use the video generation path.")
        ),
    )

    response = create_client().post(
        "/api/v1/intelligence/execute",
        headers={"Authorization": "Bearer task-test-key"},
        json={"task": task, "record_history": False, "budget_scope_id": "project-objective-r5"},
    )

    assert response.status_code == 200
    assert response.json()["execution"]["mime_type"] == "video/mp4"
    assert allocation_calls[0]["required_capabilities"] == ["video_generation"]
    assert video_calls == [{
        "provider_name": "huggingface",
        "model": "huggingface:org/video-model",
        "prompt": task,
        "record_history": False,
        "budget_scope_id": "project-objective-r5",
    }]
