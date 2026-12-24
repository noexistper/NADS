
from fastapi import APIRouter, Depends, HTTPException

from app.intelligence.model_registry import model_registry
from app.intelligence.model_evaluator import model_evaluator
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

    evaluations = [
        model_evaluator.evaluate(model)
        for model in models
    ]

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

    return model_evaluator.evaluate(model)
