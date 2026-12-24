
from fastapi import APIRouter, Depends, HTTPException, Query

from app.database.model_change_repository import (
    model_change_repository,
)

from app.intelligence.change_classifier import (
    model_change_classifier,
)
from app.security.api_key import require_api_key


router = APIRouter(
    prefix="/api/v1/change-history",
    tags=["Model Change History"],
    dependencies=[Depends(require_api_key)],
)


def enrich_event(event: dict) -> dict:

    classification = model_change_classifier.classify(event)

    return {
        **event,
        "importance": classification["importance"],
        "importance_score": classification["importance_score"],
        "reason": classification["reason"],
        "affected_attributes": classification["affected_attributes"],
    }


@router.get("/")
def list_change_history(
    model_id: str | None = None,
    provider: str | None = None,
    change_type: str | None = None,
    importance: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):

    valid_importance = {
        "critical",
        "high",
        "medium",
        "low",
        "informational",
    }

    if importance and importance not in valid_importance:
        raise HTTPException(
            status_code=400,
            detail="Invalid importance level.",
        )

    events = model_change_repository.list_all(
        model_id=model_id,
        provider=provider,
        change_type=change_type,
        limit=limit,
        offset=offset,
    )

    classified_events = [
        enrich_event(event)
        for event in events
    ]

    if importance:
        classified_events = [
            event
            for event in classified_events
            if event["importance"] == importance
        ]

    return {
        "total_returned": len(classified_events),
        "events": classified_events,
    }


@router.get("/stats")
def change_history_stats():

    events = model_change_repository.list_all(limit=500)

    classified_events = [
        enrich_event(event)
        for event in events
    ]

    importance_counts = {
        level: sum(
            1
            for event in classified_events
            if event["importance"] == level
        )
        for level in model_change_classifier.IMPORTANCE_LEVELS
    }

    return {
        "total_events": model_change_repository.count(),
        "new_models": model_change_repository.count(
            change_type="new_model"
        ),
        "updated_models": model_change_repository.count(
            change_type="updated_model"
        ),
        "removed_models": model_change_repository.count(
            change_type="removed_model"
        ),
        "importance_distribution_latest_500": importance_counts,
    }


@router.get("/{event_id}")
def get_change_event(event_id: int):

    event = model_change_repository.get(event_id)

    if not event:
        raise HTTPException(
            status_code=404,
            detail="Change event not found.",
        )

    return enrich_event(event)
