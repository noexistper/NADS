
import re
from datetime import datetime, timezone
from typing import Any

from app.schemas.model import (
    ModelRecord,
    ModelCapabilities,
    ModelMetadata,
    ProviderType,
    ModelStatus,
)

class UniversalModelNormalizer:

    CAPABILITY_ALIASES = {
        "reasoning": ["reasoning"],
        "coding": ["coding", "code_generation"],
        "vision": ["vision", "image_input"],
        "audio": ["audio", "speech"],
        "tools": ["tools", "tool_calling", "function_calling"],
        "thinking": ["thinking"],
        "embeddings": ["embeddings", "embedding"],
        "image_generation": ["image_generation"],
        "video_generation": ["video_generation"],
    }

    TASK_MAPPING = {
        "text-to-image": "image_generation",
        "text-to-video": "video_generation",
        "text_to_video": "video_generation",
        "video-generation": "video_generation",
        "image-to-text": "vision",
        "image-text-to-text": "vision",
        "automatic-speech-recognition": "audio",
        "text-to-speech": "audio",
        "feature-extraction": "embeddings",
    }

    def register_capability(self, capability: str, *aliases: str) -> None:
        """Extend provider metadata normalization without editing core maps."""
        name = capability.strip().lower().replace("-", "_")
        if not re.fullmatch(r"[a-z][a-z0-9_.]{0,79}", name):
            raise ValueError("Capability names must contain 1 to 80 safe characters.")
        normalized = [name]
        normalized.extend(
            alias.strip().lower().replace("-", "_")
            for alias in aliases
            if alias.strip()
        )
        self.CAPABILITY_ALIASES[name] = list(dict.fromkeys(normalized))

    def register_task_mapping(self, task: str, capability: str) -> None:
        task_name = task.strip().lower()
        capability_name = capability.strip().lower().replace("-", "_")
        if not task_name or len(task_name) > 120:
            raise ValueError("Task names must contain 1 to 120 characters.")
        if not re.fullmatch(r"[a-z][a-z0-9_.]{0,79}", capability_name):
            raise ValueError("Capability names must contain 1 to 80 safe characters.")
        self.TASK_MAPPING[task_name] = capability_name

    def _extract_capabilities(
        self,
        metadata: dict[str, Any],
    ) -> tuple[ModelCapabilities, dict[str, str]]:

        capabilities = ModelCapabilities()
        evidence = {}

        declared = metadata.get("capabilities", {})
        known_aliases = {
            alias.replace("-", "_")
            for aliases in self.CAPABILITY_ALIASES.values()
            for alias in aliases
        }

        def add_dynamic(name: Any, value: Any = True) -> None:
            key = str(name).strip().lower().replace("-", "_")
            if key in known_aliases or not re.fullmatch(r"[a-z][a-z0-9_.]{0,79}", key):
                return
            if isinstance(value, bool):
                setattr(capabilities, key, value)
                if value:
                    evidence[key] = "declared"

        # Structured capability metadata.
        if isinstance(declared, dict):
            normalized_declared = {
                str(key).strip().lower().replace("-", "_"): value
                for key, value in declared.items()
            }

            for capability, aliases in self.CAPABILITY_ALIASES.items():

                for alias in aliases:

                    if normalized_declared.get(alias) is True:
                        setattr(capabilities, capability, True)
                        evidence[capability] = "declared"
                        break

            for capability, value in declared.items():
                add_dynamic(capability, value)

        # List-based provider capabilities, such as Ollama.
        elif isinstance(declared, list):

            for value in declared:

                value = str(value).lower().replace("-", "_")

                for capability, aliases in self.CAPABILITY_ALIASES.items():

                    normalized_aliases = [
                        alias.replace("-", "_")
                        for alias in aliases
                    ]

                    if value in normalized_aliases:
                        setattr(capabilities, capability, True)
                        evidence[capability] = "declared"

                add_dynamic(value)

        # Provider task metadata, such as Hugging Face tasks.
        tasks = metadata.get("tasks", [])

        if isinstance(tasks, list):

            for task in tasks:

                capability = self.TASK_MAPPING.get(
                    str(task).lower()
                )

                if capability and not capabilities.model_dump().get(capability, False):
                    setattr(capabilities, capability, True)
                    evidence[capability] = "declared"
                elif capability is None:
                    add_dynamic(task)

        return capabilities, evidence

    def normalize(
        self,
        item: dict[str, Any],
        provider: str,
        provider_type: ProviderType | str,
    ) -> ModelRecord:

        if not isinstance(item, dict):
            raise TypeError("Model metadata must be a dictionary.")

        raw_id = item.get("model_id") or item.get("id")

        if not raw_id:
            raise ValueError(
                "Model metadata must contain model_id or id."
            )

        raw_id = str(raw_id)

        # Avoid duplicate provider prefixes.
        model_id = (
            raw_id
            if raw_id.startswith(f"{provider}:")
            else f"{provider}:{raw_id}"
        )

        name = item.get("name") or raw_id

        capabilities, evidence = self._extract_capabilities(item)

        metadata = ModelMetadata(
            context_length=item.get("context_length"),
            parameter_size=item.get("parameter_size"),
            quantization=item.get("quantization"),
            architecture=item.get("architecture"),
            licence=item.get("licence") or item.get("license"),
            input_formats=item.get("input_formats") or [],
            output_formats=item.get("output_formats") or [],
            input_contracts=item.get("input_contracts") or [],
            output_contracts=item.get("output_contracts") or [],
        )

        reserved_fields = {
            "model_id",
            "id",
            "name",
            "provider",
            "provider_type",
            "status",
            "capabilities",
            "context_length",
            "parameter_size",
            "quantization",
            "architecture",
            "licence",
            "license",
            "input_formats",
            "output_formats",
            "input_contracts",
            "output_contracts",
            "api_endpoint",
            "cost_per_million_input_tokens",
            "cost_per_million_output_tokens",
            "tags",
            "tasks",
        }

        provider_metadata = {
            key: value
            for key, value in item.items()
            if key not in reserved_fields
        }

        # Preserve the original list of provider capabilities.
        if isinstance(item.get("capabilities"), list):
            provider_metadata["provider_capabilities"] = (
                item["capabilities"]
            )

        # Local provider discovery can confirm that a model
        # is present and available through that provider.
        # Cloud model discovery alone does not prove access.
        status = ModelStatus.DISCOVERED

        if provider_type == ProviderType.LOCAL:
            raw_status = item.get("status", "discovered")

            try:
                status = ModelStatus(raw_status)
            except ValueError:
                status = ModelStatus.DISCOVERED

        return ModelRecord(
            model_id=model_id,
            name=str(name),
            provider=provider,
            provider_type=(
                provider_type.value
                if isinstance(provider_type, ProviderType)
                else str(provider_type)
            ),
            status=status,
            capabilities=capabilities,
            metadata=metadata,
            provider_metadata=provider_metadata,
            capability_evidence=evidence,
            capability_evidence_details={
                name: {"source": "provider_discovery", "observed_at": datetime.now(timezone.utc)}
                for name in evidence
            },
            api_endpoint=item.get("api_endpoint"),
            cost_per_million_input_tokens=item.get(
                "cost_per_million_input_tokens"
            ),
            cost_per_million_output_tokens=item.get(
                "cost_per_million_output_tokens"
            ),
            tags=item.get("tags") or [],
        )

model_normalizer = UniversalModelNormalizer()
