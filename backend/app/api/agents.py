import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from app.database.agent_job_repository import agent_job_repository
from app.database.collaboration_repository import collaboration_repository
from app.database.model_repository import model_repository
from app.intelligence.task_analyzer import task_analyzer
from app.orchestration.agent_selector import (
    UNSUPPORTED_MODALITY_CATEGORIES,
    agent_selector,
)
from app.orchestration.collaboration_engine import CollaborationEngine
from app.providers import provider_manager
from app.providers.provider_manager import ProviderExecutionNotAuthorized
from app.security.api_key import get_current_principal_id, require_api_key, require_operator
from app.database.model_selection_policy_repository import model_selection_policy_repository
from app.schemas.model import ModelRecord
from app.workspaces.artifact_dispatch import ArtifactDispatchService


AgentRole = Annotated[str, Field(min_length=1, max_length=100)]
agent_job_worker = None


router = APIRouter(
    prefix="/api/v1/agents",
    tags=["Agent Orchestration"],
    dependencies=[Depends(require_api_key)],
)


class CollaborationAgentRequest(BaseModel):
    model_config = {"str_strip_whitespace": True}

    role: str = Field(min_length=1, max_length=100)
    provider: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=512)
    operation: str | None = Field(default=None, min_length=1, max_length=100,
                                  pattern=r"^[A-Za-z][A-Za-z0-9_.:-]*$")
    input_payload: dict[str, Any] | None = None
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_operation_contract(self):
        if self.operation is None and any(
            item is not None for item in (self.input_payload, self.input_schema, self.output_schema)
        ):
            raise ValueError("Typed operation input and schemas require an operation identity.")
        if self.operation is not None and self.input_payload is None:
            raise ValueError("A typed operation requires an input JSON object.")
        if self.input_payload is not None:
            if {"_nads_task", "_nads_dependencies"}.intersection(self.input_payload):
                raise ValueError("Typed collaboration input cannot set reserved dependency fields.")
            try:
                size = len(json.dumps(self.input_payload, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            except (TypeError, ValueError, RecursionError) as error:
                raise ValueError("Typed operation input must contain finite JSON data.") from error
            if size > 1_000_000:
                raise ValueError("Typed operation input exceeds the 1 MB limit.")
        try:
            ArtifactDispatchService._validate_json_schema_definition(self.input_schema, "Collaboration operation input")
            ArtifactDispatchService._validate_json_schema_definition(self.output_schema, "Collaboration operation output")
        except ValueError as error:
            raise ValueError(str(error)) from error
        return self


class CollaborationRequest(BaseModel):
    model_config = {"str_strip_whitespace": True}

    task: str = Field(min_length=1, max_length=20000)
    project_id: str | None = Field(default=None, min_length=8, max_length=80)
    budget_scope_id: str | None = Field(default=None, min_length=1, max_length=512)
    agents: list[CollaborationAgentRequest] | None = Field(
        default=None,
        min_length=2,
        max_length=4,
    )
    agent_count: int = Field(default=2, ge=2, le=4)
    agent_roles: list[AgentRole] | None = Field(
        default=None,
        min_length=2,
        max_length=4,
    )
    agent_provider_type: str | None = Field(default=None, max_length=50)
    required_capabilities: list[str] = Field(default_factory=list, max_length=40)
    min_context_length: int | None = Field(default=None, ge=1)
    synthesizer_provider: str | None = Field(default=None, max_length=100)
    synthesizer_model: str | None = Field(default=None, max_length=512)
    task_dependencies: dict[str, list[str]] = Field(default_factory=dict, max_length=4)
    max_output_tokens: int = Field(default=2048, ge=1, le=4096)
    record_history: bool = True
    decompose_task: bool = False
    paid_execution_authorized: bool = False

    @model_validator(mode="after")
    def validate_task_dependencies(self):
        if self.project_id and self.budget_scope_id and self.project_id != self.budget_scope_id:
            raise ValueError("project_id and budget_scope_id must match when both are supplied.")
        for role, dependencies in self.task_dependencies.items():
            if not role.strip() or len(dependencies) > 3:
                raise ValueError("Task dependencies require bounded role names and at most three prerequisites per role.")
            if any(not dependency.strip() for dependency in dependencies):
                raise ValueError("Task dependency role names cannot be blank.")
        return self


class AgentJobControlRequest(BaseModel):
    paid_execution_authorized: bool = False


class AgentJobReassignmentRequest(BaseModel):
    agents: list[CollaborationAgentRequest] = Field(min_length=2, max_length=4)
    synthesizer_provider: str | None = Field(default=None, min_length=1, max_length=100)
    synthesizer_model: str | None = Field(default=None, min_length=1, max_length=512)

    @model_validator(mode="after")
    def validate_synthesizer(self):
        if (self.synthesizer_provider is None) != (self.synthesizer_model is None):
            raise ValueError("synthesizer_provider and synthesizer_model must be supplied together.")
        return self


class AgentPipelineStageAssignment(BaseModel):
    model_config = {"extra": "forbid"}

    stage_index: int = Field(ge=0, le=7)
    model_id: str = Field(min_length=1, max_length=512)


class AgentPipelineReassignmentRequest(BaseModel):
    model_config = {"extra": "forbid"}

    stages: list[AgentPipelineStageAssignment] = Field(min_length=1, max_length=8)


collaboration_engine = CollaborationEngine(
    provider_manager=provider_manager,
    repository=collaboration_repository,
)


@router.post("/recommend", dependencies=[Depends(require_operator)])
async def recommend_collaboration_team(request: CollaborationRequest):
    """Return a deterministic team recommendation without starting inference."""
    analysis = task_analyzer.analyze(request.task)
    unsupported_categories = sorted(
        UNSUPPORTED_MODALITY_CATEGORIES.intersection(analysis["task_categories"])
    )
    if unsupported_categories:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "This recommendation path currently supports text-oriented collaboration.",
                "unsupported_categories": unsupported_categories,
            },
        )
    try:
        selection = agent_selector.select(
            task=request.task,
            count=request.agent_count,
            provider_type=request.agent_provider_type,
            min_context_length=request.min_context_length,
            roles=request.agent_roles,
            required_capabilities=request.required_capabilities,
            project_id=request.project_id,
        )
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if selection["status"] != "selected":
        raise HTTPException(
            status_code=422,
            detail={
                "message": "NADS could not recommend enough runnable models.",
                "recommendation": selection,
            },
        )
    return {
        "selection_mode": "recommend_then_confirm",
        "confirmation_required": True,
        "execution_started": False,
        "provider_calls_made": 0,
        **selection,
    }


