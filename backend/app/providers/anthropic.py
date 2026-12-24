import os
from typing import Any

import httpx

from app.providers.base import BaseProvider


ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1"
ANTHROPIC_API_VERSION = "2023-06-01"


class AnthropicProvider(BaseProvider):
    """Anthropic Messages API adapter using the shared provider contract."""

    provider_name = "anthropic"
    provider_protocol = "anthropic-messages"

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
