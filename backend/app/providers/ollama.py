
import httpx
import os
import json
from typing import Any

from app.providers.base import BaseProvider

OLLAMA_URL = "http://localhost:11434"
DEFAULT_CONTEXT_TOKENS = 4096
MAX_CONTEXT_TOKENS = 4096


def _configured_context_limit() -> int:
    raw_value = os.getenv("NADS_OLLAMA_NUM_CTX", str(DEFAULT_CONTEXT_TOKENS))
    try:
        value = int(raw_value)
    except (TypeError, ValueError) as error:
        raise ValueError("NADS_OLLAMA_NUM_CTX must be an integer from 512 to 4096.") from error
    if not 512 <= value <= MAX_CONTEXT_TOKENS:
        raise ValueError("NADS_OLLAMA_NUM_CTX must be an integer from 512 to 4096.")
    return value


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
                    f"{OLLAMA_URL}/api/tags"
                )
                return response.status_code == 200

        except httpx.HTTPError:
            return False

    async def discover_models(self) -> list[dict[str, Any]]:

        async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
            response = await client.get(
                f"{OLLAMA_URL}/api/tags"
            )
            response.raise_for_status()
            data = response.json()

        models = []

        for item in data.get("models", []):
            details = item.get("details", {})

            models.append({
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
            })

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
        requested_context = options.get("num_ctx", context_limit)
        if isinstance(requested_context, bool) or not isinstance(requested_context, int) or requested_context < 1:
            raise ValueError("Ollama options.num_ctx must be a positive integer.")
        options["num_ctx"] = min(requested_context, context_limit)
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
                f"{OLLAMA_URL}/api/generate",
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
        requested_context = options.get("num_ctx", context_limit)
        if isinstance(requested_context, bool) or not isinstance(requested_context, int) or requested_context < 1:
            raise ValueError("Ollama options.num_ctx must be a positive integer.")
        options["num_ctx"] = min(requested_context, context_limit)
        if kwargs.get("max_output_tokens") is not None:
            options["num_predict"] = kwargs["max_output_tokens"]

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
                "POST", f"{OLLAMA_URL}/api/generate", json=payload,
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
            response = await client.get(f"{OLLAMA_URL}/api/ps")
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
                f"{OLLAMA_URL}/api/generate",
                json={"model": resident_name, "prompt": "", "stream": False, "keep_alive": 0},
            )
            response.raise_for_status()
        return {"state": "unloaded", "model": resident_name}
