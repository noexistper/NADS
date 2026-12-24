
import httpx
from typing import Any

HF_API = "https://huggingface.co/api/models"


async def search_huggingface(
    query: str = "",
    limit: int = 10,
    task: str | None = None
) -> list[dict[str, Any]]:

    params = {
        "search": query,
        "limit": min(max(limit, 1), 50),
        "sort": "downloads",
        "direction": "-1"
    }

    if task:
        params["pipeline_tag"] = task

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(HF_API, params=params)
        response.raise_for_status()
        results = response.json()

    models = []

    for item in results:
        card = item.get("cardData") or {}

        models.append({
            "model_id": f"huggingface:{item.get('modelId') or item.get('id')}",
            "name": item.get("modelId") or item.get("id"),
            "provider": "huggingface",
            "provider_type": "huggingface",
            "status": "discovered",
            "task": item.get("pipeline_tag"),
            "library": item.get("library_name"),
            "downloads": item.get("downloads", 0),
            "likes": item.get("likes", 0),
            "license": card.get("license"),
            "tags": item.get("tags", []),
            "url": (
                "https://huggingface.co/"
                + (item.get("modelId") or item.get("id", ""))
            )
        })

    return models
