
from app.intelligence.model_evaluator import model_evaluator
from app.schemas.model import (
    ModelRecord,
    ProviderType,
    ModelStatus,
    ModelCapabilities,
    ModelMetadata
)

test_model = ModelRecord(
    model_id="test:diffusion",
    name="Latent Space Language Diffusion Model",
    provider="huggingface",
    provider_type=ProviderType.HUGGINGFACE,
    status=ModelStatus.DISCOVERED,
    capabilities=ModelCapabilities(),
    metadata=ModelMetadata(
        architecture="transformer",
        licence="MIT"
    ),
    tags=[
        "bidirectional-transformer",
        "non-autoregressive",
        "masked-diffusion",
        "text-generation",
        "parallel-decoding",
        "safetensors"
    ]
)

result = model_evaluator.evaluate(test_model)

print("\nNADS EVIDENCE-BASED EVALUATOR TEST")
print("---------------------------------")

print("Model:", result["model_name"])
print("Runtime:", result["runtime"])
print("Scores:", result["scores"])

print(
    "Inferred capabilities:",
    result["inferred_capabilities"]
)

print(
    "Unknown capabilities:",
    result["unknown_capabilities"]
)

print(
    "Coding evidence:",
    result["capability_evidence"]["coding"]
)

print(
    "Assessment:",
    result["assessment"]
)

# The model must not be classified as a coding model
# based only on generic diffusion or decoding tags.
assert "coding" not in result["inferred_capabilities"]

assert (
    result["capability_evidence"]["coding"]["status"]
    == "unknown"
)

print("\nALL TESTS PASSED")