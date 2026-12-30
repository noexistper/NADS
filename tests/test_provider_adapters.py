import asyncio
import sys
import types
import pytest

from app.providers.anthropic import AnthropicProvider
from app.providers.gemini import GeminiProvider
from app.providers.huggingface import HuggingFaceProvider
from app.providers import provider_manager as global_provider_manager
from app.providers.ollama import OllamaProvider
from app.providers.openai import OpenAIProvider
from app.providers.provider_manager import ProviderManager
from app.intelligence.model_normalizer import model_normalizer
from app.schemas.model import ProviderType


def test_supported_provider_adapters_are_registered():
    names = {item["provider"] for item in global_provider_manager.list_providers()}

    assert names == {
        "ollama",
        "openai",
        "anthropic",
        "gemini",
        "huggingface",
        "custom",
    }


def test_ollama_generation_accepts_inventory_model_id(monkeypatch):
    calls = []

    def make_client(**kwargs):
        return FakeAsyncClient(
            [FakeResponse({"models": [{"name": "qwen-test"}]})],
            FakeResponse({
                "model": "qwen-test",
                "response": "Hello from Ollama",
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 5,
                "eval_count": 2,
            }),
            calls,
        )

    monkeypatch.setattr(
        "app.providers.ollama.httpx.AsyncClient",
        make_client,
    )
    manager = ProviderManager()
    manager.register(OllamaProvider())

    result = asyncio.run(manager.generate(
        provider_name="ollama",
        model="ollama:qwen-test",
        prompt="Say hello",
        options={"temperature": 0.2},
        format="json",
        record_history=False,
    paid_execution_authorized=True,
    ))

    assert result.success is True
    assert result.response == "Hello from Ollama"
    assert result.model_id == "qwen-test"
    assert result.usage.prompt_tokens == 5
    assert result.usage.completion_tokens == 2
    assert result.finish_reason == "stop"
    assert calls[1][1].endswith("/api/generate")
    assert calls[1][2]["json"] == {
        "model": "qwen-test",
        "prompt": "Say hello",
        "stream": False,
        "think": False,
        "format": "json",
        "options": {"temperature": 0.2, "num_ctx": 4096},
    }


def test_ollama_streaming_normalizes_deltas_usage_and_metadata(monkeypatch):
    calls = []

    class StreamResponse:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        def raise_for_status(self):
            return None

        async def aiter_lines(self):
            yield '{"response":"hello ","done":false}'
            yield '{"response":"world","done":true,"done_reason":"stop","prompt_eval_count":7,"eval_count":3,"total_duration":1000}'

    class StreamClient:
        def __init__(self, **kwargs):
            assert kwargs["trust_env"] is False

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def get(self, url, **kwargs):
            return FakeResponse({"models": []})

        def stream(self, method, url, **kwargs):
            calls.append((method, url, kwargs))
            return StreamResponse()

    monkeypatch.setattr("app.providers.ollama.httpx.AsyncClient", StreamClient)
    manager = ProviderManager()
    manager.register(OllamaProvider())

    async def consume():
        return [event async for event in manager.stream_generate(
            "ollama", "ollama:private-r42", "prompt", paid_execution_authorized=True,
            record_history=False,
        )]

    events = asyncio.run(consume())
    assert [event["type"] for event in events] == ["started", "delta", "delta", "completed"]
    result = events[-1]["result"]
    assert result["response"] == "hello world"
    assert result["usage"] == {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}
    assert result["finish_reason"] == "stop"
    assert result["metadata"]["provider_metadata"]["total_duration"] == 1000
    assert calls[0][2]["json"]["model"] == "private-r42"
    assert calls[0][2]["json"]["stream"] is True


def test_ollama_resource_report_exposes_bounded_resident_vram_evidence(monkeypatch):
    calls = []
    response = FakeResponse({"models": [{
        "name": "private-r42", "model": "private-r42", "size": 6_000_000_000,
        "size_vram": 5_600_000_000, "context_length": 4096,
        "expires_at": "2026-12-24T12:00:00Z", "details": {"private": "omit"},
    }]})
    monkeypatch.setattr(
        "app.providers.ollama.httpx.AsyncClient",
        lambda **kwargs: FakeAsyncClient([response], None, calls),
    )
    provider = OllamaProvider()

    report = asyncio.run(provider.get_resource_report())

    assert provider.adapter_contract()["resource_reporting"] is True
    assert report == {
        "source": "ollama_api_ps",
        "resident_model_count": 1,
        "models": [{
            "name": "private-r42", "model": "private-r42", "size": 6_000_000_000,
            "size_vram": 5_600_000_000, "context_length": 4096,
            "expires_at": "2026-12-24T12:00:00Z",
        }],
    }
    assert calls[0][1].endswith("/api/ps")
    assert calls[0][2] == {}


