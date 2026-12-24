
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.intelligence.model_allocator import model_allocator
from app.security.api_key import require_api_key


router = APIRouter(
    prefix="/api/v1/allocator",
    tags=["Model Allocation"],
    dependencies=[Depends(require_api_key)],
)


class AllocationRequest(BaseModel):
    required_capabilities: list[str] = Field(
        default_factory=list
    )

    provider_type: str | None = None

    min_context_length: int | None = Field(
        default=None,
        ge=1
    )


@router.post("/allocate")
async def allocate_model(request: AllocationRequest):

    result = model_allocator.allocate(
        required_capabilities=request.required_capabilities,
        provider_type=request.provider_type,
        min_context_length=request.min_context_length
    )

    return result
