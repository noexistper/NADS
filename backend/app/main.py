
import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from app.database.model_repository import model_repository
from app.intelligence.model_registry import model_registry
from app.api.allocator import router as allocator_router
from app.api.models import router as models_router
from app.api.discovery import router as discovery_router
from app.api.evaluation import router as evaluation_router
from app.api.intelligence import router as intelligence_router
from app.api.providers import router as providers_router
from app.api.provider_connections import router as provider_connections_router
from app.api.scheduler import router as scheduler_router
from app.api.history import router as history_router
from app.api.change_history import router as change_history_router
from app.api.alerts import router as alerts_router
from app.api.execution_history import router as execution_history_router
from app.api.benchmarks import router as benchmarks_router
from app.api.extensions import router as extensions_router
from app.api.workspaces import (
    router as workspaces_router,
    run_queued_workspace_repair,
)
from app.api import workspaces as workspaces_api
from app.api import agents as agents_api
from app.api.agents import collaboration_engine, router as agents_router
from app.api.dashboard import register_dashboard
from app.api.access import router as access_router
from app.api.resources import router as resources_router, runtime_control, resource_monitor
from app.database.model_change_repository import model_change_repository
from app.api.financial import router as financial_router
from app.database.collaboration_repository import collaboration_repository
from app.database.agent_job_repository import agent_job_repository
from app.database.development_session_repository import development_session_repository
from app.providers import provider_manager
from app.intelligence.model_allocator import model_allocator
from app.orchestration.agent_job_worker import AgentJobWorker
from app.orchestration.development_scheduler import DevelopmentTaskScheduler
from app.orchestration.development_task_executor import DevelopmentTaskExecutor
from app.workspaces.dependencies import dependency_manager

from app.services.discovery_scheduler import discovery_scheduler
from app.workspaces.service import workspace_service
from app.workspaces.test_runner import workspace_test_runner

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


def hydrate_model_registry() -> int:
    """Populate runtime model intelligence from active persisted records."""

    models = model_repository.load_active_models()
    model_registry.register_many(models)
    return len(models)


@asynccontextmanager
async def lifespan(app: FastAPI):

    logging.info("Starting NADS.")

    try:
        loaded_count = hydrate_model_registry()
        logging.info("Loaded %s active models from SQLite.", loaded_count)
    except Exception:
        logging.exception("Could not hydrate the model registry from SQLite.")

    try:
        interrupted_count = collaboration_repository.recover_running()
        if interrupted_count:
            logging.warning(
                "Marked %s unfinished collaboration run(s) as interrupted.",
                interrupted_count,
            )
    except Exception:
        logging.exception("Could not recover unfinished collaboration runs.")

    provider_manager.runtime_control = runtime_control
    await discovery_scheduler.start()
    development_scheduler = DevelopmentTaskScheduler(
        development_session_repository,
        agent_job_repository,
        workspace_service,
        provider_manager,
        model_allocator,
        workspace_test_runner,
    )
    development_task_executor = DevelopmentTaskExecutor(
        workspace_service, provider_manager, workspace_test_runner,
        development_session_repository, dependency_manager,
    )
    worker = AgentJobWorker(
        agent_job_repository,
        collaboration_engine,
        workspace_repair_handler=run_queued_workspace_repair,
        development_session_repository=development_session_repository,
        development_scheduler=development_scheduler,
        workspace_task_handler=development_task_executor.execute,
        artifact_pipeline_handler=workspaces_api.run_queued_artifact_pipeline,
    )
    workspaces_api.agent_job_worker = worker
    agents_api.agent_job_worker = worker
    worker_task = asyncio.create_task(worker.run_forever())
    maintenance = asyncio.create_task(runtime_control.maintain(resource_monitor, model_change_repository))
    try:
        yield
    finally:
        logging.info("Shutting down NADS.")
        maintenance.cancel()
        worker_task.cancel()
        try:
            with suppress(asyncio.CancelledError):
                await worker_task
        finally:
            with suppress(asyncio.CancelledError):
                await maintenance
            provider_manager.runtime_control = None
            await discovery_scheduler.stop()

app = FastAPI(
    title="NADS - NoExiOS Autonomous Development System",
    description="Universal AI discovery, intelligence and orchestration platform.",
    version="0.3.0",
    lifespan=lifespan,
)

@app.get("/")
async def root():

    return {
        "system": "NADS",
        "status": "online",
        "version": "0.3.0",
    }

@app.get("/health")
async def health():

    return {
        "status": "healthy",
        "system": "NADS",
    }

# Register API routers.
app.include_router(models_router)
app.include_router(discovery_router)
app.include_router(evaluation_router)
app.include_router(allocator_router)
app.include_router(intelligence_router)
app.include_router(providers_router)
app.include_router(provider_connections_router)
app.include_router(scheduler_router)
app.include_router(history_router)
app.include_router(change_history_router)
app.include_router(alerts_router)
app.include_router(execution_history_router)
app.include_router(benchmarks_router)
app.include_router(extensions_router)
app.include_router(workspaces_router)
app.include_router(agents_router)
app.include_router(access_router)
app.include_router(resources_router)
app.include_router(financial_router)
register_dashboard(app)