def test_ollama_discovery_reports_generic_layer_split_for_resource_admission(monkeypatch):
    monkeypatch.setenv("NADS_OLLAMA_NUM_GPU", "20")

    class DiscoveryClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def get(self, url, **kwargs):
            return FakeResponse({"models": [{"name": "local-test", "size": 6_500_000_000,
                                               "details": {"family": "local"}}]})

        async def post(self, url, **kwargs):
            assert url.endswith("/api/show")
            return FakeResponse({"model_info": {"local.block_count": 32}})

    monkeypatch.setattr("app.providers.ollama.httpx.AsyncClient", lambda **kwargs: DiscoveryClient())
    model = asyncio.run(OllamaProvider().discover_models())[0]
    normalized = model_normalizer.normalize(model, provider="ollama", provider_type=ProviderType.LOCAL)

    assert model["runtime_total_layers"] == 32
    assert model["runtime_gpu_layers"] == 20
    assert normalized.provider_metadata["runtime_total_layers"] == 32
    assert normalized.provider_metadata["runtime_gpu_layers"] == 20


def test_ollama_unloads_only_a_reported_resident_model(monkeypatch):
    calls = []
    clients = [
        FakeAsyncClient([FakeResponse({"models": [{"name": "private-r42", "model": "private-r42"}]})],
                        FakeResponse({"done": True, "done_reason": "unload"}), calls),
        FakeAsyncClient([], FakeResponse({"done": True}), calls),
        FakeAsyncClient([FakeResponse({"models": []})], FakeResponse({}), calls),
    ]
    monkeypatch.setattr("app.providers.ollama.httpx.AsyncClient", lambda **kwargs: clients.pop(0))
    provider = OllamaProvider()

    unloaded = asyncio.run(provider.unload_model("ollama:private-r42"))
    absent = asyncio.run(provider.unload_model("private-r99"))

    assert provider.adapter_contract()["model_unloading"] is True
    assert unloaded == {"state": "unloaded", "model": "private-r42"}
    assert absent == {"state": "not_resident", "model": "private-r99"}
    post_calls = [call for call in calls if call[0] == "POST"]
    assert len(post_calls) == 1
    assert post_calls[0][2]["json"] == {
        "model": "private-r42", "prompt": "", "stream": False, "keep_alive": 0,
    }


def test_ollama_honors_system_instructions_and_output_limit(monkeypatch):
    calls = []

    def make_client(**kwargs):
        assert kwargs["trust_env"] is False
        return FakeAsyncClient(
            [FakeResponse({"models": []})],
            FakeResponse({"response": "OK"}),
            calls,
        )

    monkeypatch.setattr("app.providers.ollama.httpx.AsyncClient", make_client)
    manager = ProviderManager()
    manager.register(OllamaProvider())
    options = {"temperature": 0.2, "num_predict": 1000}
    result = asyncio.run(manager.generate(
        provider_name="ollama",
        model="test",
        prompt="Say hello",
        instructions="Be concise",
        max_output_tokens=64,
        options=options,
        record_history=False,
    paid_execution_authorized=True,
    ))
    assert result.response == "OK"
    assert calls[1][2]["json"]["system"] == "Be concise"
    assert calls[1][2]["json"]["options"] == {
        "temperature": 0.2, "num_ctx": 512, "num_predict": 64,
    }
    assert options["num_predict"] == 1000


def test_ollama_context_can_be_lowered_and_never_exceeds_configured_ceiling(monkeypatch):
    calls = []
    monkeypatch.setenv("NADS_OLLAMA_NUM_CTX", "3072")
    monkeypatch.setattr(
        "app.providers.ollama.httpx.AsyncClient",
        lambda **kwargs: FakeAsyncClient(
            [FakeResponse({"models": []})],
            FakeResponse({"response": "OK"}),
            calls,
        ),
    )

    asyncio.run(OllamaProvider().generate(
        "test", "Prompt", options={"num_ctx": 8192}, think=True,
    ))

    assert calls[0][2]["json"]["think"] is True
    assert calls[0][2]["json"]["options"]["num_ctx"] == 3072


def test_ollama_rejects_unsafe_context_configuration(monkeypatch):
    monkeypatch.setenv("NADS_OLLAMA_NUM_CTX", "8192")
    with pytest.raises(ValueError, match="NADS_OLLAMA_NUM_CTX"):
        asyncio.run(OllamaProvider().generate("test", "Prompt"))


