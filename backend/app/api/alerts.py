
from fastapi import APIRouter, Depends, HTTPException, Query

from app.database.model_alert_repository import (
    model_alert_repository,
)
from app.security.api_key import require_api_key, require_operator


router = APIRouter(
    prefix="/api/v1/alerts",
    tags=["Model Alerts"],
    dependencies=[Depends(require_api_key)],
)


@router.get("/")
def list_alerts(
    importance: str | None = None,
    status: str | None = None,
    provider: str | None = None,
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

    valid_status = {
        "unread",
        "read",
        "acknowledged",
    }

    if importance and importance not in valid_importance:
        raise HTTPException(
            status_code=400,
            detail="Invalid importance level.",
        )

    if status and status not in valid_status:
        raise HTTPException(
            status_code=400,
            detail="Invalid alert status.",
        )

    alerts = model_alert_repository.list_all(
        importance=importance,
        status=status,
        provider=provider,
        limit=limit,
        offset=offset,
    )

    return {
        "total_returned": len(alerts),
        "alerts": alerts,
    }


@router.get("/stats")
def alert_statistics():

    return {
        "total_alerts": model_alert_repository.count(),
        "unread": model_alert_repository.count(
            status="unread"
        ),
        "read": model_alert_repository.count(
            status="read"
        ),
        "acknowledged": model_alert_repository.count(
            status="acknowledged"
        ),
        "critical": model_alert_repository.count(
            importance="critical"
        ),
        "high": model_alert_repository.count(
            importance="high"
        ),
        "medium": model_alert_repository.count(
            importance="medium"
        ),
    }


@router.get("/{alert_id}")
def get_alert(alert_id: int):

    alert = model_alert_repository.get(alert_id)

    if not alert:
        raise HTTPException(
            status_code=404,
            detail="Alert not found.",
        )

    return alert


@router.patch("/{alert_id}/status", dependencies=[Depends(require_operator)])
def update_alert_status(
    alert_id: int,
    status: str = Query(...),
):

    if status not in {
        "unread",
        "read",
        "acknowledged",
    }:
        raise HTTPException(
            status_code=400,
            detail="Invalid alert status.",
        )

    alert = model_alert_repository.update_status(
        alert_id=alert_id,
        status=status,
    )

    if not alert:
        raise HTTPException(
            status_code=404,
            detail="Alert not found.",
        )

    return {
        "message": "Alert status updated.",
        "alert": alert,
    }
