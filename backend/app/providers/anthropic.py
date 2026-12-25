import os
import json
from typing import Any

import httpx

from app.providers.base import BaseProvider


ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1"
ANTHROPIC_API_VERSION = "2023-06-01"


class AnthropicProvider(BaseProvider):
    """Anthropic Messages API adapter using the shared provider contract."""

    provider_name = "anthropic"
    model_provider_type = "cloud"
    complete_inventory = True
    provider_protocol = "anthropic-messages"
    supports_streaming = True

    def authentication_status(self) -> str:
        return "configured" if self.api_key else "required"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key if api_key is not None else os.getenv(
            "ANTHROPIC_API_KEY"
        )

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise ValueError("ANTHROPIC_API_KEY is not configured.")

        return {
            "x-api-key": self.api_key,
            "anthropic-version": ANTHROPIC_API_VERSION,
            "content-type": "application/json",
        }

    async def is_available(self) -> bool:
        if not self.api_key:
            return False

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    f"{ANTHROPIC_BASE_URL}/models",
                    headers=self._headers(),
                    params={"limit": 1},
                )
                return response.status_code == 200
        except (httpx.HTTPError, ValueError):
            return False

    async def discover_models(self) -> list[dict[str, Any]]:
        models: list[dict[str, Any]] = []
        after_id: str | None = None

        async with httpx.AsyncClient(timeout=30.0) as client:
            while True:
                params: dict[str, Any] = {"limit": 1000}
                if after_id:
                    params["after_id"] = after_id

                response = await client.get(
                    f"{ANTHROPIC_BASE_URL}/models",
                    headers=self._headers(),
                    params=params,
                )
                response.raise_for_status()
                data = response.json()

                for item in data.get("data", []):
                    model_id = item.get("id")
                    if not model_id:
                        continue

                    models.append({
                        "model_id": f"anthropic:{model_id}",
                        "name": item.get("display_name") or model_id,
                        "provider": self.provider_name,
                        "provider_type": "cloud",
                        "status": "available",
                        "capabilities": [],
                        "tags": ["anthropic", "cloud"],
                        "provider_capabilities": item.get("capabilities"),
                        **{
                            key: item[key]
                            for key in (
                                "created_at",
                                "type",
                                "lifecycle",
                                "max_input_tokens",
                                "max_tokens",
                                "capabilities",
                            )
                            if key in item
                        },
                    })

                if not data.get("has_more"):
                    break

                next_after_id = data.get("last_id")
                if not next_after_id or next_after_id == after_id:
                    break
                after_id = next_after_id

        return models

    async def generate(
        self,
        model: str,
        prompt: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        if model.startswith("anthropic:"):
            model = model.removeprefix("anthropic:")

        options = kwargs.get("options")
        payload: dict[str, Any] = dict(options) if isinstance(options, dict) else {}
        payload.update({
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": kwargs.get("max_output_tokens")
            or payload.get("max_tokens")
            or 1024,
        })

        instructions = kwargs.get("instructions")
        if instructions:
            payload["system"] = instructions

        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(
                f"{ANTHROPIC_BASE_URL}/messages",
                headers=self._headers(),
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        content = data.get("content", [])
        output_text = "".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ) if isinstance(content, list) else ""

        raw_usage = data.get("usage")
        raw_usage = raw_usage if isinstance(raw_usage, dict) else {}
        input_tokens = raw_usage.get("input_tokens", 0)
        input_tokens += raw_usage.get("cache_creation_input_tokens", 0)
        input_tokens += raw_usage.get("cache_read_input_tokens", 0)
        output_tokens = raw_usage.get("output_tokens")

        usage = dict(raw_usage)
        usage["input_tokens"] = input_tokens
        usage["output_tokens"] = output_tokens
        if output_tokens is not None:
            usage["total_tokens"] = input_tokens + output_tokens

        return {
            "provider": self.provider_name,
            "model": data.get("model", model),
            "response_id": data.get("id"),
            "response": output_text,
            "usage": usage,
            "finish_reason": data.get("stop_reason"),
            "raw_response": data,
        }

    async def stream_generate(self, model: str, prompt: str, **kwargs: Any):
        """Translate Anthropic Messages SSE events to the shared stream contract."""
        if model.startswith("anthropic:"):
            model = model.removeprefix("anthropic:")

        options = kwargs.get("options")
        payload: dict[str, Any] = dict(options) if isinstance(options, dict) else {}
        payload.update({
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": kwargs.get("max_output_tokens")
            or payload.get("max_tokens")
            or 1024,
            "stream": True,
        })
        if kwargs.get("instructions"):
            payload["system"] = kwargs["instructions"]

        usage: dict[str, Any] = {}
        metadata: dict[str, Any] = {}
        finish_reason = None
        terminal = False
        async with httpx.AsyncClient(timeout=180.0) as client:
            async with client.stream(
                "POST", f"{ANTHROPIC_BASE_URL}/messages", headers=self._headers(), json=payload,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line or line.startswith(":") or not line.startswith("data:"):
                        continue
                    encoded = line[5:].strip()
                    if len(encoded) > 1_000_000:
                        raise ValueError("Anthropic stream event exceeded the 1 MB limit.")
                    try:
                        event = json.loads(encoded)
                    except (TypeError, ValueError) as error:
                        raise ValueError("Anthropic stream returned invalid event data.") from error
                    if not isinstance(event, dict):
                        raise ValueError("Anthropic stream returned a non-object event.")
                    event_type = event.get("type")
                    if event_type == "message_start":
                        message = event.get("message")
                        if isinstance(message, dict):
                            metadata.update({key: message[key] for key in ("id", "model") if key in message})
                            initial_usage = message.get("usage")
                            if isinstance(initial_usage, dict):
                                usage.update(initial_usage)
                    elif event_type == "content_block_delta":
                        delta = event.get("delta")
                        if isinstance(delta, dict) and delta.get("type") == "text_delta":
                            text = delta.get("text")
                            if not isinstance(text, str):
                                raise ValueError("Anthropic stream text delta was not text.")
                            if text:
                                yield {"type": "delta", "text": text}
                    elif event_type == "message_delta":
                        delta = event.get("delta")
                        if isinstance(delta, dict):
                            finish_reason = delta.get("stop_reason", finish_reason)
                        next_usage = event.get("usage")
                        if isinstance(next_usage, dict):
                            usage.update(next_usage)
                    elif event_type == "error":
                        raise ValueError("Anthropic streaming response failed.")
                    elif event_type == "message_stop":
                        normalized_usage = {
                            "input_tokens": sum(
                                usage[key] for key in (
                                    "input_tokens", "cache_creation_input_tokens",
                                    "cache_read_input_tokens",
                                ) if isinstance(usage.get(key), int)
                                and not isinstance(usage.get(key), bool)
                            ),
                            "output_tokens": usage.get("output_tokens"),
                        }
                        yield {
                            "type": "completed",
                            "usage": {key: value for key, value in normalized_usage.items() if value is not None},
                            "finish_reason": finish_reason,
                            "provider_metadata": metadata,
                        }
                        terminal = True
                        return
        if not terminal:
            raise ValueError("Anthropic stream ended without a message_stop event.")
