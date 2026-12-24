import math
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.benchmarking.benchmark_engine import BenchmarkEngine
from app.benchmarking.benchmark_tasks import BENCHMARK_TASKS
from app.workspaces.artifact_dispatch import SPEECH_FORMATS, VIDEO_FORMATS
from app.database.benchmark_repository import benchmark_repository
from app.database.benchmark_definition_repository import benchmark_definition_repository
from app.providers import provider_manager
from app.providers.provider_manager import ProviderExecutionNotAuthorized
from app.security.api_key import get_current_principal_id, require_api_key, require_operator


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


class BenchmarkDefinitionRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=1000)
    capability: str | None = Field(default=None, min_length=1, max_length=80)
    operation: str | None = None
    output_format: str | None = None
    voice: str | None = Field(default=None, min_length=1, max_length=128)
    prompts: list[dict] = Field(min_length=1, max_length=50)


def _validate_definition(category: str, body: BenchmarkDefinitionRequest) -> dict:
    if not re.fullmatch(r"[a-z][a-z0-9_.-]{0,119}", category) or category in BENCHMARK_TASKS or category == "all":
        raise HTTPException(status_code=400, detail="Use a new bounded lowercase category identifier.")
    if body.capability and not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,80}", body.capability):
        raise HTTPException(status_code=400, detail="Capability identifier is invalid.")
    media = {}
    if body.operation is not None:
        formats = {"image_input": {"text/plain"}, "audio_transcription": {"text/plain"},
                   "speech_generation": set(SPEECH_FORMATS), "video_generation": VIDEO_FORMATS}
        if body.output_format not in formats.get(body.operation, set()):
            raise HTTPException(400, "Select a supported operation and output format.")
        if (body.operation == "speech_generation") != bool(body.voice and body.voice.strip()):
            raise HTTPException(400, "Supply a voice for speech generation only.")
        if len(body.prompts) > 8:
            raise HTTPException(400, "A media benchmark supports at most eight cases.")
        media = {"operation": body.operation, "output_format": body.output_format, "voice": body.voice}
    elif body.output_format or body.voice:
        raise HTTPException(400, "A media operation is required.")
    prompts = []
    for index, raw in enumerate(body.prompts):
        if not isinstance(raw, dict):
            raise HTTPException(status_code=400, detail="Each benchmark case must be an object.")
        prompt = raw.get("prompt")
        method = raw.get("evaluation_method")
        weight = raw.get("weight", 1.0)
        if not isinstance(prompt, str) or not 1 <= len(prompt) <= 10_000:
            raise HTTPException(status_code=400, detail="Benchmark prompts must contain 1 to 10,000 characters.")
        if not isinstance(method, str) or method not in {
            "exact_numeric", "rubric", "code_contract", "latency_slo", "token_budget", "cost_ceiling", "media_contract",
        }:
            raise HTTPException(status_code=400, detail="Unsupported deterministic scoring method.")
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight) or not 0 < weight <= 100:
            raise HTTPException(status_code=400, detail="Case weights must be finite and between 0 and 100.")
        if method == "rubric" and (not isinstance(raw.get("rubric"), list) or not 1 <= len(raw["rubric"]) <= 50):
            raise HTTPException(status_code=400, detail="Rubric cases require 1 to 50 criteria.")
        if method == "rubric" and any(
            not isinstance(item, dict) or not isinstance(item.get("any_of"), list)
            or not item["any_of"] or len(item["any_of"]) > 20
            or any(not isinstance(phrase, str) or not phrase.strip() or len(phrase) > 300 for phrase in item["any_of"])
            for item in raw["rubric"]
        ):
            raise HTTPException(status_code=400, detail="Each rubric criterion needs 1 to 20 bounded text alternatives.")
        if method == "code_contract" and not all(isinstance(raw.get(key), str) and raw[key].isidentifier() for key in ("function_name", "argument_name")):
            raise HTTPException(status_code=400, detail="Code contracts require valid function and argument identifiers.")
        if method == "exact_numeric" and not isinstance(raw.get("expected_answer"), (str, int, float)):
            raise HTTPException(status_code=400, detail="Numeric cases require a reference answer.")
        if method == "latency_slo" and (
            isinstance(raw.get("maximum_execution_time_ms"), bool)
            or not isinstance(raw.get("maximum_execution_time_ms"), (int, float))
            or not math.isfinite(raw["maximum_execution_time_ms"])
            or not 1 <= raw["maximum_execution_time_ms"] <= 3_600_000
        ):
            raise HTTPException(status_code=400, detail="Latency SLO requires a finite maximum from 1 to 3,600,000 ms.")
        if method == "token_budget" and (
            not any(key in raw for key in ("maximum_input_tokens", "maximum_output_tokens"))
            or any(key in raw and (isinstance(raw[key], bool) or not isinstance(raw[key], int) or not 0 <= raw[key] <= 10_000_000)
                   for key in ("maximum_input_tokens", "maximum_output_tokens"))
        ):
            raise HTTPException(status_code=400, detail="Token budget requires at least one non-negative bounded token ceiling.")
        if method == "cost_ceiling" and (
            isinstance(raw.get("maximum_cost"), bool) or not isinstance(raw.get("maximum_cost"), (int, float))
            or not math.isfinite(raw["maximum_cost"]) or not 0 <= raw["maximum_cost"] <= 1_000_000
        ):
            raise HTTPException(status_code=400, detail="Cost ceiling requires a finite non-negative maximum.")
        case = {
            "id": str(raw.get("id") or f"{category}_{index + 1}")[:120],
            "prompt": prompt,
            "evaluation_method": method,
            "weight": float(weight),
        }
        if any(item["id"] == case["id"] for item in prompts):
            raise HTTPException(400, "Benchmark case identifiers must be unique.")
        if body.operation in {"speech_generation", "video_generation"} and method not in {
            "latency_slo", "token_budget", "cost_ceiling", "media_contract",
        }:
            raise HTTPException(400, "Generated binary media requires a media or execution metric.")
        if method == "media_contract":
            low, high = raw.get("min_bytes", 1), raw.get("max_bytes", 10_000_000)
            if (body.operation not in {"speech_generation", "video_generation"}
                    or type(low) is not int or type(high) is not int or not 1 <= low <= high <= 10_000_000):
                raise HTTPException(400, "Invalid media contract bounds or operation.")
            case.update(min_bytes=low, max_bytes=high, output_format=body.output_format)
            if "expected_sha256" in raw:
                if not re.fullmatch(r"[0-9a-f]{64}", str(raw["expected_sha256"])):
                    raise HTTPException(400, "Invalid reference digest.")
                case["expected_sha256"] = raw["expected_sha256"]
        elif method == "exact_numeric":
            expected = raw["expected_answer"]
            if isinstance(expected, float) and not math.isfinite(expected):
                raise HTTPException(status_code=400, detail="Reference answer must be finite.")
            case["expected_answer"] = expected
        elif method == "latency_slo":
            case["maximum_execution_time_ms"] = float(raw["maximum_execution_time_ms"])
        elif method == "token_budget":
            for key in ("maximum_input_tokens", "maximum_output_tokens"):
                if key in raw:
                    case[key] = raw[key]
        elif method == "cost_ceiling":
            case["maximum_cost"] = float(raw["maximum_cost"])
        elif method == "rubric":
            if any(
                not isinstance(item, dict) or not isinstance(item.get("any_of"), list)
                or not item["any_of"] or len(item["any_of"]) > 20
                or any(not isinstance(phrase, str) or not phrase.strip() or len(phrase) > 300 for phrase in item["any_of"])
                for item in raw["rubric"]
            ):
                raise HTTPException(status_code=400, detail="Each rubric criterion needs 1 to 20 bounded text alternatives.")
            case["rubric"] = [
                {"label": str(item.get("label") or f"criterion-{item_index + 1}")[:160],
                 "any_of": [phrase.strip() for phrase in item["any_of"]]}
                for item_index, item in enumerate(raw["rubric"])
            ]
        else:
            case["function_name"] = raw["function_name"]
            case["argument_name"] = raw["argument_name"]
        prompts.append(case)
    return {**media, "name": body.name, "description": body.description, "capability": body.capability, "prompts": prompts}


