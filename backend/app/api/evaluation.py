
from fastapi import APIRouter, Depends, HTTPException
from fastapi import Query

from app.intelligence.model_registry import model_registry
from app.intelligence.model_evaluator import model_evaluator
from app.database.model_evaluation_repository import model_evaluation_repository
from app.database.benchmark_repository import benchmark_repository
from app.security.api_key import get_current_principal_id
from app.security.api_key import require_api_key

router = APIRouter(
    prefix="/api/v1/evaluation",
    tags=["Model Intelligence"],
    dependencies=[Depends(require_api_key)],
)


@router.get("/models")
async def evaluate_all_models():

    models = model_registry.list_all()

    if not models:
        return {
            "model_count": 0,
            "evaluations": []
        }

    evaluations = []
    for model in models:
        measured = benchmark_repository.execution_evidence(
            model.model_id, owner_id=get_current_principal_id(),
        )
        result = model_evaluator.evaluate(model, execution_evidence=measured)
        event = model_evaluation_repository.record(model.model_id, result)
        evaluations.append({**result, "history": event})

    return {
        "model_count": len(evaluations),
        "evaluations": evaluations
    }


@router.get("/models/{model_id:path}")
async def evaluate_single_model(model_id: str):

    model = model_registry.get(model_id)

    if model is None:
        raise HTTPException(
            status_code=404,
            detail=f"Model not found: {model_id}"
        )

    measured = benchmark_repository.execution_evidence(
        model.model_id, owner_id=get_current_principal_id(),
    )
    result = model_evaluator.evaluate(model, execution_evidence=measured)
    result["history"] = model_evaluation_repository.record(model.model_id, result)
    return result


@router.get("/history")
async def get_model_evaluation_history(
    model_id: str = Query(min_length=1, max_length=512),
    limit: int = Query(default=50, ge=1, le=200),
    before_id: int | None = Query(default=None, ge=1),
):
    if model_registry.get(model_id) is None:
        raise HTTPException(status_code=404, detail=f"Model not found: {model_id}")
    events = model_evaluation_repository.list_for_model(model_id, limit, before_id)
    return {"model_id": model_id, "count": len(events), "evaluations": events}
