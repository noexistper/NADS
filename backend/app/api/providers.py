
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.database.model_change_repository import model_change_repository
from app.providers import provider_manager
from app.security.api_key import require_api_key, require_operator


router = APIRouter(
    prefix="/api/v1/providers",
    tags=["Provider Management"],
    dependencies=[Depends(require_api_key)],
)


class ModelUnloadRequest(BaseModel):
    model_id: str = Field(min_length=1, max_length=512)


@router.get("/")
async def list_providers():

    providers = provider_manager.list_providers()

    return {
        "provider_count": len(providers),
        "providers": providers
    }


@router.get("/status")
async def provider_status():

    results = await provider_manager.check_all_providers()

    return {
        "provider_count": len(results),
        "available_count": sum(
            item["available"] for item in results
        ),
        "providers": results
    }


@router.get("/discover")
async def discover_provider_models():

    return await provider_manager.discover_all()


@router.get("/{provider_name}/status")
async def individual_provider_status(provider_name: str):

    provider = provider_manager.get_provider(provider_name)

    if provider is None:
        raise HTTPException(
            status_code=404,
            detail=f"Provider not registered: {provider_name}"
        )

    return await provider_manager.check_provider(provider_name)


@router.get("/{provider_name}/models")
async def discover_individual_provider(provider_name: str):

    if provider_manager.get_provider(provider_name) is None:
        raise HTTPException(
            status_code=404,
            detail=f"Provider not registered: {provider_name}"
        )

    return await provider_manager.discover_from_provider(
        provider_name
    )


@router.get("/{provider_name}/reports/{report_type}", dependencies=[Depends(require_operator)])
async def provider_report(provider_name: str, report_type: Literal["resources", "usage", "pricing", "rate_limits"]):
    try:
        return await provider_manager.provider_report(provider_name, report_type)
    except ValueError as error:
        if "not registered" in str(error):
            raise HTTPException(status_code=404, detail=str(error)) from error
        raise HTTPException(status_code=502, detail="Provider report could not be collected.") from None


@router.post("/{provider_name}/models/unload", dependencies=[Depends(require_operator)])
async def unload_provider_model(provider_name: str, request: ModelUnloadRequest):
    try:
        result = await provider_manager.unload_model(provider_name, request.model_id)
    except ValueError as error:
        if "not registered" in str(error):
            raise HTTPException(status_code=404, detail=str(error)) from error
        if "does not support" in str(error):
            raise HTTPException(status_code=409, detail=str(error)) from error
        if "active execution" in str(error) or "already in progress" in str(error):
            raise HTTPException(status_code=409, detail=str(error)) from error
        raise HTTPException(status_code=502, detail="Provider model unload failed.") from None
    if result.get("result", {}).get("state") == "unloaded":
        model_change_repository.save_many([{
            "model_id": request.model_id,
            "provider": provider_name,
            "change_type": "model_unloaded",
            "previous_value": "resident",
            "new_value": "unloaded",
            "description": "Operator requested model unload from runtime memory; inventory remains unchanged.",
        }])
    return result
