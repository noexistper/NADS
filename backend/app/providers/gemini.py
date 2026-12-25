import os
from typing import Any
from urllib.parse import quote

import httpx

from app.providers.base import BaseProvider


GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiProvider(BaseProvider):
    """Google Gemini Developer API adapter using REST generateContent."""

    provider_name = "gemini"
    model_provider_type = "cloud"
    complete_inventory = True
    provider_protocol = "gemini-generate-content"

    def authentication_status(self) -> str:
        return "configured" if self.api_key else "required"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key if api_key is not None else os.getenv(
            "GEMINI_API_KEY"
        )

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not configured.")

        return {
            "x-goog-api-key": self.api_key,
            "content-type": "application/json",
        }

    @staticmethod
    def _model_name(model: str) -> str:
        if model.startswith("gemini:"):
            model = model.removeprefix("gemini:")
        return model.removeprefix("models/")

    async def is_available(self) -> bool:
        if not self.api_key:
            return False

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    f"{GEMINI_BASE_URL}/models",
                    headers=self._headers(),
                    params={"pageSize": 1},
                )
                return response.status_code == 200
        except (httpx.HTTPError, ValueError):
            return False

    async def discover_models(self) -> list[dict[str, Any]]:
        models: list[dict[str, Any]] = []
        page_token: str | None = None

        async with httpx.AsyncClient(timeout=30.0) as client:
            while True:
                params: dict[str, Any] = {"pageSize": 100}
                if page_token:
                    params["pageToken"] = page_token

                response = await client.get(
                    f"{GEMINI_BASE_URL}/models",
                    headers=self._headers(),
                    params=params,
                )
                response.raise_for_status()
                data = response.json()

                for item in data.get("models", []):
                    resource_name = item.get("name")
                    if not resource_name:
                        continue

                    methods = item.get("supportedGenerationMethods") or []
                    if methods and "generateContent" not in methods:
                        continue

                    model_id = self._model_name(resource_name)
                    models.append({
                        "model_id": f"gemini:{model_id}",
                        "name": item.get("displayName") or model_id,
                        "provider": self.provider_name,
                        "provider_type": "cloud",
                        "status": "available",
                        "capabilities": [],
                        "provider_capabilities": methods,
                        "tags": ["gemini", "cloud"],
                        **{
                            key: item[key]
                            for key in (
                                "version",
                                "description",
                                "inputTokenLimit",
                                "outputTokenLimit",
                                "thinking",
                            )
                            if key in item
                        },
                    })

                next_page_token = data.get("nextPageToken")
                if not next_page_token or next_page_token == page_token:
                    break
                page_token = next_page_token

        return models

    async def generate(
        self,
        model: str,
        prompt: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        model_name = self._model_name(model)
        options = kwargs.get("options")
        if isinstance(options, dict):
            generation_config = dict(options.get("generationConfig", options))
        else:
            generation_config = {}

        aliases = {
            "top_p": "topP",
            "top_k": "topK",
            "max_output_tokens": "maxOutputTokens",
            "stop_sequences": "stopSequences",
            "response_mime_type": "responseMimeType",
        }
        for old_name, api_name in aliases.items():
            if old_name in generation_config and api_name not in generation_config:
                generation_config[api_name] = generation_config.pop(old_name)

        max_output_tokens = kwargs.get("max_output_tokens")
        if max_output_tokens is not None:
            generation_config["maxOutputTokens"] = max_output_tokens

        payload: dict[str, Any] = {
            "contents": [{
                "role": "user",
                "parts": [{"text": prompt}],
            }],
        }
        if generation_config:
            payload["generationConfig"] = generation_config

        instructions = kwargs.get("instructions")
        if instructions:
            payload["systemInstruction"] = {
                "parts": [{"text": instructions}],
            }

        encoded_model = quote(model_name, safe="-")
        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(
                f"{GEMINI_BASE_URL}/models/{encoded_model}:generateContent",
                headers=self._headers(),
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        candidates = data.get("candidates") or []
        candidate = candidates[0] if candidates else {}
        content = candidate.get("content") or {}
        parts = content.get("parts") or []
        output_text = "".join(
            part.get("text", "")
            for part in parts
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )

        raw_usage = data.get("usageMetadata")
        raw_usage = raw_usage if isinstance(raw_usage, dict) else {}
        usage = {
            "input_tokens": raw_usage.get("promptTokenCount"),
            "output_tokens": raw_usage.get("candidatesTokenCount"),
            "total_tokens": raw_usage.get("totalTokenCount"),
            **raw_usage,
        }

        provider_metadata = {
            key: value
            for key, value in {
                "prompt_feedback": data.get("promptFeedback"),
                "candidate_index": candidate.get("index"),
                "safety_ratings": candidate.get("safetyRatings"),
                "citation_metadata": candidate.get("citationMetadata"),
                "grounding_metadata": candidate.get("groundingMetadata"),
                "url_context_metadata": candidate.get("urlContextMetadata"),
            }.items()
            if value is not None
        }

        return {
            "provider": self.provider_name,
            "model": data.get("modelVersion", model_name),
            "response_id": data.get("responseId"),
            "response": output_text,
            "usage": usage,
            "finish_reason": candidate.get("finishReason"),
            "model_version": data.get("modelVersion"),
            **provider_metadata,
            "raw_response": data,
        }