def test_ollama_uses_loopback_endpoint_and_partial_gpu_offload(monkeypatch):
    calls = []
    monkeypatch.setenv("NADS_OLLAMA_BASE_URL", "http://127.0.0.1:11435")
    monkeypatch.setenv("NADS_OLLAMA_NUM_GPU", "28")
    monkeypatch.setattr(
        "app.providers.ollama.httpx.AsyncClient",
        lambda **kwargs: FakeAsyncClient(
            [FakeResponse({"models": []})],
            FakeResponse({"response": "OK"}),
            calls,
        ),
    )

    asyncio.run(OllamaProvider().generate(
        "test", "Prompt", max_output_tokens=64,
    ))

    assert calls[0][1] == "http://127.0.0.1:11435/api/generate"
    assert calls[0][2]["json"]["options"]["num_gpu"] == 28
    assert calls[0][2]["json"]["options"]["num_ctx"] == 512


@pytest.mark.parametrize("url", [
    "http://example.com:11434", "http://user@127.0.0.1:11434",
    "http://127.0.0.1:11434/?token=secret", "file:///tmp/ollama",
])
def test_ollama_rejects_non_loopback_or_credential_bearing_endpoint(monkeypatch, url):
    monkeypatch.setenv("NADS_OLLAMA_BASE_URL", url)
    with pytest.raises(ValueError, match="loopback"):
        asyncio.run(OllamaProvider().is_available())


def test_ollama_rejects_prompt_and_output_that_exceed_context(monkeypatch):
    monkeypatch.setenv("NADS_OLLAMA_NUM_CTX", "512")
    with pytest.raises(ValueError, match="prompt and requested output were not truncated"):
        asyncio.run(OllamaProvider().generate(
            "test", "x" * 2000, max_output_tokens=400,
        ))


def test_ollama_rejects_context_below_platform_minimum(monkeypatch):
    with pytest.raises(ValueError, match="at least 512 tokens"):
        asyncio.run(OllamaProvider().generate("test", "Prompt", options={"num_ctx": 256}))


def test_openai_generation_preserves_request_options(monkeypatch):
    calls = []
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")

    def make_client(**kwargs):
        return FakeAsyncClient(
            [FakeResponse({"data": [{"id": "gpt-test"}]})],
            FakeResponse({
                "id": "resp-test",
                "model": "gpt-test",
                "status": "completed",
                "output": [{
                    "type": "message",
                    "content": [{"type": "output_text", "text": "Hello from OpenAI"}],
                }],
                "usage": {
                    "input_tokens": 8,
                    "output_tokens": 3,
                    "total_tokens": 11,
                },
            }),
            calls,
        )

    monkeypatch.setattr(
        "app.providers.openai.httpx.AsyncClient",
        make_client,
    )
    manager = ProviderManager()
    manager.register(OpenAIProvider())

    result = asyncio.run(manager.generate(
        provider_name="openai",
        model="openai:gpt-test",
        prompt="Say hello",
        instructions="Be concise",
        max_output_tokens=64,
        options={"temperature": 0.1},
        record_history=False,
    paid_execution_authorized=True,
    ))

    assert result.success is True
    assert result.response == "Hello from OpenAI"
    assert result.model_id == "gpt-test"
    assert result.usage.prompt_tokens == 8
    assert result.usage.completion_tokens == 3
    assert result.finish_reason == "stop"
    assert calls[1][1].endswith("/responses")
    assert calls[1][2]["json"] == {
        "temperature": 0.1,
        "model": "gpt-test",
        "input": "Say hello",
        "instructions": "Be concise",
        "max_output_tokens": 64,
    }


