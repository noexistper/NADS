from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.benchmarking.benchmark_engine import BenchmarkEngine
from app.database.benchmark_repository import benchmark_repository
from app.providers import provider_manager
from app.providers.provider_manager import ProviderExecutionNotAuthorized
from app.security.api_key import require_api_key, require_operator


router = APIRouter(
    prefix="/api/v1/benchmarks",
    tags=["Model Benchmarks"],
    dependencies=[Depends(require_api_key)],
)


class BenchmarkRunRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=100)
    model_id: str = Field(min_length=1, max_length=512)
    categories: list[str] | None = Field(default=None, max_length=20)
    paid_execution_authorized: bool = False
    budget_scope_id: str | None = Field(default=None, min_length=1, max_length=512)


benchmark_engine = BenchmarkEngine(provider_manager)


@router.post("/run", dependencies=[Depends(require_operator)])
async def run_benchmark(request: BenchmarkRunRequest):
    if provider_manager.get_provider(request.provider) is None:
        raise HTTPException(
            status_code=404,
            detail=f"Provider not registered: {request.provider}",
        )

    try:
        run = await benchmark_engine.run_benchmark(
            provider=request.provider,
            model_id=request.model_id,
            categories=request.categories,
            budget_scope_id=request.budget_scope_id,
            **({"paid_execution_authorized": True} if request.paid_execution_authorized else {}),
        )
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    return benchmark_repository.create(run)


@router.get("/compare")
def compare_benchmarks(
    model_ids: list[str] = Query(min_length=1, max_length=50),
    category: Literal["reasoning", "coding", "summarisation"] | None = None,
):
    return {
        "requested_models": model_ids,
        "category": category,
        "comparison": benchmark_repository.compare(model_ids, category=category),
    }


@router.get("/")
def list_benchmarks(
    limit: int = Query(default=50, ge=1, le=500),
    provider: str | None = None,
    model_id: str | None = None,
):
    runs = benchmark_repository.list_all(
        limit=limit,
        provider=provider,
        model_id=model_id,
    )
    return {"count": len(runs), "benchmarks": runs}


@router.get("/trends")
def benchmark_trend(
    model_id: str = Query(min_length=1, max_length=512),
    category: Literal["reasoning", "coding", "summarisation"] = Query(),
    limit: int = Query(default=20, ge=1, le=100),
):
    trend = benchmark_repository.trend(
        model_id=model_id,
        category=category,
        limit=limit,
    )
    return {
        "model_id": model_id,
        "category": category,
        "count": len(trend),
        "trend": trend,
    }


@router.get("/{benchmark_id}")
def get_benchmark(benchmark_id: str):
    run = benchmark_repository.get(benchmark_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Benchmark run not found.")
    return run
