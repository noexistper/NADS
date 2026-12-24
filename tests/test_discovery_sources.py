import asyncio

import app.discovery.discovery_service as discovery_service
from app.schemas.model import ProviderType


def test_discovery_service_includes_registered_cloud_and_huggingface_sources(
    monkeypatch,
):
    calls = []

    async def fake_discover_from_provider(provider_name):
        calls.append(provider_name)
        models = {
            "anthropic": [{"model_id": "anthropic:claude-test"}],
            "gemini": [{"model_id": "gemini:gemini-test"}],
            "custom": [{"model_id": "custom:registered-model"}],
            "huggingface": [{
                "model_id": "huggingface:org/example-chat",
                "providers": [{"provider": "router-provider"}],
            }],
        }.get(provider_name, [])
        return {
            "success": True,
            "models": models,
            "model_count": len(models),
        }

    async def fake_search_huggingface(query="", limit=10):
        return [
            {
                "model_id": "huggingface:org/example-chat",
                "name": "org/example-chat",
                "downloads": 10,
            },
            {"model_id": "huggingface:org/search-only"},
        ]

    async def fake_search_github(query="", limit=10):
        return []

    monkeypatch.setattr(
        discovery_service.provider_manager,
        "discover_from_provider",
        fake_discover_from_provider,
    )
    monkeypatch.setattr(
        discovery_service,
        "search_huggingface",
        fake_search_huggingface,
    )
    monkeypatch.setattr(discovery_service, "search_github", fake_search_github)

    result = asyncio.run(discovery_service.discover_all(query="test", limit=5))

    assert calls == [
        "ollama",
        "openai",
        "anthropic",
        "gemini",
        "huggingface",
        "custom",
    ]
    assert result["sources"]["anthropic"] == [
        {"model_id": "anthropic:claude-test"}
    ]
    assert result["sources"]["gemini"] == [
        {"model_id": "gemini:gemini-test"}
    ]
    assert result["sources"]["custom"] == [
        {"model_id": "custom:registered-model"}
    ]
    huggingface_models = {
        model["model_id"]: model
        for model in result["sources"]["huggingface"]
    }
    assert set(huggingface_models) == {
        "huggingface:org/example-chat",
        "huggingface:org/search-only",
    }
    assert huggingface_models["huggingface:org/example-chat"]["providers"] == [
        {"provider": "router-provider"}
    ]
    assert huggingface_models["huggingface:org/example-chat"]["downloads"] == 10


def test_huggingface_embedding_task_is_normalized_as_confirmed_capability():
    models, errors = discovery_service.normalize_items(
        [{
            "model_id": "huggingface:org/embed-model",
            "task": "feature-extraction",
        }],
        provider="huggingface",
        provider_type=ProviderType.HUGGINGFACE,
    )

    assert errors == []
    assert models[0].capabilities.embeddings is True
    assert models[0].capability_evidence["embeddings"] == "declared"


def test_huggingface_video_task_is_normalized_as_confirmed_capability():
    models, errors = discovery_service.normalize_items(
        [{
            "model_id": "huggingface:org/video-model",
            "task": "text-to-video",
        }],
        provider="huggingface",
        provider_type=ProviderType.HUGGINGFACE,
    )

    assert errors == []
    assert models[0].capabilities.video_generation is True
    assert models[0].capability_evidence["video_generation"] == "declared"

