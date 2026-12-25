import asyncio
import os
from typing import Any

import httpx

from app.providers.base import BaseProvider


HUGGINGFACE_BASE_URL = "https://router.huggingface.co/v1"


class HuggingFaceProvider(BaseProvider):
    """Hugging Face Inference Providers chat-completion adapter."""

    provider_name = "huggingface"
    inventory_kind = "huggingface"
    provider_protocol = "huggingface-inference"
    supports_image_input = True
    operation_capability_requirements = {
        "generation": None,
        "image_input": "vision",
        "embeddings": "embeddings",
        "audio_transcription": "audio",
        "speech_generation": "speech_generation",
        "video_generation": "video_generation",
    }

    def authentication_status(self) -> str:
        return "configured" if self.token else "required"

    def __init__(self, token: str | None = None):
        if token is not None:
            self.token = token
        else:
            self.token = (
                os.getenv("HF_TOKEN")
                or os.getenv("HUGGINGFACEHUB_API_TOKEN")
            )

    def _headers(self) -> dict[str, str]:
        if not self.token:
            raise ValueError(
                "HF_TOKEN or HUGGINGFACEHUB_API_TOKEN is not configured."
            )

        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def _model_id(model: str) -> str:
        if model.startswith("huggingface:"):
            return model.removeprefix("huggingface:")
        return model

    def _create_video_inference_client(self):
        if not self.token:
            raise ValueError(
                "HF_TOKEN or HUGGINGFACEHUB_API_TOKEN is not configured."
            )
        from huggingface_hub import InferenceClient

        return InferenceClient(
            provider="auto",
            api_key=self.token,
            timeout=600,
        )

    async def is_available(self) -> bool:
        if not self.token:
            return False

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    f"{HUGGINGFACE_BASE_URL}/models",
                    headers=self._headers(),
                )
                return response.status_code == 200
        except (httpx.HTTPError, ValueError):
            return False

    async def discover_models(self) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{HUGGINGFACE_BASE_URL}/models",
                headers=self._headers(),
            )
            response.raise_for_status()
            data = response.json()

        models: list[dict[str, Any]] = []
        for item in data.get("data", []):
            model_id = item.get("id")
            if not model_id:
                continue

            providers = item.get("providers") or []
            context_lengths = [
                provider.get("context_length")
                for provider in providers
                if isinstance(provider, dict)
                and isinstance(provider.get("context_length"), int)
            ]
            models.append({
                "model_id": f"huggingface:{model_id}",
                "name": model_id,
                "provider": self.provider_name,
                "provider_type": "huggingface",
                "status": "available",
                "capabilities": [],
                "tags": ["huggingface", "inference-provider", "chat"],
                "providers": providers,
                "architecture": (
                    item.get("architecture")
                    if isinstance(item.get("architecture"), str)
                    else None
                ),
                "model_architecture": (
                    item.get("architecture")
                    if isinstance(item.get("architecture"), dict)
                    else None
                ),
                "reasoning": item.get("reasoning"),
                "context_length": max(context_lengths, default=None),
                "owned_by": item.get("owned_by"),
                "created": item.get("created"),
            })

        return models

    @staticmethod
    def _extract_text(content: Any) -> str:
        if isinstance(content, str):
            return content

        if isinstance(content, list):
            return "".join(
                part.get("text", "")
                for part in content
                if isinstance(part, dict)
                and part.get("type") in {"text", "output_text"}
                and isinstance(part.get("text"), str)
            )

        return ""

    async def generate(
        self,
        model: str,
        prompt: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        options = kwargs.get("options")
        payload: dict[str, Any] = dict(options) if isinstance(options, dict) else {}

        messages: list[dict[str, Any]] = []
        instructions = kwargs.get("instructions")
        if instructions:
            messages.append({"role": "system", "content": instructions})
        image_data_urls = kwargs.get("image_data_urls")
        if isinstance(image_data_urls, list) and image_data_urls:
            content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
            content.extend(
                {
                    "type": "image_url",
                    "image_url": {"url": image_data_url},
                }
                for image_data_url in image_data_urls
            )
            messages.append({"role": "user", "content": content})
        else:
            messages.append({"role": "user", "content": prompt})

        payload["model"] = self._model_id(model)
        payload["messages"] = messages
        payload["stream"] = False

        max_output_tokens = kwargs.get("max_output_tokens")
        if max_output_tokens is not None:
            payload["max_tokens"] = max_output_tokens

        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(
                f"{HUGGINGFACE_BASE_URL}/chat/completions",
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
            "model": data.get("model", self._model_id(model)),
            "response_id": data.get("id"),
            "response": self._extract_text(message.get("content")),
            "usage": usage,
            "finish_reason": choice.get("finish_reason"),
            "raw_response": data,
        }

    async def embed(
        self,
        model: str,
        inputs: list[str],
        **kwargs: Any,
    ) -> dict[str, Any]:
        payload = {
            "model": self._model_id(model),
            "input": inputs,
        }
        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(
                f"{HUGGINGFACE_BASE_URL}/embeddings",
                headers=self._headers(),
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ValueError("Hugging Face returned an invalid embeddings response.")
        return {
            "model": data.get("model", self._model_id(model)),
            "embeddings": [item.get("embedding") for item in items],
            "usage": data.get("usage") or {},
            "provider_metadata": {
                key: value
                for key, value in data.items()
                if key not in {"data", "usage", "model"}
            },
        }

    async def transcribe_audio(
        self,
        model: str,
        audio: bytes,
        mime_type: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        extension_by_mime_type = {
            "audio/flac": "flac",
            "audio/mp4": "m4a",
            "audio/mpeg": "mp3",
            "audio/ogg": "ogg",
            "audio/wav": "wav",
            "audio/webm": "webm",
        }
        extension = extension_by_mime_type.get(mime_type)
        if extension is None:
            raise ValueError("Unsupported audio MIME type.")

        data = {"model": self._model_id(model)}
        language = kwargs.get("language")
        if language:
            data["language"] = language

        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(
                f"{HUGGINGFACE_BASE_URL}/audio/transcriptions",
                headers={"Authorization": self._headers()["Authorization"]},
                data=data,
                files={
                    "file": (
                        f"audio.{extension}",
                        audio,
                        mime_type,
                    ),
                },
            )
            response.raise_for_status()
            raw_data = response.json()

        if isinstance(raw_data, dict):
            transcript = raw_data.get("text", "")
            usage = raw_data.get("usage")
            response_id = raw_data.get("id")
        elif isinstance(raw_data, str):
            transcript = raw_data
            usage = None
            response_id = None
            raw_data = {"text": raw_data}
        else:
            raise ValueError("Hugging Face returned an invalid transcription response.")
        if not isinstance(transcript, str):
            raise ValueError("Hugging Face returned an invalid transcription response.")

        result = {
            "provider": self.provider_name,
            "model": self._model_id(model),
            "response": transcript,
            "raw_response": raw_data,
        }
        if isinstance(usage, dict):
            result["usage"] = usage
        if response_id is not None:
            result["response_id"] = response_id
        return result

    async def synthesize_speech(
        self,
        model: str,
        text: str,
        voice: str,
        response_format: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        default_mime_types = {
            "aac": "audio/aac",
            "flac": "audio/flac",
            "mp3": "audio/mpeg",
            "opus": "audio/opus",
            "pcm": "audio/pcm",
            "wav": "audio/wav",
        }
        payload = {
            "model": self._model_id(model),
            "voice": voice,
            "input": text,
            "response_format": response_format,
        }
        audio_chunks: list[bytes] = []
        audio_size = 0
        async with httpx.AsyncClient(timeout=180.0) as client:
            async with client.stream(
                "POST",
                f"{HUGGINGFACE_BASE_URL}/audio/speech",
                headers=self._headers(),
                json=payload,
            ) as response:
                response.raise_for_status()
                content_length = response.headers.get("content-length")
                if content_length and int(content_length) > 10_000_000:
                    raise ValueError("Generated speech audio exceeds 10 MB.")
                mime_type = (
                    response.headers.get("content-type", "")
                    .split(";", 1)[0]
                    .strip()
                )
                async for chunk in response.aiter_bytes():
                    audio_size += len(chunk)
                    if audio_size > 10_000_000:
                        raise ValueError("Generated speech audio exceeds 10 MB.")
                    audio_chunks.append(chunk)

        if not audio_size:
            raise ValueError("Hugging Face returned empty speech audio.")
        if not mime_type.startswith("audio/"):
            mime_type = default_mime_types[response_format]
        return {
            "model": self._model_id(model),
            "audio": b"".join(audio_chunks),
            "mime_type": mime_type,
            "provider_metadata": {"response_format": response_format},
        }

    async def generate_video(
        self,
        model: str,
        prompt: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        client = self._create_video_inference_client()
        supported_options = {
            key: kwargs[key]
            for key in (
                "guidance_scale",
                "negative_prompt",
                "num_frames",
                "num_inference_steps",
                "seed",
            )
            if kwargs.get(key) is not None
        }
        video = await asyncio.to_thread(
            client.text_to_video,
            prompt,
            model=self._model_id(model),
            **supported_options,
        )
        if not isinstance(video, bytes) or not video:
            raise ValueError("Hugging Face returned invalid video data.")
        if len(video) > 20_000_000:
            raise ValueError("Generated video exceeds 20 MB.")
        if len(video) < 8 or video[4:8] != b"ftyp":
            raise ValueError("Hugging Face returned an unsupported video format.")
        return {
            "model": self._model_id(model),
            "video": video,
            "mime_type": "video/mp4",
            "provider_metadata": supported_options,
        }
