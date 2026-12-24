import os
from typing import Any

import httpx
from dotenv import load_dotenv

from app.providers.base import BaseProvider

load_dotenv()

OPENAI_BASE_URL = "https://api.openai.com/v1"

class OpenAIProvider(BaseProvider):

    provider_name = "openai"
    provider_protocol = "openai-chat-completions"

    def authentication_status(self) -> str:
        return "configured" if self.api_key else "required"

    def __init__(self):
        self.api_key = os.getenv("OPENAI_API_KEY")

    def _headers(self) -> dict[str, str]:

        if not self.api_key:
            raise ValueError(
                "OPENAI_API_KEY is not configured."
            )

        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

    async def is_available(self) -> bool:

        if not self.api_key:
            return False

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    f"{OPENAI_BASE_URL}/models",
                    headers=self._headers()
                )

                return response.status_code == 200

        except (httpx.HTTPError, ValueError):
            return False

    async def discover_models(self) -> list[dict[str, Any]]:

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{OPENAI_BASE_URL}/models",
                headers=self._headers()
            )

            response.raise_for_status()
            data = response.json()

        models = []

        for item in data.get("data", []):

            model_id = item.get("id")

            if not model_id:
                continue

            models.append({
                "model_id": f"openai:{model_id}",
                "name": model_id,
                "provider": "openai",
                "provider_type": "cloud",
                "status": "available",
                "capabilities": [],
                "tags": ["openai", "cloud"],
                "owned_by": item.get("owned_by")
            })

        return models

    async def generate(
        self,
        model: str,
        prompt: str,
        **kwargs: Any
    ) -> dict[str, Any]:

        # Accept either a plain model ID or NADS model ID.
        if model.startswith("openai:"):
            model = model.removeprefix("openai:")

        options = kwargs.get("options")
        payload = dict(options) if isinstance(options, dict) else {}
        payload.update({
            "model": model,
            "input": prompt
        })

        if "instructions" in kwargs:
            payload["instructions"] = kwargs["instructions"]

        if "max_output_tokens" in kwargs:
            payload["max_output_tokens"] = kwargs[
                "max_output_tokens"
            ]

        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(
                f"{OPENAI_BASE_URL}/responses",
                headers=self._headers(),
                json=payload
            )

            response.raise_for_status()
            data = response.json()

        output_text = ""

        for item in data.get("output", []):

            if item.get("type") != "message":
                continue

            for content in item.get("content", []):

                if content.get("type") == "output_text":
                    output_text += content.get("text", "")

        return {
            "provider": "openai",
            "model": data.get("model", model),
            "response_id": data.get("id"),
            "output": output_text,
            "usage": data.get("usage"),
            "raw_response": data
        }
