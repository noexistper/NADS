from fastapi import APIRouter, Depends, HTTPException
from app.security.api_key import get_current_principal_id
from app.services.runtime_control import RuntimeControl, RuntimeLimits

from app.database.agent_job_repository import agent_job_repository
from app.database.development_session_repository import development_session_repository
from app.database.connection import SessionLocal
from app.database.execution_history_repository import ExecutionHistoryRepository
from app.database.resource_history_repository import resource_history_repository
from app.providers import provider_manager
from app.security.api_key import require_operator
from app.services.resource_monitor import ResourceMonitor


router = APIRouter(
    prefix="/api/v1/resources",
    tags=["Resource Monitoring"],
    dependencies=[Depends(require_operator)],
)
def _provider_usage_summary():
    with SessionLocal() as db:
        return ExecutionHistoryRepository(db).get_cost_summary(limit=500)


resource_monitor = ResourceMonitor(
    agent_job_repository, development_session_repository, resource_history_repository,
    provider_manager, usage_summary=_provider_usage_summary,
)


@router.get("")
def get_resource_snapshot():
    """Return a fresh read-only snapshot of local host, model and container activity."""
    return resource_monitor.snapshot()


@router.get("/history")
def get_resource_history(limit: int = 100):
    """Return recent persisted resource and token usage samples."""
    return {"items": resource_history_repository.list_recent(max(1, min(limit, 500)))}


runtime_control = RuntimeControl(provider_manager, agent_job_repository)


@router.get("/runtime")
def runtime_status():
    return runtime_control.status()


@router.put("/runtime/{provider_name}")
def configure_runtime(provider_name: str, settings: RuntimeLimits):
    try:
        return runtime_control.configure(provider_name.strip().casefold(), settings, get_current_principal_id())
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