def prepare_collaboration(request: CollaborationRequest) -> dict:
    try:
        saved_policy = model_selection_policy_repository.get_policy(
            get_current_principal_id(), project_id=request.project_id,
        ) if request.project_id is not None else model_selection_policy_repository.get_policy(get_current_principal_id())
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    if request.agents is None and saved_policy["selection_mode"] != "authorized_auto":
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Saved model-selection policy requires an explicitly selected or confirmed model team.",
                "selection_mode": saved_policy["selection_mode"],
            },
        )
    analysis = task_analyzer.analyze(request.task)
    unsupported_categories = sorted(
        UNSUPPORTED_MODALITY_CATEGORIES.intersection(
            analysis["task_categories"]
        )
    )
    if unsupported_categories:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Collaboration currently accepts text-only tasks.",
                "unsupported_categories": unsupported_categories,
            },
        )

    if request.agents is None:
        if request.agent_roles is not None and len(request.agent_roles) != request.agent_count:
            raise HTTPException(
                status_code=422,
                detail="agent_roles must contain exactly agent_count roles.",
            )
        if request.agent_roles is not None and any(
            not role for role in request.agent_roles
        ):
            raise HTTPException(
                status_code=422,
                detail="agent_roles cannot contain blank values.",
            )
        if request.agent_roles is not None and len({
            role.casefold() for role in request.agent_roles
        }) != len(request.agent_roles):
            raise HTTPException(
                status_code=422,
                detail="agent_roles must be unique.",
            )
        selection = agent_selector.select(
            task=request.task,
            count=request.agent_count,
            provider_type=request.agent_provider_type,
            min_context_length=request.min_context_length,
            roles=request.agent_roles,
            required_capabilities=request.required_capabilities,
            project_id=request.project_id,
        )
        if selection["status"] != "selected":
            raise HTTPException(
                status_code=422,
                detail={
                    "message": "NADS could not select enough runnable models.",
                    "agent_selection": selection,
                },
            )
        agent_specs = selection["agents"]
    else:
        if request.agent_roles is not None:
            raise HTTPException(
                status_code=422,
                detail="agent_roles can only be supplied when agents are selected automatically.",
            )
        agent_specs = [agent.model_dump(exclude_none=True) for agent in request.agents]

    try:
        task_dependencies = CollaborationEngine._validate_dependencies(
            agent_specs, request.task_dependencies,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    if (request.synthesizer_provider is None) != (
        request.synthesizer_model is None
    ):
        raise HTTPException(
            status_code=422,
            detail="synthesizer_provider and synthesizer_model must be supplied together.",
        )
    synthesizer_provider = request.synthesizer_provider or agent_specs[0]["provider"]
    synthesizer_model = request.synthesizer_model or agent_specs[0]["model"]

    configured_models = [
        *agent_specs,
        {"provider": synthesizer_provider},
    ]
    missing_providers = sorted({
        agent["provider"]
        for agent in configured_models
        if provider_manager.get_provider(agent["provider"]) is None
    })
    if missing_providers:
        raise HTTPException(
            status_code=404,
            detail={
                "message": "One or more requested providers are not registered.",
                "providers": missing_providers,
            },
        )

    effective_scope = request.project_id or request.budget_scope_id
    if effective_scope:
        for item in configured_models:
            try:
                provider_manager.authorize_scope(provider_manager.get_provider(item["provider"]),
                                                 item.get("model"), effective_scope)
            except ProviderExecutionNotAuthorized as error:
                raise HTTPException(error.http_status_code, str(error)) from error
    return {
        "task": request.task,
        "budget_scope_id": effective_scope,
        "agents": agent_specs,
        "synthesizer_provider": synthesizer_provider,
        "synthesizer_model": synthesizer_model,
        "max_output_tokens": request.max_output_tokens,
        "record_history": request.record_history,
        "decompose_task": request.decompose_task,
        "task_dependencies": task_dependencies,
        "paid_execution_authorized": request.paid_execution_authorized,
    }


@router.post("/collaborate", dependencies=[Depends(require_operator)])
async def run_collaboration(request: CollaborationRequest):
    prepared = prepare_collaboration(request)
    try:
        return await collaboration_engine.run(**prepared)
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error


@router.post("/jobs", status_code=202, dependencies=[Depends(require_operator)])
def queue_collaboration(request: CollaborationRequest):
    prepared = prepare_collaboration(request)
    try:
        for participant in [*prepared["agents"], {"provider": prepared["synthesizer_provider"]}]:
            provider_manager.authorize_execution(
                participant["provider"], prepared["paid_execution_authorized"]
            )
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
    return agent_job_repository.enqueue(prepared)


JobStatus = Literal["queued", "running", "paused", "completed", "partial", "failed", "cancelled", "interrupted"]


@router.get("/jobs")
def list_agent_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status: JobStatus | None = None,
    workspace_id: str | None = Query(default=None, min_length=1, max_length=128),
    project_id: str | None = Query(default=None, min_length=1, max_length=512),
    unscoped: bool = False,
    role: str = Depends(require_api_key),
):
    if workspace_id is not None and unscoped:
        raise HTTPException(status_code=422, detail="Choose a workspace filter or the unscoped workflow filter.")
    jobs = agent_job_repository.list_all(
        limit=limit, offset=offset, status=status, workspace_id=workspace_id, unscoped=unscoped,
        **({"project_id": project_id} if project_id else {}),
        owner_id=get_current_principal_id() if role != "admin" else None,
    )
    return {"count": len(jobs), "jobs": jobs}