benchmark_engine = BenchmarkEngine(provider_manager, task_loader=benchmark_definition_repository.list_all)


@router.put("/definitions/{category}", dependencies=[Depends(require_operator)])
def upsert_benchmark_definition(category: str, request: BenchmarkDefinitionRequest, actor_role: str = Depends(require_operator)):
    definition = _validate_definition(category, request)
    return benchmark_definition_repository.upsert(category, definition, get_current_principal_id() or actor_role)


@router.get("/definitions")
def list_benchmark_definitions():
    definitions = benchmark_definition_repository.list_all()
    return {"built_in_categories": list(BENCHMARK_TASKS), "custom": definitions}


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
    category: str | None = Query(default=None, min_length=1, max_length=120),
    role: str = Depends(require_api_key),
):
    return {
        "requested_models": model_ids,
        "category": category,
        "comparison": benchmark_repository.compare(
            model_ids, category=category,
            owner_id=get_current_principal_id() if role != "admin" else None,
        ),
    }


@router.get("/")
def list_benchmarks(
    limit: int = Query(default=50, ge=1, le=500),
    provider: str | None = None,
    model_id: str | None = None,
    role: str = Depends(require_api_key),
):
    runs = benchmark_repository.list_all(
        limit=limit,
        provider=provider,
        model_id=model_id,
        owner_id=get_current_principal_id() if role != "admin" else None,
    )
    return {"count": len(runs), "benchmarks": runs}


@router.get("/trends")
def benchmark_trend(
    model_id: str = Query(min_length=1, max_length=512),
    category: str = Query(min_length=1, max_length=120),
    limit: int = Query(default=20, ge=1, le=100),
    role: str = Depends(require_api_key),
):
    trend = benchmark_repository.trend(
        model_id=model_id,
        category=category,
        limit=limit,
        owner_id=get_current_principal_id() if role != "admin" else None,
    )
    return {
        "model_id": model_id,
        "category": category,
        "count": len(trend),
        "trend": trend,
    }


@router.get("/{benchmark_id}")
def get_benchmark(benchmark_id: str, role: str = Depends(require_api_key)):
    run = benchmark_repository.get(benchmark_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Benchmark run not found.")
    owner_lookup = getattr(benchmark_repository, "owner_id", None)
    owner_id = owner_lookup(benchmark_id) if callable(owner_lookup) else None
    if owner_id is not None and role != "admin" and owner_id != get_current_principal_id():
        raise HTTPException(status_code=404, detail="Benchmark run not found.")
    return run