def test_openai_streaming_normalizes_text_usage_and_completion_without_network(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    calls = []

    class StreamResponse:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        def raise_for_status(self):
            return None

        async def aiter_lines(self):
            yield 'event: response.output_text.delta'
            yield 'data: {"type":"response.output_text.delta","delta":"hello "}'
            yield 'data: {"type":"response.output_text.delta","delta":"stream"}'
            yield ('data: {"type":"response.completed","response":{"id":"resp-private-r7",'
                   '"model":"private-model-r7","status":"completed","usage":'
                   '{"input_tokens":9,"output_tokens":2,"total_tokens":11}}}')

    class StreamClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        def stream(self, method, url, **kwargs):
            calls.append((method, url, kwargs))
            return StreamResponse()

    monkeypatch.setattr("app.providers.openai.httpx.AsyncClient", StreamClient)
    provider = OpenAIProvider()

    async def collect():
        return [event async for event in provider.stream_generate(
            "openai:private-model-r7", "test prompt", instructions="be brief",
            max_output_tokens=64, options={"temperature": 0.2},
        )]

    events = asyncio.run(collect())
    assert provider.adapter_contract()["streaming"] is True
    assert [event["text"] for event in events if event["type"] == "delta"] == ["hello ", "stream"]
    assert events[-1] == {
        "type": "completed",
        "usage": {"input_tokens": 9, "output_tokens": 2},
        "finish_reason": "stop",
        "provider_metadata": {"id": "resp-private-r7", "model": "private-model-r7", "status": "completed"},
    }
    assert calls[0][0:2] == ("POST", "https://api.openai.com/v1/responses")
    assert calls[0][2]["json"] == {
        "temperature": 0.2,
        "model": "private-model-r7",
        "input": "test prompt",
        "stream": True,
        "instructions": "be brief",
        "max_output_tokens": 64,
    }


def test_anthropic_streaming_normalizes_text_usage_and_completion_without_network(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")
    calls = []

    class StreamResponse:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        def raise_for_status(self):
            return None

        async def aiter_lines(self):
            yield 'event: message_start'
            yield ('data: {"type":"message_start","message":{"id":"msg-private-r8",'
                   '"model":"unknown-model-r8","usage":{"input_tokens":8,'
                   '"cache_read_input_tokens":2}}}')
            yield 'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"hello "}}'
            yield 'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"stream"}}'
            yield ('data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},'
                   '"usage":{"output_tokens":3}}')
            yield 'data: {"type":"message_stop"}'

    class StreamClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        def stream(self, method, url, **kwargs):
            calls.append((method, url, kwargs))
            return StreamResponse()

    monkeypatch.setattr("app.providers.anthropic.httpx.AsyncClient", StreamClient)
    provider = AnthropicProvider()

    async def collect():
        return [event async for event in provider.stream_generate(
            "anthropic:unknown-model-r8", "test prompt", instructions="be brief",
            max_output_tokens=48, options={"temperature": 0.1},
        )]

    events = asyncio.run(collect())
    assert provider.adapter_contract()["streaming"] is True
    assert [event["text"] for event in events if event["type"] == "delta"] == ["hello ", "stream"]
    assert events[-1] == {
        "type": "completed",
        "usage": {"input_tokens": 10, "output_tokens": 3},
        "finish_reason": "end_turn",
        "provider_metadata": {"id": "msg-private-r8", "model": "unknown-model-r8"},
    }
    assert calls[0][0:2] == ("POST", "https://api.anthropic.com/v1/messages")
    assert calls[0][2]["json"] == {
        "temperature": 0.1,
        "model": "unknown-model-r8",
        "messages": [{"role": "user", "content": "test prompt"}],
        "max_tokens": 48,
        "stream": True,
        "system": "be brief",
    }


class FakeResponse:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeAsyncClient:
    def __init__(self, get_responses, post_response, calls):
        self.get_responses = get_responses
        self.post_response = post_response
        self.calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return self.get_responses.pop(0)

    async def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self.post_response


class FakeBinaryResponse:
    def __init__(self, audio, headers=None):
        self.audio = audio
        self.headers = headers or {"content-type": "audio/mpeg"}

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    def raise_for_status(self):
        return None

    async def aiter_bytes(self):
        yield self.audio


def install_client(monkeypatch, get_responses=(), post_response=None):
    calls = []

    def make_client(**kwargs):
        return FakeAsyncClient(
            list(get_responses), post_response, calls
        )

    monkeypatch.setattr(
        "app.providers.anthropic.httpx.AsyncClient",
        make_client,
    )
    return calls


def test_anthropic_generation_normalizes_response_and_usage(monkeypatch):
    calls = install_client(
        monkeypatch,
        get_responses=[FakeResponse({"data": [], "has_more": False})],
        post_response=FakeResponse({
            "id": "msg_test_123",
            "type": "message",
            "model": "claude-test",
            "content": [
                {"type": "thinking", "thinking": "internal"},
                {"type": "text", "text": "Hello "},
                {"type": "text", "text": "from Claude"},
            ],
            "stop_reason": "end_turn",
            "usage": {
                "input_tokens": 6,
                "cache_creation_input_tokens": 2,
                "cache_read_input_tokens": 2,
                "output_tokens": 4,
            },
        }),
    )
    provider = AnthropicProvider(api_key="test-key")
    manager = ProviderManager()
    manager.register(provider)

    result = asyncio.run(manager.generate(
        provider_name="anthropic",
        model="anthropic:claude-test",
        prompt="Say hello",
        instructions="Be concise",
        max_output_tokens=128,
        options={"temperature": 0.2},
        record_history=False,
    paid_execution_authorized=True,
    ))

    assert result.success is True
    assert result.response == "Hello from Claude"
    assert result.model_id == "claude-test"
    assert result.finish_reason == "end_turn"
    assert result.usage.prompt_tokens == 10
    assert result.usage.completion_tokens == 4
    assert result.usage.total_tokens == 14
    assert result.execution_time_ms is not None
    assert result.metadata["provider_metadata"]["response_id"] == "msg_test_123"
    assert result.metadata["provider_metadata"]["id"] == "msg_test_123"
    assert result.metadata["provider_metadata"]["usage_details"] == {
        "cache_creation_input_tokens": 2,
        "cache_read_input_tokens": 2,
    }

    get_call, post_call = calls
    assert get_call[0] == "GET"
    assert get_call[1].endswith("/models")
    assert post_call[0] == "POST"
    assert post_call[1].endswith("/messages")
    assert post_call[2]["headers"]["x-api-key"] == "test-key"
    assert post_call[2]["headers"]["anthropic-version"] == "2023-06-01"
    assert post_call[2]["json"] == {
        "temperature": 0.2,
        "model": "claude-test",
        "messages": [{"role": "user", "content": "Say hello"}],
        "max_tokens": 128,
        "system": "Be concise",
    }


def test_anthropic_discovery_follows_model_cursor(monkeypatch):
    calls = install_client(
        monkeypatch,
        get_responses=[
            FakeResponse({
                "data": [{
                    "id": "claude-first",
                    "display_name": "Claude First",
                    "max_input_tokens": 100000,
                }],
                "has_more": True,
                "last_id": "claude-first",
            }),
            FakeResponse({
                "data": [{"id": "claude-second"}],
                "has_more": False,
                "last_id": "claude-second",
            }),
        ],
    )
    provider = AnthropicProvider(api_key="test-key")

    models = asyncio.run(provider.discover_models())

    assert [model["model_id"] for model in models] == [
        "anthropic:claude-first",
        "anthropic:claude-second",
    ]
    assert models[0]["name"] == "Claude First"
    assert models[0]["max_input_tokens"] == 100000
    assert models[0]["provider_capabilities"] is None
    assert calls[1][2]["params"]["after_id"] == "claude-first"


def test_anthropic_without_key_is_unavailable(monkeypatch):
    provider = AnthropicProvider(api_key="")

    assert asyncio.run(provider.is_available()) is False


def test_gemini_generation_normalizes_response_and_usage(monkeypatch):
    calls = []
    get_response = FakeResponse({"models": []})
    post_response = FakeResponse({
        "candidates": [{
            "index": 0,
            "content": {
                "parts": [
                    {"text": "Hello "},
                    {"text": "from Gemini"},
                ],
                "role": "model",
            },
            "finishReason": "STOP",
            "safetyRatings": [{"category": "test", "probability": "LOW"}],
        }],
        "usageMetadata": {
            "promptTokenCount": 5,
            "candidatesTokenCount": 6,
            "thoughtsTokenCount": 2,
            "totalTokenCount": 13,
        },
        "modelVersion": "gemini-test",
        "responseId": "gemini-response-123",
    })

    def make_client(**kwargs):
        return FakeAsyncClient([get_response], post_response, calls)

    monkeypatch.setattr(
        "app.providers.gemini.httpx.AsyncClient",
        make_client,
    )
    provider = GeminiProvider(api_key="test-key")
    manager = ProviderManager()
    manager.register(provider)

    result = asyncio.run(manager.generate(
        provider_name="gemini",
        model="gemini:models/gemini-test",
        prompt="Say hello",
        instructions="Be concise",
        max_output_tokens=128,
        options={"temperature": 0.2, "top_p": 0.8},
        record_history=False,
    paid_execution_authorized=True,
    ))

    assert result.success is True
    assert result.response == "Hello from Gemini"
    assert result.model_id == "gemini-test"
    assert result.finish_reason == "STOP"
    assert result.usage.prompt_tokens == 5
    assert result.usage.completion_tokens == 6
    assert result.usage.total_tokens == 13
    assert result.execution_time_ms is not None
    assert result.metadata["provider_metadata"]["response_id"] == (
        "gemini-response-123"
    )
    assert result.metadata["provider_metadata"]["safety_ratings"] == [
        {"category": "test", "probability": "LOW"}
    ]
    assert result.metadata["provider_metadata"]["usage_details"][
        "thoughtsTokenCount"
    ] == 2

    get_call, post_call = calls
    assert get_call[0] == "GET"
    assert get_call[1].endswith("/models")
    assert post_call[0] == "POST"
    assert post_call[1].endswith("/models/gemini-test:generateContent")
    assert post_call[2]["headers"]["x-goog-api-key"] == "test-key"
    assert post_call[2]["json"] == {
        "contents": [{"role": "user", "parts": [{"text": "Say hello"}]}],
        "generationConfig": {
            "temperature": 0.2,
            "topP": 0.8,
            "maxOutputTokens": 128,
        },
        "systemInstruction": {"parts": [{"text": "Be concise"}]},
    }


def test_gemini_discovery_lists_only_generatable_models(monkeypatch):
    calls = []

    def make_client(**kwargs):
        return FakeAsyncClient(
            [
                FakeResponse({
                    "models": [
                        {
                            "name": "models/gemini-test",
                            "displayName": "Gemini Test",
                            "supportedGenerationMethods": ["generateContent"],
                            "inputTokenLimit": 100000,
                        },
                        {
                            "name": "models/embedding-test",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ],
                    "nextPageToken": "page-2",
                }),
                FakeResponse({
                    "models": [{
                        "name": "models/gemini-next",
                        "supportedGenerationMethods": ["generateContent"],
                    }],
                }),
            ],
            None,
            calls,
        )

    monkeypatch.setattr(
        "app.providers.gemini.httpx.AsyncClient",
        make_client,
    )
    provider = GeminiProvider(api_key="test-key")

    models = asyncio.run(provider.discover_models())

    assert [model["model_id"] for model in models] == [
        "gemini:gemini-test",
        "gemini:gemini-next",
    ]
    assert models[0]["name"] == "Gemini Test"
    assert models[0]["inputTokenLimit"] == 100000
    assert calls[1][2]["params"]["pageToken"] == "page-2"


def test_huggingface_generation_normalizes_chat_completion(monkeypatch):
    calls = []
    client_response = FakeResponse({"data": []})
    completion_response = FakeResponse({
        "id": "hf-chat-123",
        "model": "org/example-model:fastest",
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": "Hello from HF"},
            "finish_reason": "stop",
        }],
        "usage": {
            "prompt_tokens": 7,
            "completion_tokens": 4,
            "total_tokens": 11,
            "prompt_tokens_details": {"cached_tokens": 2},
        },
    })

    def make_client(**kwargs):
        return FakeAsyncClient([client_response], completion_response, calls)

    monkeypatch.setattr(
        "app.providers.huggingface.httpx.AsyncClient",
        make_client,
    )
    provider = HuggingFaceProvider(token="test-token")
    contract = provider.adapter_contract()
    assert contract["operation_capability_requirements"]["image_input"] == "vision"
    assert contract["operation_capability_requirements"]["embeddings"] == "embeddings"
    assert contract["operation_capability_requirements"]["audio_transcription"] == "audio"
    assert contract["operation_capability_requirements"]["speech_generation"] == "speech_generation"
    assert contract["operation_capability_requirements"]["video_generation"] == "video_generation"
    manager = ProviderManager()
    manager.register(provider)

    result = asyncio.run(manager.generate(
        provider_name="huggingface",
        model="huggingface:org/example-model:fastest",
        prompt="Say hello",
        instructions="Be concise",
        max_output_tokens=100,
        options={"temperature": 0.1},
        record_history=False,
    paid_execution_authorized=True,
    ))

    assert result.success is True
    assert result.response == "Hello from HF"
    assert result.model_id == "org/example-model:fastest"
    assert result.finish_reason == "stop"
    assert result.usage.prompt_tokens == 7
    assert result.usage.completion_tokens == 4
    assert result.usage.total_tokens == 11
    assert result.execution_time_ms is not None
    assert result.metadata["provider_metadata"]["response_id"] == "hf-chat-123"
    assert result.metadata["provider_metadata"]["usage_details"] == {
        "prompt_tokens_details": {"cached_tokens": 2}
    }

    get_call, post_call = calls
    assert get_call[0] == "GET"
    assert get_call[1].endswith("/models")
    assert post_call[0] == "POST"
    assert post_call[1].endswith("/chat/completions")
    assert post_call[2]["headers"]["Authorization"] == "Bearer test-token"
    assert post_call[2]["json"] == {
        "temperature": 0.1,
        "model": "org/example-model:fastest",
        "messages": [
            {"role": "system", "content": "Be concise"},
            {"role": "user", "content": "Say hello"},
        ],
        "stream": False,
        "max_tokens": 100,
    }


def test_huggingface_generation_sends_bounded_image_content_parts(monkeypatch):
    calls = []

    def make_client(**kwargs):
        return FakeAsyncClient(
            [FakeResponse({"data": []})],
            FakeResponse({
                "model": "org/vision-model",
                "choices": [{
                    "message": {"content": "A small test image."},
                    "finish_reason": "stop",
                }],
            }),
            calls,
        )

    monkeypatch.setattr(
        "app.providers.huggingface.httpx.AsyncClient",
        make_client,
    )
    manager = ProviderManager()
    manager.register(HuggingFaceProvider(token="test-token"))

    result = asyncio.run(manager.generate(
        provider_name="huggingface",
        model="huggingface:org/vision-model",
        prompt="Describe this image.",
        image_data_urls=["data:image/png;base64,dGVzdA=="],
        record_history=False,
    paid_execution_authorized=True,
    ))

    assert result.success is True
    assert result.response == "A small test image."
    assert calls[1][2]["json"]["messages"] == [{
        "role": "user",
        "content": [
            {"type": "text", "text": "Describe this image."},
            {
                "type": "image_url",
                "image_url": {"url": "data:image/png;base64,dGVzdA=="},
            },
        ],
    }]


def test_huggingface_transcription_uses_audio_transcriptions_endpoint(monkeypatch):
    calls = []

    def make_client(**kwargs):
        return FakeAsyncClient(
            [FakeResponse({"data": []})],
            FakeResponse({"text": "A mocked audio transcript."}),
            calls,
        )

    monkeypatch.setattr(
        "app.providers.huggingface.httpx.AsyncClient",
        make_client,
    )
    manager = ProviderManager()
    manager.register(HuggingFaceProvider(token="test-token"))
    history = []
    monkeypatch.setattr(
        manager,
        "_record_execution",
        lambda *, result, prompt: history.append((result, prompt)),
    )
    audio = b"RIFF\x00\x00\x00\x00WAVEmock-audio"

    result = asyncio.run(manager.transcribe_audio(
        provider_name="huggingface",
        model="huggingface:org/asr-model",
        audio=audio,
        mime_type="audio/wav",
        language="en",
        record_history=True,
    paid_execution_authorized=True,
    ))

    assert result.success is True
    assert result.response == "A mocked audio transcript."
    assert result.model_id == "org/asr-model"
    assert calls[1][0] == "POST"
    assert calls[1][1].endswith("/audio/transcriptions")
    assert calls[1][2]["headers"] == {
        "Authorization": "Bearer test-token",
    }
    assert calls[1][2]["data"] == {
        "model": "org/asr-model",
        "language": "en",
    }
    assert calls[1][2]["files"] == {
        "file": ("audio.wav", audio, "audio/wav"),
    }
    assert history[0][0].response == "A mocked audio transcript."
    assert history[0][1] == f"Audio transcription request (audio/wav, {len(audio)} bytes)."
    assert "mock-audio" not in history[0][1]


def test_huggingface_speech_generation_returns_bounded_audio_and_saves_summary(monkeypatch):
    calls = []
    generated_audio = b"ID3-mocked-speech"

    class FakeSpeechClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def get(self, url, **kwargs):
            calls.append(("GET", url, kwargs))
            return FakeResponse({"data": []})

        def stream(self, method, url, **kwargs):
            calls.append((method, url, kwargs))
            return FakeBinaryResponse(generated_audio)

    monkeypatch.setattr(
        "app.providers.huggingface.httpx.AsyncClient",
        lambda **kwargs: FakeSpeechClient(),
    )
    manager = ProviderManager()
    manager.register(HuggingFaceProvider(token="test-token"))
    history = []
    monkeypatch.setattr(
        manager,
        "_record_execution",
        lambda *, result, prompt: history.append((result, prompt)),
    )

    result = asyncio.run(manager.synthesize_speech(
        provider_name="huggingface",
        model="huggingface:org/tts-model",
        text="Hello from NADS.",
        voice="af_heart",
        response_format="mp3",
        record_history=True,
    paid_execution_authorized=True,
    ))

    assert result.success is True
    assert result.model_id == "org/tts-model"
    assert result.audio_base64 == "SUQzLW1vY2tlZC1zcGVlY2g="
    assert result.mime_type == "audio/mpeg"
    assert result.audio_bytes == len(generated_audio)
    assert calls[1][0] == "POST"
    assert calls[1][1].endswith("/audio/speech")
    assert calls[1][2]["json"] == {
        "model": "org/tts-model",
        "voice": "af_heart",
        "input": "Hello from NADS.",
        "response_format": "mp3",
    }
    assert history[0][1] == "Hello from NADS."
    assert "SUQzLW1vY2tlZC1zcGVlY2g=" not in history[0][0].response


def test_huggingface_video_generation_routes_options_and_records_summary(monkeypatch):
    calls = []
    generated_video = b"\x00\x00\x00\x18ftypmp42mock-video"

    class FakeInferenceClient:
        def text_to_video(self, prompt, **kwargs):
            calls.append((prompt, kwargs))
            return generated_video

    provider = HuggingFaceProvider(token="test-token")
    monkeypatch.setattr(provider, "is_available", lambda: asyncio.sleep(0, result=True))
    monkeypatch.setattr(
        provider,
        "_create_video_inference_client",
        lambda: FakeInferenceClient(),
    )
    manager = ProviderManager()
    manager.register(provider)
    history = []
    monkeypatch.setattr(
        manager,
        "_record_execution",
        lambda *, result, prompt: history.append((result, prompt)),
    )

    result = asyncio.run(manager.generate_video(
        provider_name="huggingface",
        model="huggingface:org/video-model",
        prompt="A calm forest with a slow camera pan.",
        negative_prompt=["blurry"],
        num_frames=17,
        num_inference_steps=20,
        guidance_scale=5.0,
        seed=42,
        record_history=True,
    paid_execution_authorized=True,
    ))

    assert result.success is True
    assert result.model_id == "org/video-model"
    assert result.mime_type == "video/mp4"
    assert result.video_bytes == len(generated_video)
    assert calls == [(
        "A calm forest with a slow camera pan.",
        {
            "model": "org/video-model",
            "guidance_scale": 5.0,
            "negative_prompt": ["blurry"],
            "num_frames": 17,
            "num_inference_steps": 20,
            "seed": 42,
        },
    )]
    assert history[0][1] == "A calm forest with a slow camera pan."
    assert "Generated video (video/mp4" in history[0][0].response


def test_huggingface_video_client_uses_supported_automatic_routing(monkeypatch):
    calls = []
    module = types.ModuleType("huggingface_hub")

    def fake_inference_client(**kwargs):
        calls.append(kwargs)
        return object()

    module.InferenceClient = fake_inference_client
    monkeypatch.setitem(sys.modules, "huggingface_hub", module)
    provider = HuggingFaceProvider(token="test-token")

    client = provider._create_video_inference_client()

    assert client is not None
    assert calls == [{
        "provider": "auto",
        "api_key": "test-token",
        "timeout": 600,
    }]


def test_huggingface_discovery_keeps_provider_routing_metadata(monkeypatch):
    calls = []

    def make_client(**kwargs):
        return FakeAsyncClient(
            [FakeResponse({
                "data": [{
                    "id": "org/example-model",
                    "owned_by": "org",
                    "architecture": {
                        "input_modalities": ["text"],
                        "output_modalities": ["text"],
                    },
                    "providers": [{
                        "provider": "example-provider",
                        "status": "live",
                        "context_length": 32000,
                        "pricing": {"input": 0.1, "output": 0.2},
                    }],
                }],
            })],
            None,
            calls,
        )

    monkeypatch.setattr(
        "app.providers.huggingface.httpx.AsyncClient",
        make_client,
    )
    provider = HuggingFaceProvider(token="test-token")

    models = asyncio.run(provider.discover_models())

    assert len(models) == 1
    assert models[0]["model_id"] == "huggingface:org/example-model"
    assert models[0]["context_length"] == 32000
    assert models[0]["model_architecture"]["input_modalities"] == ["text"]
    assert models[0]["providers"][0]["provider"] == "example-provider"

    normalized = model_normalizer.normalize(
        item=models[0],
        provider="huggingface",
        provider_type=ProviderType.HUGGINGFACE,
    )
    assert normalized.metadata.context_length == 32000
    assert normalized.provider_metadata["model_architecture"][
        "input_modalities"
    ] == ["text"]


def test_huggingface_without_token_is_unavailable(monkeypatch):
    provider = HuggingFaceProvider(token="")

    assert asyncio.run(provider.is_available()) is False


def test_huggingface_embedding_endpoint_normalizes_vectors_and_records_summary(
    monkeypatch,
):
    calls = []
    history_records = []

    def make_client(**kwargs):
        return FakeAsyncClient(
            [FakeResponse({"data": []})],
            FakeResponse({
                "model": "org/embed-model",
                "data": [
                    {"index": 0, "embedding": [0.25, -0.5]},
                    {"index": 1, "embedding": [0.75, 0.125]},
                ],
                "usage": {"prompt_tokens": 8, "total_tokens": 8},
            }),
            calls,
        )

    monkeypatch.setattr(
        "app.providers.huggingface.httpx.AsyncClient",
        make_client,
    )
    provider = HuggingFaceProvider(token="test-token")
    manager = ProviderManager()
    manager.register(provider)
    monkeypatch.setattr(
        manager,
        "_record_execution",
        lambda result, prompt: history_records.append((result, prompt)),
    )

    result = asyncio.run(manager.embed(
        provider_name="huggingface",
        model="huggingface:org/embed-model",
        inputs=["first sentence", "second sentence"],
    paid_execution_authorized=True,
    ))

    assert result.success is True
    assert result.model_id == "org/embed-model"
    assert result.embeddings == [[0.25, -0.5], [0.75, 0.125]]
    assert result.dimensions == 2
    assert result.usage.prompt_tokens == 8
    assert result.usage.total_tokens == 8
    assert result.metadata["embedding_count"] == 2
    assert calls[1][1].endswith("/embeddings")
    assert calls[1][2]["json"] == {
        "model": "org/embed-model",
        "input": ["first sentence", "second sentence"],
    }
    assert len(history_records) == 1
    assert history_records[0][1] == "Embedding request with 2 input(s)."
    assert "first sentence" not in history_records[0][1]


def test_provider_manager_rejects_malformed_embedding_vectors():
    try:
        ProviderManager._normalize_embeddings([[0.1, 0.2], [0.3]])
        raise AssertionError("Inconsistent vector dimensions must be rejected.")
    except ValueError as error:
        assert "inconsistent" in str(error)