def _require_job_owner(job_id: str, role: str) -> None:
    owner_lookup = getattr(agent_job_repository, "owner_id", None)
    owner_id = owner_lookup(job_id) if callable(owner_lookup) else None
    if owner_id is not None and role != "admin" and owner_id != get_current_principal_id():
        # Conceal existence and payload of another credential's job.
        raise HTTPException(status_code=404, detail="Agent job not found.")


@router.get("/jobs/{job_id}")
def get_agent_job(job_id: str, role: str = Depends(require_api_key)):
    job = agent_job_repository.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Agent job not found.")
    _require_job_owner(job_id, role)
    return job


@router.put("/jobs/{job_id}/priority", dependencies=[Depends(require_operator)])
def change_priority(job_id: str, priority: int = Query(ge=0, le=9), role: str = Depends(require_api_key)):
    _require_job_owner(job_id, role)
    if not agent_job_repository.set_priority(job_id, priority, get_current_principal_id()):
        raise HTTPException(409, "Only a queued job can change priority.")
    return get_agent_job(job_id, role=role)


@router.post("/jobs/{job_id}/{action}", dependencies=[Depends(require_operator)])
async def control_agent_job(
    job_id: str,
    action: Literal["pause", "resume", "cancel"],
    request: AgentJobControlRequest | None = None,
    role: str = Depends(require_api_key),
):
    _require_job_owner(job_id, role)
    job = agent_job_repository.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Agent job not found.")
    changed = False
    if action == "pause":
        changed = await agent_job_worker.control_running_job(job_id, action) if (
            job["status"] == "running" and agent_job_worker is not None
        ) else agent_job_repository.pause(job_id)
    elif action == "cancel":
        changed = await agent_job_worker.control_running_job(job_id, action) if (
            job["status"] == "running" and agent_job_worker is not None
        ) else agent_job_repository.cancel(job_id)
    else:
        payload = agent_job_repository.get_payload(job_id) or {}
        providers = {
            str(participant.get("provider"))
            for participant in payload.get("agents", [])
            if isinstance(participant, dict) and participant.get("provider")
        }
        for key in ("provider", "synthesizer_provider"):
            if payload.get(key):
                providers.add(str(payload[key]))
        providers.update(
            str(stage.get("provider"))
            for stage_index, stage in enumerate(payload.get("stages", []))
            if isinstance(stage, dict) and stage.get("provider")
            and (
                payload.get("job_type") != "artifact_pipeline"
                or stage_index not in {
                    item.get("index") for item in payload.get("completed_stages", [])
                    if isinstance(item, dict)
                }
            )
        )
        request_data = request or AgentJobControlRequest()
        try:
            for provider_name in sorted(providers):
                provider_manager.authorize_execution(
                    provider_name, request_data.paid_execution_authorized,
                )
        except ProviderExecutionNotAuthorized as error:
            raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
        changed = agent_job_repository.resume(
            job_id, paid_execution_authorized=request_data.paid_execution_authorized,
        )
    if not changed:
        operation = {"pause": "paused", "resume": "resumed", "cancel": "cancelled"}[action]
        raise HTTPException(status_code=409, detail=f"Job cannot be {operation} from its current state.")
    return get_agent_job(job_id, role=role)


