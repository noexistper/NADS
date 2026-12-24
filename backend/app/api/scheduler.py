
from fastapi import APIRouter, Depends, HTTPException

from app.services.discovery_scheduler import discovery_scheduler
from app.security.api_key import require_api_key, require_operator


router = APIRouter(
    prefix="/api/v1/scheduler",
    tags=["Discovery Scheduler"],
    dependencies=[Depends(require_api_key)],
)


@router.get("/status")
async def get_scheduler_status():
    return discovery_scheduler.get_status()


@router.post("/run", dependencies=[Depends(require_operator)])
async def run_discovery_now():

    if discovery_scheduler.is_running:
        raise HTTPException(
            status_code=409,
            detail="A discovery operation is already running.",
        )

    result = await discovery_scheduler.run_discovery()

    if result is None:
        raise HTTPException(
            status_code=409,
            detail="Discovery could not start.",
        )

    return {
        "status": "completed",
        "result": {
            "models_processed": result["models_processed"],
            "persistence": result["persistence"],
            "source_summary": result["source_summary"],
            "discovery_errors": result["discovery_errors"],
            "normalization_errors": result["normalization_errors"],
        },
    }


@router.post("/start", dependencies=[Depends(require_operator)])
async def start_scheduler():

    await discovery_scheduler.start()

    return {
        "status": "started",
        "scheduler": discovery_scheduler.get_status(),
    }


@router.post("/stop", dependencies=[Depends(require_operator)])
async def stop_scheduler():

    await discovery_scheduler.stop()

    return {
        "status": "stopped",
        "scheduler": discovery_scheduler.get_status(),
    }
