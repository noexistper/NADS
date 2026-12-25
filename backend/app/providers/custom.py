import os
from typing import Any

import httpx

from app.database.model_repository import model_repository
from app.providers.base import BaseProvider
from app.security.custom_endpoint import validate_custom_api_endpoint


class CustomProvider(BaseProvider):
    """OpenAI-compatible chat adapter for explicitly registered endpoints."""

    provider_name = "custom"
    inventory_kind = "custom"
    provider_protocol = "openai-compatible-http"

    def authentication_status(self) -> str:
        return "optional_configured" if os.getenv("CUSTOM_PROVIDER_API_KEY") else "optional_absent"

    def availability_scope(self) -> str:
        # is_available verifies local registration, not the remote endpoint.
        return "configuration_only"

    @staticmethod
    def _validate_endpoint(endpoint: str) -> str:
        return validate_custom_api_endpoint(endpoint)

    @staticmethod
    def _endpoint_for_chat_completions(endpoint: str) -> str:
        endpoint = CustomProvider._validate_endpoint(endpoint)
        if endpoint.endswith("/chat/completions"):
            return endpoint
        return f"{endpoint}/chat/completions"

    @staticmethod
    def _record_id(model: str) -> str:
        if model.startswith("custom:"):
            return model
        return f"custom:{model}"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        api_key = os.getenv("CUSTOM_PROVIDER_API_KEY")
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    async def is_available(self) -> bool:
        try:
            models = model_repository.list_all(provider="custom", limit=1000)
        except Exception:
            return False

        return any(model.get("api_endpoint") for model in models)

    async def discover_models(self) -> list[dict[str, Any]]:
        return [
            {**{k: model[k] for k in ("model_id", "name", "api_endpoint", "capabilities", "tags",
                                     "cost_per_million_input_tokens", "cost_per_million_output_tokens") if k in model},
             **(model.get("metadata") or {})}
            for model in model_repository.list_all(provider="custom", limit=1000)
            if model.get("api_endpoint")
        ]

    @staticmethod
    def _extract_text(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "".join(
                block.get("text", "")
                for block in content
                if isinstance(block, dict)
                and block.get("type") in {"text", "output_text"}
                and isinstance(block.get("text"), str)
            )
        return ""

    async def generate(
        self,
        model: str,
        prompt: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        record = model_repository.get(self._record_id(model))
        if not record or record.get("provider") != "custom" or record.get("is_active") is False:
            raise ValueError(f"Custom model is not registered: {model}")

        endpoint = record.get("api_endpoint")
        if not endpoint:
            raise ValueError(f"Custom model has no API endpoint: {model}")

        options = kwargs.get("options")
        payload: dict[str, Any] = dict(options) if isinstance(options, dict) else {}
        messages: list[dict[str, str]] = []

        instructions = kwargs.get("instructions")
        if instructions:
            messages.append({"role": "system", "content": instructions})
        messages.append({"role": "user", "content": prompt})

        payload["model"] = self._record_id(model).removeprefix("custom:")
        payload["messages"] = messages
        payload["stream"] = False

        max_output_tokens = kwargs.get("max_output_tokens")
        if max_output_tokens is not None:
            payload["max_tokens"] = max_output_tokens

        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(
                self._endpoint_for_chat_completions(endpoint),
                headers=self._headers(),
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        choices = data.get("choices") or []
        choice = choices[0] if choices else {}
        message = choice.get("message") or {}
        raw_usage = data.get("usage")
        raw_usage = raw_usage if isinstance(raw_usage, dict) else {}
        usage = {
            "input_tokens": raw_usage.get("prompt_tokens"),
            "output_tokens": raw_usage.get("completion_tokens"),
            "total_tokens": raw_usage.get("total_tokens"),
            **raw_usage,
        }

        return {
            "provider": self.provider_name,
            "model": data.get("model", payload["model"]),
            "response_id": data.get("id"),
            "response": self._extract_text(message.get("content")),
            "usage": usage,
            "finish_reason": choice.get("finish_reason"),
            "raw_response": data,
        }
