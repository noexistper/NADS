
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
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
    provider_protocol: str = "unspecified"
    execution_scope: str = "external"
    # A remote search or a paged inventory cannot prove removal.
    complete_inventory = False
    inventory_kind: str | None = None
    model_provider_type: str | None = None
    uses_managed_connection: bool = False
    adapter_operations: tuple[str, ...] = ()
    # Optional open-vocabulary mapping from an adapter operation to the model
    # capability needed to perform it. None means the operation has no
    # separately declared model capability requirement.
    operation_capability_requirements: dict[str, str | None] = {"generation": None}
    supports_streaming: bool = False
    supports_image_input: bool = False
    supports_cancellation: bool = False
    supports_resource_reporting: bool = False
    supports_usage_reporting: bool = False
    supports_pricing_reporting: bool = False
    supports_rate_limit_reporting: bool = False
    supports_model_unloading: bool = False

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

    def adapter_contract(self) -> dict[str, Any]:
        """Describe adapter interfaces without asserting model support."""
        generic_dispatch_implemented = (
            getattr(type(self), "execute_operation", None)
            is not getattr(BaseProvider, "execute_operation", None)
        )
        declared_generic_operations = set(self.adapter_operations)
        operations = set(declared_generic_operations if generic_dispatch_implemented else ())
        feature_methods = {
            "image_input": ("generate", self.supports_image_input),
            "streaming": ("stream_generate", self.supports_streaming),
            "cancellation": ("cancel_execution", self.supports_cancellation),
            "resource_reporting": ("get_resource_report", self.supports_resource_reporting),
            "usage_reporting": ("get_usage_report", self.supports_usage_reporting),
            "pricing_reporting": ("get_pricing_report", self.supports_pricing_reporting),
            "rate_limit_reporting": ("get_rate_limit_report", self.supports_rate_limit_reporting),
            "model_unloading": ("unload_model", self.supports_model_unloading),
        }
        warnings = []
        feature_support = {}
        for feature, (method_name, claimed) in feature_methods.items():
            implemented = getattr(type(self), method_name, None) is not getattr(BaseProvider, method_name, None)
            feature_support[feature] = bool(claimed and implemented)
            if claimed and not implemented:
                warnings.append(f"{feature} was declared but {method_name} is not implemented")
            if claimed and implemented:
                operations.add(feature if feature == "image_input" else method_name)
        for operation, method_name in (
            ("generation", "generate"),
            ("embeddings", "embed"),
            ("audio_transcription", "transcribe_audio"),
            ("speech_generation", "synthesize_speech"),
            ("video_generation", "generate_video"),
        ):
            implementation = getattr(type(self), method_name, None)
            base_implementation = getattr(BaseProvider, method_name, None)
            if implementation is not None and implementation is not base_implementation:
                operations.add(operation)
        capability_requirements = {}
        if declared_generic_operations and not generic_dispatch_implemented:
            warnings.append("adapter_operations were declared but execute_operation is not implemented")
        for operation, capability in self.operation_capability_requirements.items():
            if (not isinstance(operation, str) or not operation or len(operation) > 100
                    or (capability is not None and (
                        not isinstance(capability, str) or not capability or len(capability) > 100
                    ))):
                warnings.append("operation capability requirements contain an invalid entry")
                continue
            if operation not in operations:
                warnings.append(f"capability requirement references undeclared operation: {operation}")
                continue
            capability_requirements[operation] = capability
        return {
            "contract_version": "1",
            "protocol": self.provider_protocol,
            "operations": sorted(operations),
            "operation_capability_requirements": capability_requirements,
            "generic_operations": sorted(declared_generic_operations if generic_dispatch_implemented else ()),
            "managed_connection": self.uses_managed_connection is True,
            **feature_support,
            "contract_warnings": warnings,
        }

    def stream_generate(
        self, model: str, prompt: str, **kwargs: Any,
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield normalized `delta` events, followed by one `completed` event.

        Delta events use `{"type": "delta", "text": "..."}`. The terminal
        event can carry usage, finish_reason, provider_metadata, and cost_usd.
        """
        raise NotImplementedError(f"Provider {self.provider_name} does not support streaming.")

    async def cancel_execution(self, execution_id: str) -> bool:
        """Request provider-side cancellation; false means no cancellation occurred."""
        raise NotImplementedError(f"Provider {self.provider_name} does not support cancellation.")

    async def get_resource_report(self) -> dict[str, Any]:
        """Return provider-reported resource state without exposing credentials."""
        raise NotImplementedError(f"Provider {self.provider_name} does not report resources.")

    async def get_usage_report(self) -> dict[str, Any]:
        """Return provider-reported usage state where the protocol exposes it."""
        raise NotImplementedError(f"Provider {self.provider_name} does not report aggregate usage.")

    async def get_pricing_report(self) -> dict[str, Any]:
        """Return provider-reported pricing metadata where the protocol exposes it."""
        raise NotImplementedError(f"Provider {self.provider_name} does not report pricing.")

    async def get_rate_limit_report(self) -> dict[str, Any]:
        """Return provider limit state; admission adapters must report remaining_requests."""
        raise NotImplementedError(f"Provider {self.provider_name} does not report rate limits.")

    async def unload_model(self, model: str) -> dict[str, Any]:
        """Request provider-side unload without deleting the model from its inventory."""
        raise NotImplementedError(f"Provider {self.provider_name} does not support model unloading.")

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

    async def execute_operation(
        self, model: str, operation: str, input_payload: dict[str, Any], **kwargs: Any,
    ) -> dict[str, Any]:
        """Execute a provider-declared open-vocabulary JSON operation.

        Custom operations are available only when the adapter declares the
        operation in ``adapter_operations`` and overrides this method.
        """
        raise NotImplementedError(
            f"Provider {self.provider_name} does not implement generic operation dispatch."
        )

    def connection_configuration(self) -> dict[str, Any]:
        """Resolve this adapter's operator-managed endpoint and process credential."""
        if self.uses_managed_connection is not True:
            raise ValueError(f"Provider {self.provider_name} does not consume managed connection settings.")
        from app.database.provider_connection_repository import provider_connection_repository

        connection = provider_connection_repository.resolve(self.provider_name)
        if connection is None:
            raise ValueError(f"No active managed connection is configured for {self.provider_name}.")
        if connection["protocol"] != self.provider_protocol:
            raise ValueError(f"Managed connection protocol does not match provider adapter {self.provider_name}.")
        return connection

    def get_provider_info(self) -> dict[str, Any]:
        return {
            "provider": self.provider_name,
            "type": "ai_provider",
            "authentication_status": self.authentication_status(),
            "availability_scope": self.availability_scope(),
            "adapter_contract": self.adapter_contract(),
        }
