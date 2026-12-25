
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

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

    benchmark_category: str | None = Field(default=None, min_length=1, max_length=100)

    @field_validator("benchmark_category")
    @classmethod
    def validate_benchmark_category(cls, value):
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Benchmark category must not be blank.")
        return normalized


@router.post("/allocate")
async def allocate_model(request: AllocationRequest):

    result = model_allocator.allocate(
        required_capabilities=request.required_capabilities,
        provider_type=request.provider_type,
        min_context_length=request.min_context_length,
        benchmark_category=request.benchmark_category,
    )

    return result
