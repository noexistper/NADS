
import asyncio
import httpx
import math
import os
import json
from typing import Any
from urllib.parse import urlsplit

from app.providers.base import BaseProvider

OLLAMA_URL = "http://localhost:11434"
DEFAULT_CONTEXT_TOKENS = 4096
MAX_CONTEXT_TOKENS = 4096
MIN_CONTEXT_TOKENS = 512
CONTEXT_SAFETY_TOKENS = 400


def _ollama_base_url() -> str:
    value = os.getenv("NADS_OLLAMA_BASE_URL", OLLAMA_URL).strip().rstrip("/")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError as error:
        raise ValueError("NADS_OLLAMA_BASE_URL must be a valid loopback URL.") from error
    if (parsed.scheme not in {"http", "https"} or host not in {"localhost", "127.0.0.1", "::1"}
            or parsed.username or parsed.password or parsed.query or parsed.fragment or port == 0):
        raise ValueError("NADS_OLLAMA_BASE_URL must use a loopback HTTP(S) endpoint without credentials or query data.")
    return value


def _configured_context_limit() -> int:
    raw_value = os.getenv("NADS_OLLAMA_NUM_CTX", str(DEFAULT_CONTEXT_TOKENS))
    try:
        value = int(raw_value)
    except (TypeError, ValueError) as error:
        raise ValueError("NADS_OLLAMA_NUM_CTX must be an integer from 512 to 4096.") from error
    if not MIN_CONTEXT_TOKENS <= value <= MAX_CONTEXT_TOKENS:
        raise ValueError("NADS_OLLAMA_NUM_CTX must be an integer from 512 to 4096.")
    return value


def _configured_gpu_layers() -> int | None:
    raw_value = os.getenv("NADS_OLLAMA_NUM_GPU")
    if raw_value is None or not raw_value.strip():
        return None
    try:
        value = int(raw_value)
    except (TypeError, ValueError) as error:
        raise ValueError("NADS_OLLAMA_NUM_GPU must be an integer from 0 to 4096.") from error
    if not 0 <= value <= 4096:
        raise ValueError("NADS_OLLAMA_NUM_GPU must be an integer from 0 to 4096.")
    return value


def _request_options(prompt: str, instructions: str | None, options: dict, *,
                     context_limit: int, max_output_tokens: int | None) -> dict:
    result = dict(options)
    requested_context = result.get("num_ctx", context_limit)
    if isinstance(requested_context, bool) or not isinstance(requested_context, int) or requested_context < 1:
        raise ValueError("Ollama options.num_ctx must be a positive integer.")
    ceiling = min(requested_context, context_limit)
    if ceiling < MIN_CONTEXT_TOKENS:
        raise ValueError(f"Ollama request context must be at least {MIN_CONTEXT_TOKENS} tokens.")
    output_limit = max_output_tokens if max_output_tokens is not None else result.get("num_predict")
    if output_limit is not None:
        if isinstance(output_limit, bool) or not isinstance(output_limit, int) or output_limit < 1:
            raise ValueError("Ollama output token limit must be a positive integer.")
        input_text = prompt + ("\n" + instructions if instructions else "")
        # A conservative character/UTF-8 estimate is used because Ollama does
        # not expose the active model tokenizer as a local count-only API.
        input_tokens = max(1, math.ceil(len(input_text) / 4), math.ceil(len(input_text.encode("utf-8")) / 4))
        required_context = input_tokens + output_limit + CONTEXT_SAFETY_TOKENS
        if required_context > ceiling:
            raise ValueError(
                f"Ollama request needs an estimated {required_context} context tokens, above the "
                f"configured {ceiling}-token ceiling; the prompt and requested output were not truncated."
            )
        result["num_ctx"] = max(MIN_CONTEXT_TOKENS, required_context)
        if max_output_tokens is not None:
            result["num_predict"] = max_output_tokens
    else:
        result["num_ctx"] = ceiling
    gpu_layers = _configured_gpu_layers()
    if gpu_layers is not None:
        result["num_gpu"] = gpu_layers
    return result


