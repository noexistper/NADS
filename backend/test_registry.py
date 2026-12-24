
from app.schemas.model import (
    ModelRecord,
    ModelCapabilities,
    ModelMetadata,
    ProviderType,
    ModelStatus
)

from app.intelligence.model_registry import model_registry


qwen = ModelRecord(
    model_id="ollama:qwen3.5:9b",
    name="Qwen 3.5 9B",
    provider="ollama",
    provider_type=ProviderType.LOCAL,
    status=ModelStatus.AVAILABLE,
    capabilities=ModelCapabilities(
        reasoning=True,
        coding=True,
        vision=True,
        tools=True,
        thinking=True
    ),
    metadata=ModelMetadata(
        context_length=262144,
        parameter_size="9B",
        quantization="Q4_K_M",
        architecture="qwen35"
    ),
    tags=["local", "general-purpose"]
)

model_registry.register(qwen)

print("NADS MODEL REGISTRY TEST")
print("------------------------")
print("Total models:", model_registry.count())
print("Model:", model_registry.get("ollama:qwen3.5:9b").name)
print("Provider:", model_registry.get("ollama:qwen3.5:9b").provider)
print("Capabilities:", model_registry.get("ollama:qwen3.5:9b").capabilities)
