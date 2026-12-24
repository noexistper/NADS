from fastapi import APIRouter, Depends

from app.database.agent_job_repository import agent_job_repository
from app.database.development_session_repository import development_session_repository
from app.database.resource_history_repository import resource_history_repository
from app.providers import provider_manager
from app.security.api_key import require_operator
from app.services.resource_monitor import ResourceMonitor


router = APIRouter(
    prefix="/api/v1/resources",
    tags=["Resource Monitoring"],
    dependencies=[Depends(require_operator)],
)
resource_monitor = ResourceMonitor(
    agent_job_repository, development_session_repository, resource_history_repository, provider_manager,
)


@router.get("")
def get_resource_snapshot():
    """Return a fresh read-only snapshot of local host, model and container activity."""
    return resource_monitor.snapshot()


@router.get("/history")
def get_resource_history(limit: int = 100):
    """Return recent persisted resource and token usage samples."""
    return {"items": resource_history_repository.list_recent(max(1, min(limit, 500)))}
