
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator

from app.intelligence.task_analyzer import task_analyzer
from app.intelligence.model_allocator import model_allocator
from app.providers import provider_manager
from app.providers.provider_manager import ProviderExecutionNotAuthorized
from app.security.api_key import get_current_principal_id, require_api_key, require_operator
from app.database.model_selection_policy_repository import model_selection_policy_repository


router = APIRouter(
    prefix="/api/v1/intelligence",
    tags=["NADS Intelligence"],
    dependencies=[Depends(require_api_key)],
)


class TaskRequest(BaseModel):
    task: str = Field(
        min_length=1,
        max_length=10000
    )

    provider_type: str | None = None
    model_id: str | None = Field(default=None, min_length=1, max_length=450)
    project_id: str | None = Field(default=None, min_length=8, max_length=80)
    required_capabilities: list[str] = Field(default_factory=list, max_length=40)

    min_context_length: int | None = Field(
        default=None,
        ge=1
    )


class TaskExecutionRequest(TaskRequest):
    instructions: str | None = Field(default=None, max_length=20000)
    max_output_tokens: int = Field(default=2048, ge=1, le=12000)
    options: dict[str, Any] | None = None
    record_history: bool = True
    paid_execution_authorized: bool = False
    budget_scope_id: str | None = Field(default=None, min_length=1, max_length=512)

    @model_validator(mode="after")
    def validate_project_scope(self):
        if self.project_id and self.budget_scope_id and self.project_id != self.budget_scope_id:
            raise ValueError("project_id and budget_scope_id must match when both are supplied.")
        return self


def _required_capabilities(analysis: dict[str, Any], requested: list[str]) -> list[str]:
    result = list(analysis["required_capabilities"])
    for capability in requested:
        normalized = capability.strip().lower()
        if not normalized or len(normalized) > 80:
            raise ValueError("Capability names must contain 1 to 80 characters.")
        if normalized not in result:
            result.append(normalized)
    return result


@router.post("/understand")
async def understand_task(request: TaskRequest):

    try:
        # Stage 1: Understand the user's task.
        analysis = task_analyzer.analyze(request.task)

        # Stage 2: Extract required capabilities.
        required_capabilities = _required_capabilities(
            analysis, request.required_capabilities
        )

        # Stage 3: Find a suitable model.
        allocation = model_allocator.allocate(
            required_capabilities=required_capabilities,
            provider_type=request.provider_type,
            min_context_length=request.min_context_length,
            preferred_model_id=request.model_id,
            require_execution_adapter=True,
            project_id=request.project_id,
        )

        # Stage 4: Return the combined intelligence result.
        return {
            "status": (
                "ready"
                if allocation["status"] == "allocated"
                else "no_suitable_model"
            ),

            "task_analysis": analysis,

            "model_allocation": allocation,

            "execution": {
                "executed": False,
                "message": "Task analysis and model allocation completed. Use /api/v1/intelligence/execute to run a supported task."
            }
        }

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error


@router.post("/execute", dependencies=[Depends(require_operator)])
async def execute_understood_task(request: TaskExecutionRequest):
    try:
        owner_id = get_current_principal_id()
        saved_policy = (
            model_selection_policy_repository.get_policy(owner_id, project_id=request.project_id)
            if request.project_id is not None else model_selection_policy_repository.get_policy(owner_id)
        )
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    if saved_policy["selection_mode"] != "authorized_auto" and request.model_id is None:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Saved model-selection policy requires you to choose a model before execution.",
                "selection_mode": saved_policy["selection_mode"],
            },
        )
    try:
        analysis = task_analyzer.analyze(request.task)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    unsupported_categories = {
        "image_analysis",
        "text_extraction",
        "audio_analysis",
        "image_generation",
        "embeddings",
    }.intersection(analysis["task_categories"])
    unsupported_categories.discard("embeddings")
    if unsupported_categories:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "This execution route currently accepts text-only tasks.",
                "unsupported_categories": sorted(unsupported_categories),
            },
        )

    try:
        required_capabilities = _required_capabilities(
            analysis, request.required_capabilities
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    allocation = model_allocator.allocate(
        required_capabilities=required_capabilities,
        provider_type=request.provider_type,
        min_context_length=request.min_context_length,
        preferred_model_id=request.model_id,
        require_execution_adapter=True,
        project_id=request.project_id,
    )
    selected_model = allocation.get("selected_model")
    if allocation.get("status") != "allocated" or not selected_model:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "No available model satisfies this task.",
                "task_analysis": analysis,
                "model_allocation": allocation,
            },
        )

    provider = selected_model["provider"]
    model_id = selected_model["model_id"]
    if provider_manager.get_provider(provider) is None:
        raise HTTPException(
            status_code=503,
            detail=f"Allocated provider is not registered: {provider}",
        )

    if "embeddings" in analysis["task_categories"]:
        try:
            embedding_result = await provider_manager.embed(
                provider_name=provider,
                model=model_id,
                inputs=[request.task],
                record_history=request.record_history,
                **({"budget_scope_id": request.project_id or request.budget_scope_id}
                   if request.project_id or request.budget_scope_id else {}),
                **({"paid_execution_authorized": True} if request.paid_execution_authorized else {}),
            )
        except ProviderExecutionNotAuthorized as error:
            raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {
            "task_analysis": analysis,
            "model_allocation": allocation,
            "execution": embedding_result.model_dump(mode="json"),
        }

    if "video_generation" in analysis["task_categories"]:
        try:
            video_result = await provider_manager.generate_video(
                provider_name=provider,
                model=model_id,
                prompt=request.task,
                record_history=request.record_history,
                **({"budget_scope_id": request.project_id or request.budget_scope_id}
                   if request.project_id or request.budget_scope_id else {}),
                **({"paid_execution_authorized": True} if request.paid_execution_authorized else {}),
            )
        except ProviderExecutionNotAuthorized as error:
            raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {
            "task_analysis": analysis,
            "model_allocation": allocation,
            "execution": video_result.model_dump(mode="json"),
        }

    try:
        execution = await provider_manager.generate(
            provider_name=provider,
            model=model_id,
            prompt=request.task,
            instructions=request.instructions,
            max_output_tokens=request.max_output_tokens,
            options=request.options,
            record_history=request.record_history,
            **({"budget_scope_id": request.project_id or request.budget_scope_id}
               if request.project_id or request.budget_scope_id else {}),
            **({"paid_execution_authorized": True} if request.paid_execution_authorized else {}),
        )
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error

    return {
        "task_analysis": analysis,
        "model_allocation": allocation,
        "execution": execution.model_dump(mode="json"),
    }
