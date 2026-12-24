
from fastapi import APIRouter, Depends, HTTPException, Query

from app.providers.ollama import OllamaProvider
from app.database.model_repository import model_repository
from app.intelligence.model_registry import model_registry
from app.schemas.model import (
    CustomModelRegistration,
    ModelRecord,
    ModelMetadata,
    ModelStatus,
    ProviderType,
)
from app.security.api_key import require_api_key, require_operator


router = APIRouter(
    prefix="/api/v1/models",
    tags=["Model Intelligence"],
    dependencies=[Depends(require_api_key)],
)


# Existing live Ollama endpoint.
@router.get("/local")
async def get_local_models():

    provider = OllamaProvider()

    available = await provider.is_available()

    if not available:
        return {
            "connected": False,
            "provider": "ollama",
            "model_count": 0,
            "models": []
        }

    models = await provider.discover_models()

    return {
        "connected": True,
        "provider": "ollama",
        "model_count": len(models),
        "models": models
    }


# Inventory statistics.
# Specific routes must be registered before the catch-all model route.
@router.get("/stats/overview")
async def get_model_statistics():

    models = model_repository.list_all(limit=1000)

    providers = {}

    for model in models:
        provider = model["provider"]

        providers[provider] = providers.get(provider, 0) + 1

    return {
        "total_models": model_repository.count(),
        "providers": providers
    }


# Persistent model inventory.
@router.get("/")
async def get_all_models(
    provider: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
):

    models = model_repository.list_all(
        provider=provider,
        limit=limit
    )

    return {
        "total": len(models),
        "provider_filter": provider,
        "models": models
    }


@router.post("/custom", dependencies=[Depends(require_operator)])
async def register_custom_model(request: CustomModelRegistration):
    model_id = (
        request.model_id
        if request.model_id.startswith("custom:")
        else f"custom:{request.model_id}"
    )
    existing = model_repository.get(model_id)
    if existing and existing.get("provider") != "custom":
        raise HTTPException(
            status_code=409,
            detail="That model ID is already registered by another provider.",
        )

    model = ModelRecord(
        model_id=model_id,
        name=request.name,
        provider="custom",
        provider_type=ProviderType.CUSTOM,
        status=ModelStatus.DISCOVERED,
        capabilities=request.capabilities,
        capability_evidence={
            name: "declared"
            for name, enabled in request.capabilities.model_dump().items()
            if enabled is True
        },
        metadata=ModelMetadata(
            input_formats=request.input_formats,
            output_formats=request.output_formats,
        ),
        api_endpoint=request.api_endpoint,
        tags=["custom", "chat-completions"],
    )
    model_repository.save_many([model])
    model_registry.register(model)

    return model.model_dump(mode="json")


# Individual model lookup.
# Keep this catch-all route LAST.
@router.get("/{model_id:path}")
async def get_model(model_id: str):

    model = model_repository.get(model_id)

    if model is None:
        raise HTTPException(
            status_code=404,
            detail=f"Model not found: {model_id}"
        )

    return model
