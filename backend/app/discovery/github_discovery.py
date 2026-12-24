
import os
import httpx
from typing import Any

GITHUB_API = "https://api.github.com/search/repositories"


async def search_github(
    query: str = "artificial intelligence",
    limit: int = 10
) -> list[dict[str, Any]]:

    headers = {
        "Accept": "application/vnd.github+json"
    }

    token = os.getenv("GITHUB_TOKEN")

    if token:
        headers["Authorization"] = f"Bearer {token}"

    params = {
        "q": query,
        "sort": "stars",
        "order": "desc",
        "per_page": min(max(limit, 1), 30)
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            GITHUB_API,
            headers=headers,
            params=params
        )
        response.raise_for_status()
        data = response.json()

    repositories = []

    for repo in data.get("items", []):
        repositories.append({
            "repository_id": str(repo["id"]),
            "name": repo["full_name"],
            "description": repo.get("description"),
            "url": repo.get("html_url"),
            "stars": repo.get("stargazers_count", 0),
            "language": repo.get("language"),
            "license": (
                repo.get("license", {}).get("spdx_id")
                if repo.get("license") else None
            ),
            "updated_at": repo.get("updated_at"),
            "source": "github",
            "type": "repository"
        })

    return repositories
