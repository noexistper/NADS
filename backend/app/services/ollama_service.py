
import httpx
from typing import Any

OLLAMA_BASE_URL = "http://localhost:11434"


async def discover_models() -> dict[str, Any]:
    """Discover locally installed models through the Ollama API."""

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(
                f"{OLLAMA_BASE_URL}/api/tags"
            )
            response.raise_for_status()

            data = response.json()

        models = []

        for model in data.get("models", []):
            details = model.get("details", {})

            models.append({
                "name": model.get("name"),
                "size_bytes": model.get("size"),
                "family": details.get("family"),
                "parameter_size": details.get("parameter_size"),
                "quantization": details.get("quantization_level"),
                "context_length": details.get("context_length"),
                "embedding_length": details.get("embedding_length"),
                "capabilities": model.get("capabilities", []),
                "provider": "ollama",
                "status": "available"
            })

        return {
            "connected": True,
            "provider": "ollama",
            "model_count": len(models),
            "models": models
        }

    except httpx.HTTPError as error:
        return {
            "connected": False,
            "provider": "ollama",
            "model_count": 0,
            "models": [],
            "error": str(error)
        }