class OllamaProvider(BaseProvider):

    provider_name = "ollama"
    complete_inventory = True
    model_provider_type = "local"
    provider_protocol = "ollama-rest"
    execution_scope = "local"
    supports_streaming = True
    supports_resource_reporting = True
    supports_model_unloading = True

    def authentication_status(self) -> str:
        return "not_required"

    async def is_available(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
                response = await client.get(
                    f"{_ollama_base_url()}/api/tags"
                )
                return response.status_code == 200

        except httpx.HTTPError:
            return False

    async def discover_models(self) -> list[dict[str, Any]]:

        async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
            response = await client.get(
                f"{_ollama_base_url()}/api/tags"
            )
            response.raise_for_status()
            data = response.json()
            inspection_limit = asyncio.Semaphore(4)

            async def inspect_layers(item):
                async with inspection_limit:
                    try:
                        shown = await client.post(
                            f"{_ollama_base_url()}/api/show",
                            json={"name": item["name"]}, timeout=3.0,
                        )
                        shown.raise_for_status()
                        model_info = shown.json().get("model_info", {})
                        return next((
                            value for key, value in model_info.items()
                            if key.rsplit(".", 1)[-1] == "block_count"
                            and isinstance(value, int) and not isinstance(value, bool) and value > 0
                        ), None)
                    except (httpx.HTTPError, ValueError, KeyError, TypeError):
                        return None

            layer_counts = await asyncio.gather(*(
                inspect_layers(item) for item in data.get("models", [])
            ))

        models = []

        configured_gpu_layers = _configured_gpu_layers()
        for item, layer_count in zip(data.get("models", []), layer_counts):
            details = item.get("details", {})

            model = {
                "model_id": f"ollama:{item['name']}",
                "name": item["name"],
                "provider": "ollama",
                "provider_type": "local",
                "status": "available",
                "size_bytes": item.get("size"),
                "parameter_size": details.get("parameter_size"),
                "quantization": details.get("quantization_level"),
                "architecture": details.get("family"),
                "context_length": details.get("context_length"),
                "capabilities": item.get("capabilities", []),
                "tags": [details.get("family", "local")]
            }
            if layer_count is not None:
                model["runtime_total_layers"] = layer_count
            if configured_gpu_layers is not None:
                model["runtime_gpu_layers"] = configured_gpu_layers
            models.append(model)

        return models

    async def generate(
        self,
        model: str,
        prompt: str,
        **kwargs: Any
    ) -> dict[str, Any]:

        if model.startswith("ollama:"):
            model = model.removeprefix("ollama:")

        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            # Thinking can consume a small output budget without producing a
            # final answer. Callers can explicitly opt in with think=True.
            "think": kwargs.get("think", False),
        }
        if kwargs.get("format") is not None:
            payload["format"] = kwargs["format"]

        options = dict(kwargs.get("options") or {})
        context_limit = _configured_context_limit()
        options = _request_options(
            prompt,
            kwargs.get("instructions"),
            options,
            context_limit=context_limit,
            max_output_tokens=kwargs.get("max_output_tokens"),
        )
        if kwargs.get("instructions"):
            payload["system"] = kwargs["instructions"]
        if kwargs.get("max_output_tokens") is not None:
            payload["options"] = {
                **options,
                "num_predict": kwargs["max_output_tokens"],
            }
        else:
            payload["options"] = options

        async with httpx.AsyncClient(timeout=180.0, trust_env=False) as client:
            response = await client.post(
                f"{_ollama_base_url()}/api/generate",
                json=payload
            )
            response.raise_for_status()
            return response.json()

    async def stream_generate(
        self,
        model: str,
        prompt: str,
        **kwargs: Any,
    ):
        """Stream Ollama's newline-delimited generate response as common events."""
        if model.startswith("ollama:"):
            model = model.removeprefix("ollama:")

        options = dict(kwargs.get("options") or {})
        context_limit = _configured_context_limit()
        options = _request_options(
            prompt,
            kwargs.get("instructions"),
            options,
            context_limit=context_limit,
            max_output_tokens=kwargs.get("max_output_tokens"),
        )

        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "stream": True,
            "think": kwargs.get("think", False),
            "options": options,
        }
        if kwargs.get("format") is not None:
            payload["format"] = kwargs["format"]
        if kwargs.get("instructions"):
            payload["system"] = kwargs["instructions"]

        async with httpx.AsyncClient(timeout=180.0, trust_env=False) as client:
            async with client.stream(
                "POST", f"{_ollama_base_url()}/api/generate", json=payload,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    if len(line) > 1_000_000:
                        raise ValueError("Ollama stream event exceeded the 1 MB limit.")
                    try:
                        chunk = json.loads(line)
                    except (TypeError, json.JSONDecodeError) as error:
                        raise ValueError("Ollama stream returned invalid JSON.") from error
                    if not isinstance(chunk, dict):
                        raise ValueError("Ollama stream returned a non-object event.")
                    text = chunk.get("response", "")
                    if text:
                        if not isinstance(text, str):
                            raise ValueError("Ollama stream response delta must be text.")
                        yield {"type": "delta", "text": text}
                    if chunk.get("done") is True:
                        usage = {
                            "input_tokens": chunk.get("prompt_eval_count"),
                            "output_tokens": chunk.get("eval_count"),
                        }
                        usage = {key: value for key, value in usage.items() if value is not None}
                        yield {
                            "type": "completed",
                            "usage": usage,
                            "finish_reason": chunk.get("done_reason"),
                            "provider_metadata": {
                                key: chunk[key]
                                for key in (
                                    "total_duration", "load_duration",
                                    "prompt_eval_duration", "eval_duration",
                                )
                                if key in chunk
                            },
                        }

    async def get_resource_report(self) -> dict[str, Any]:
        """Report resident Ollama models and their provider-reported memory sizes."""
        async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
            response = await client.get(f"{_ollama_base_url()}/api/ps")
            response.raise_for_status()
            payload = response.json()
        models = payload.get("models", []) if isinstance(payload, dict) else None
        if not isinstance(models, list) or len(models) > 256:
            raise ValueError("Ollama returned an invalid resident-model resource report.")
        safe_models = []
        for item in models:
            if not isinstance(item, dict):
                continue
            safe_models.append({
                key: item[key]
                for key in ("name", "model", "size", "size_vram", "context_length", "expires_at")
                if isinstance(item.get(key), (str, int, float)) and not isinstance(item.get(key), bool)
            })
        return {
            "source": "ollama_api_ps",
            "resident_model_count": len(safe_models),
            "models": safe_models,
        }

    async def unload_model(self, model: str) -> dict[str, Any]:
        """Unload a resident model from memory; leave its on-disk model intact."""
        if not isinstance(model, str) or not model.strip() or len(model) > 512:
            raise ValueError("A bounded model identity is required for unloading.")
        requested = model.strip().removeprefix("ollama:").casefold()
        report = await self.get_resource_report()
        resident = next((
            item for item in report["models"]
            if requested in {
                str(item.get("name", "")).removeprefix("ollama:").casefold(),
                str(item.get("model", "")).removeprefix("ollama:").casefold(),
            }
        ), None)
        if resident is None:
            return {"state": "not_resident", "model": model}
        resident_name = resident.get("name") or resident.get("model")
        async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
            response = await client.post(
                f"{_ollama_base_url()}/api/generate",
                json={"model": resident_name, "prompt": "", "stream": False, "keep_alive": 0},
            )
            response.raise_for_status()
        return {"state": "unloaded", "model": resident_name}
