
from abc import ABC, abstractmethod
from typing import Any


class BaseProvider(ABC):
    """
    Common interface for every AI provider.

    All provider integrations should implement this interface.

    Provider adapters may retain provider-specific response details, but
    generated text should be available as ``response`` or ``output`` and
    token counts should use ``input_tokens``/``output_tokens`` or the legacy
    ``prompt_tokens``/``completion_tokens`` names. ProviderManager converts
    those values into the shared ExecutionResult schema.
    """

    provider_name: str = "unknown"

    @abstractmethod
    async def is_available(self) -> bool:
        """Check whether the provider can be reached."""
        pass

    def authentication_status(self) -> str:
        """Return a credential state without exposing credential material."""
        return "unknown"

    def availability_scope(self) -> str:
        """Describe what a successful availability check establishes."""
        return "provider_endpoint_probe"

    @abstractmethod
    async def discover_models(self) -> list[dict[str, Any]]:
        """Retrieve models available through this provider."""
        pass

    @abstractmethod
    async def generate(
        self,
        model: str,
        prompt: str,
        **kwargs: Any
    ) -> dict[str, Any]:
        """Execute an inference request."""
        pass

    async def embed(
        self,
        model: str,
        inputs: list[str],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Create text embeddings when the provider supports that task."""
        raise NotImplementedError(
            f"Provider {self.provider_name} does not support embeddings."
        )

    async def transcribe_audio(
        self,
        model: str,
        audio: bytes,
        mime_type: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Transcribe audio when the provider supports speech recognition."""
        raise NotImplementedError(
            f"Provider {self.provider_name} does not support audio transcription."
        )

    async def synthesize_speech(
        self,
        model: str,
        text: str,
        voice: str,
        response_format: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Generate speech audio when the provider supports text-to-speech."""
        raise NotImplementedError(
            f"Provider {self.provider_name} does not support speech generation."
        )

    async def generate_video(
        self,
        model: str,
        prompt: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Generate video from text when the provider supports that task."""
        raise NotImplementedError(
            f"Provider {self.provider_name} does not support video generation."
        )

    def get_provider_info(self) -> dict[str, str]:
        return {
            "provider": self.provider_name,
            "type": "ai_provider",
            "authentication_status": self.authentication_status(),
            "availability_scope": self.availability_scope(),
        }
