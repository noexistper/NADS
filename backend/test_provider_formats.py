
from app.intelligence.model_normalizer import model_normalizer
from app.schemas.model import ProviderType

def run_tests():

    print("\nNADS PROVIDER FORMAT TEST")
    print("-------------------------")

    # Simulated Ollama response.
    ollama_item = {
        "model_id": "ollama:qwen3.5:9b",
        "name": "qwen3.5:9b",
        "provider": "ollama",
        "status": "available",
        "capabilities": [
            "vision",
            "tools",
            "thinking"
        ],
        "parameter_size": "9.0B",
        "quantization": "Q4_K_M",
        "context_length": 262144,
    }

    ollama_model = model_normalizer.normalize(
        ollama_item,
        "ollama",
        ProviderType.LOCAL,
    )

    assert ollama_model.model_id == "ollama:qwen3.5:9b"
    assert ollama_model.capabilities.vision
    assert ollama_model.capabilities.tools
    assert ollama_model.capabilities.thinking
    assert ollama_model.status.value == "available"

    print("PASS: Ollama format recognised.")

    # Simulated OpenAI response.
    openai_item = {
        "model_id": "openai:gpt-5.3-codex",
        "name": "gpt-5.3-codex",
        "provider": "openai",
        "owned_by": "openai",
    }

    openai_model = model_normalizer.normalize(
        openai_item,
        "openai",
        ProviderType.CLOUD,
    )

    assert openai_model.model_id == "openai:gpt-5.3-codex"
    assert openai_model.status.value == "discovered"
    assert openai_model.provider_metadata["owned_by"] == "openai"

    # No capability should be assumed from its name.
    assert not openai_model.capabilities.coding

    print("PASS: OpenAI format recognised.")
    print("PASS: Unknown OpenAI capabilities remain unconfirmed.")

    # Simulated Hugging Face task metadata.
    hf_item = {
        "id": "example/new-image-model",
        "name": "New Image Model",
        "tasks": ["text-to-image"],
        "downloads": 1000,
        "license": "apache-2.0",
    }

    hf_model = model_normalizer.normalize(
        hf_item,
        "huggingface",
        ProviderType.HUGGINGFACE,
    )

    assert hf_model.capabilities.image_generation
    assert hf_model.capability_evidence["image_generation"] == "declared"
    assert hf_model.provider_metadata["downloads"] == 1000
    assert hf_model.metadata.licence == "apache-2.0"

    print("PASS: Hugging Face format recognised.")

    print("\nALL PROVIDER FORMAT TESTS PASSED")

if __name__ == "__main__":
    run_tests()