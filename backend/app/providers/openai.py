import json
import os
from typing import Any

import httpx
from dotenv import load_dotenv

from app.providers.base import BaseProvider

load_dotenv()

OPENAI_BASE_URL = "https://api.openai.com/v1"

class OpenAIProvider(BaseProvider):

    provider_name = "openai"
    model_provider_type = "cloud"
    # The current adapter reads one /models page. Preserve the rest of the
    # inventory until pagination is implemented and completeness is provable.
    complete_inventory = False
    provider_protocol = "openai-responses"
    supports_streaming = True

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

    async def stream_generate(self, model: str, prompt: str, **kwargs: Any):
        """Translate OpenAI Responses SSE events to NADS stream events."""
        if model.startswith("openai:"):
            model = model.removeprefix("openai:")

        options = kwargs.get("options")
        payload = dict(options) if isinstance(options, dict) else {}
        payload.update({"model": model, "input": prompt, "stream": True})
        if kwargs.get("instructions") is not None:
            payload["instructions"] = kwargs["instructions"]
        if kwargs.get("max_output_tokens") is not None:
            payload["max_output_tokens"] = kwargs["max_output_tokens"]

        async with httpx.AsyncClient(timeout=180.0) as client:
            async with client.stream(
                "POST", f"{OPENAI_BASE_URL}/responses", headers=self._headers(), json=payload,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line or line.startswith(":") or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    if len(data) > 1_000_000:
                        raise ValueError("OpenAI stream event exceeded the 1 MB limit.")
                    try:
                        event = json.loads(data)
                    except (TypeError, ValueError) as error:
                        raise ValueError("OpenAI stream returned invalid event data.") from error
                    if not isinstance(event, dict):
                        raise ValueError("OpenAI stream returned a non-object event.")
                    event_type = event.get("type")
                    if event_type == "response.output_text.delta":
                        delta = event.get("delta")
                        if not isinstance(delta, str):
                            raise ValueError("OpenAI stream text delta was not text.")
                        if delta:
                            yield {"type": "delta", "text": delta}
                    elif event_type in {"response.failed", "error"}:
                        raise ValueError("OpenAI streaming response failed.")
                    elif event_type in {"response.completed", "response.incomplete"}:
                        completed = event.get("response")
                        if not isinstance(completed, dict):
                            raise ValueError("OpenAI stream completion omitted response metadata.")
                        usage = completed.get("usage")
                        if not isinstance(usage, dict):
                            usage = {}
                        normalized_usage = {
                            "input_tokens": usage.get("input_tokens"),
                            "output_tokens": usage.get("output_tokens"),
                        }
                        reason = "stop"
                        if event_type == "response.incomplete":
                            details = completed.get("incomplete_details")
                            reason = details.get("reason", "incomplete") if isinstance(details, dict) else "incomplete"
                        yield {
                            "type": "completed",
                            "usage": {key: value for key, value in normalized_usage.items() if value is not None},
                            "finish_reason": reason,
                            "provider_metadata": {
                                key: completed[key]
                                for key in ("id", "model", "status")
                                if key in completed
                            },
                        }
                        return
