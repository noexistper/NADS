
from app.intelligence.model_registry import model_registry
from app.intelligence.model_allocator import model_allocator

from app.schemas.model import (
    ModelRecord,
    ProviderType,
    ModelStatus,
    ModelCapabilities,
    ModelMetadata
)


# Register a test model.
test_model = ModelRecord(
    model_id="test:vision-model",
    name="Test Vision Model",
    provider="test",
    provider_type=ProviderType.LOCAL,
    status=ModelStatus.AVAILABLE,

    capabilities=ModelCapabilities(
        vision=True,
        tools=True
    ),

    metadata=ModelMetadata(
        context_length=8192,
        parameter_size="7B",
        architecture="transformer"
    )
)

model_registry.register(test_model)


print("\nNADS MODEL ALLOCATOR TEST")
print("-------------------------")


# TEST 1: Allocate a vision model.
print("\nTEST 1: Vision allocation")

result = model_allocator.allocate(
    required_capabilities=["vision"]
)

print("Status:", result["status"])
print(
    "Selected:",
    result["selected_model"]["model_name"]
    if result["selected_model"] else None
)

assert result["status"] == "allocated"
assert result["selected_model"]["model_id"] == "test:vision-model"


# TEST 2: Reject unsupported requirements.
print("\nTEST 2: Unsupported capability")

result = model_allocator.allocate(
    required_capabilities=["audio"]
)

print("Status:", result["status"])

assert result["status"] == "no_suitable_model"


# TEST 3: Provider filtering.
print("\nTEST 3: Provider filtering")

result = model_allocator.allocate(
    required_capabilities=["vision"],
    provider_type="cloud"
)

print("Status:", result["status"])

assert result["status"] == "no_suitable_model"


# TEST 4: Context length filtering.
print("\nTEST 4: Context length filtering")

result = model_allocator.allocate(
    required_capabilities=["vision"],
    min_context_length=32000
)

print("Status:", result["status"])

assert result["status"] == "no_suitable_model"


print("\nALL ALLOCATOR TESTS PASSED")
