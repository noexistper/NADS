
from fastapi import APIRouter, Depends, HTTPException, Query

from app.database.discovery_history_repository import (
    discovery_history_repository,
)
from app.security.api_key import require_api_key


router = APIRouter(
    prefix="/api/v1/history",
    tags=["Discovery History"],
    dependencies=[Depends(require_api_key)],
)


@router.get("/")
async def get_discovery_history(
    limit: int = Query(default=50, ge=1, le=500),
):
    records = discovery_history_repository.list_all(limit=limit)

    return {
        "total": discovery_history_repository.count(),
        "returned": len(records),
        "history": records,
    }


@router.get("/stats")
async def get_history_statistics():

    records = discovery_history_repository.list_all(limit=500)

    successful = sum(
        1 for record in records
        if record["is_successful"]
    )

    failed = sum(
        1 for record in records
        if record["status"] == "failed"
    )

    running = sum(
        1 for record in records
        if record["status"] == "running"
    )

    return {
        "total_runs": discovery_history_repository.count(),
        "successful_runs_in_latest_500": successful,
        "failed_runs_in_latest_500": failed,
        "running_runs_in_latest_500": running,
    }


@router.get("/{run_id}")
async def get_discovery_run(run_id: str):

    record = discovery_history_repository.get(run_id)

    if record is None:
        raise HTTPException(
            status_code=404,
            detail=f"Discovery run not found: {run_id}",
        )

    return record
