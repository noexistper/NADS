
from fastapi import APIRouter, Depends, Query, HTTPException

from app.discovery.discovery_service import (
    discover_all,
    sync_discovered_models
)

from app.intelligence.model_registry import model_registry
from app.security.api_key import require_api_key, require_operator

router = APIRouter(
    prefix="/api/v1/discovery",
    tags=["AI Discovery"],
    dependencies=[Depends(require_api_key)],
)


@router.get("/all")
async def discover(
    query: str = Query(default="AI", min_length=1, max_length=100),
    limit: int = Query(default=10, ge=1, le=30)
):
    return await discover_all(query, limit)


@router.post("/sync", dependencies=[Depends(require_operator)])
async def sync_models(
    query: str = Query(default="AI", min_length=1, max_length=100),
    limit: int = Query(default=10, ge=1, le=30)
):
    try:
        return await sync_discovered_models(query, limit)

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=str(error)
        )


@router.get("/registry")
async def get_registry():
    models = model_registry.list_all()

    return {
        "model_count": len(models),
        "models": [
            model.model_dump(mode="json")
            for model in models
        ]
    }