@router.put("/jobs/{job_id}/assignments", dependencies=[Depends(require_operator)])
def reassign_agent_job(
    job_id: str, request: AgentJobReassignmentRequest,
    role: str = Depends(require_api_key),
):
    _require_job_owner(job_id, role)
    for assignment in request.agents:
        if provider_manager.get_provider(assignment.provider) is None:
            raise HTTPException(status_code=404, detail=f"Provider not registered: {assignment.provider}")
    if request.synthesizer_provider and provider_manager.get_provider(request.synthesizer_provider) is None:
        raise HTTPException(
            status_code=404,
            detail=f"Provider not registered: {request.synthesizer_provider}",
        )
    changed = agent_job_repository.reassign_collaboration(
        job_id,
        [item.model_dump() for item in request.agents],
        synthesizer_provider=request.synthesizer_provider,
        synthesizer_model=request.synthesizer_model,
    )
    if not changed:
        raise HTTPException(
            status_code=409,
            detail="Only a paused or interrupted collaboration can be reassigned; roles and participant count must remain unchanged.",
        )
    return get_agent_job(job_id, role=role)


@router.put("/jobs/{job_id}/pipeline-stages", dependencies=[Depends(require_operator)])
def reassign_pipeline_job_stages(
    job_id: str, request: AgentPipelineReassignmentRequest,
    role: str = Depends(require_api_key),
):
    _require_job_owner(job_id, role)
    job = agent_job_repository.get(job_id)
    payload = agent_job_repository.get_payload(job_id)
    if job is None or payload is None:
        raise HTTPException(status_code=404, detail="Agent job not found.")
    if job.get("job_type") != "artifact_pipeline" or job.get("status") not in {"paused", "interrupted", "failed"}:
        raise HTTPException(status_code=409, detail="Only a paused, interrupted or failed model pipeline can be reassigned.")
    assignments = []
    for stage in request.stages:
        if stage.stage_index >= len(payload.get("stages", [])):
            raise HTTPException(status_code=422, detail="Pipeline stage index is out of range.")
        stored = model_repository.get(stage.model_id)
        if stored is None:
            raise HTTPException(status_code=404, detail=f"Model not found: {stage.model_id}.")
        try:
            model = ModelRecord.model_validate(stored)
        except Exception as error:
            raise HTTPException(status_code=409, detail="Stored model record is invalid.") from error
        if provider_manager.get_provider(model.provider) is None:
            raise HTTPException(status_code=404, detail=f"Provider not registered: {model.provider}.")
        assignments.append({
            "stage_index": stage.stage_index,
            "provider": model.provider,
            "model_id": model.model_id,
        })
    if not agent_job_repository.reassign_pipeline_stages(job_id, assignments):
        raise HTTPException(
            status_code=409,
            detail="Completed stages are immutable; reassign only distinct unfinished stages of a recoverable pipeline.",
        )
    return get_agent_job(job_id, role=role)


@router.get("/collaborations")
def list_collaborations(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    status: Literal[
        "running",
        "completed",
        "partial",
        "failed",
        "cancelled",
        "interrupted",
    ] | None = None,
    role: str = Depends(require_api_key),
):
    runs = collaboration_repository.list_all(
        limit=limit,
        status=status,
        offset=offset,
        owner_id=get_current_principal_id() if role != "admin" else None,
    )
    return {"count": len(runs), "collaborations": runs}


@router.get("/collaborations/{run_id}")
def get_collaboration(run_id: str, role: str = Depends(require_api_key)):
    run = collaboration_repository.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Collaboration run not found.")
    owner_lookup = getattr(collaboration_repository, "owner_id", None)
    owner_id = owner_lookup(run_id) if callable(owner_lookup) else None
    if owner_id is not None and role != "admin" and owner_id != get_current_principal_id():
        raise HTTPException(status_code=404, detail="Collaboration run not found.")
    return run
