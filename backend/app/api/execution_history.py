import base64
import binascii
import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from app.intelligence.model_allocator import model_allocator
from app.intelligence.model_registry import model_registry
from app.database.connection import get_db
from app.database.execution_history_repository import (
    ExecutionHistoryRepository,
)
from app.providers import provider_manager
from app.providers.provider_manager import ProviderExecutionNotAuthorized
from app.schemas.execution import (
    EmbeddingResult,
    ExecutionRequest,
    ExecutionResult,
    SpeechGenerationResult,
    VideoGenerationResult,
)
from app.security.api_key import (
    get_current_principal_id,
    require_api_key,
    require_operator,
)
from app.workspaces.artifact_dispatch import ArtifactDispatchService

router = APIRouter(
    prefix="/api/v1/executions",
    tags=["Execution History"],
    dependencies=[Depends(require_api_key)],
)

def _history_owner(role):
    # Preserve the existing deployment operator's audit role. Named identities
    # are scoped to their own data even though they may execute workflows.
    owner = get_current_principal_id()
    return owner if role == "read_only" or (owner or "").startswith("user_") else None


class ModelComparisonRequest(BaseModel):
    model_ids: list[str] = Field(
        min_length=1,
        max_length=50,
    )


EmbeddingInput = Annotated[str, Field(min_length=1, max_length=10000)]


class EmbeddingRequest(BaseModel):
    model_config = {"str_strip_whitespace": True}

    provider: str = Field(default="huggingface", min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=512)
    inputs: list[EmbeddingInput] = Field(min_length=1, max_length=20)
    record_history: bool = True
    paid_execution_authorized: bool = False
    budget_scope_id: str | None = Field(default=None, min_length=1, max_length=512)


class ProviderOperationRequest(BaseModel):
    model_config = {"extra": "forbid"}

    provider: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=512)
    operation: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z][A-Za-z0-9_.:-]*$")
    input_payload: dict[str, Any]
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    options: dict[str, Any] | None = None
    max_output_tokens: int = Field(default=2048, ge=1, le=12000)
    record_history: bool = True
    paid_execution_authorized: bool = False
    budget_scope_id: str | None = Field(default=None, min_length=1, max_length=512)

    @model_validator(mode="after")
    def validate_payload_bounds(self):
        for label, payload, maximum in (
            ("input", self.input_payload, 1_000_000), ("options", self.options or {}, 65_536),
        ):
            try:
                size = len(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            except (TypeError, ValueError, RecursionError) as error:
                raise ValueError(f"Generic operation {label} must contain finite JSON data.") from error
            if size > maximum:
                raise ValueError(f"Generic operation {label} exceeds its {maximum}-byte limit.")
        try:
            ArtifactDispatchService._validate_json_schema_definition(self.input_schema, "Operation input")
            ArtifactDispatchService._validate_json_schema_definition(self.output_schema, "Operation output")
        except ValueError as error:
            raise ValueError(str(error)) from error
        return self


class ImageAnalysisRequest(BaseModel):
    model_config = {"str_strip_whitespace": True}

    provider: str | None = Field(default=None, min_length=1, max_length=100)
    model: str | None = Field(default=None, min_length=1, max_length=512)
    min_context_length: int | None = Field(default=None, ge=1)
    prompt: str = Field(min_length=1, max_length=10000)
    mime_type: Literal["image/jpeg", "image/png", "image/webp"]
    image_base64: str = Field(min_length=1, max_length=6_700_000)
    instructions: str | None = Field(default=None, max_length=20000)
    max_output_tokens: int = Field(default=1024, ge=1, le=4096)
    record_history: bool = True
    paid_execution_authorized: bool = False
    budget_scope_id: str | None = Field(default=None, min_length=1, max_length=512)

    @field_validator("image_base64")
    @classmethod
    def validate_image_base64(cls, value: str) -> str:
        try:
            decoded = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError("image_base64 must contain valid base64 data.") from error
        if not decoded or len(decoded) > 5_000_000:
            raise ValueError("Image data must be between 1 byte and 5 MB.")
        return value

    @model_validator(mode="after")
    def validate_image_signature(self):
        decoded = base64.b64decode(self.image_base64, validate=True)
        signatures = {
            "image/jpeg": decoded.startswith(b"\xff\xd8\xff"),
            "image/png": decoded.startswith(b"\x89PNG\r\n\x1a\n"),
            "image/webp": (
                len(decoded) >= 12
                and decoded.startswith(b"RIFF")
                and decoded[8:12] == b"WEBP"
            ),
        }
        if not signatures[self.mime_type]:
            raise ValueError("mime_type does not match the encoded image data.")
        return self


class AudioTranscriptionRequest(BaseModel):
    model_config = {"str_strip_whitespace": True}

    provider: str | None = Field(default=None, min_length=1, max_length=100)
    model: str | None = Field(default=None, min_length=1, max_length=512)
    min_context_length: int | None = Field(default=None, ge=1)
    mime_type: Literal[
        "audio/flac",
        "audio/mp4",
        "audio/mpeg",
        "audio/ogg",
        "audio/wav",
        "audio/webm",
    ]
    audio_base64: str = Field(min_length=1, max_length=6_700_000)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    record_history: bool = True
    paid_execution_authorized: bool = False
    budget_scope_id: str | None = Field(default=None, min_length=1, max_length=512)

    @field_validator("audio_base64")
    @classmethod
    def validate_audio_base64(cls, value: str) -> str:
        try:
            decoded = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError("audio_base64 must contain valid base64 data.") from error
        if not decoded or len(decoded) > 5_000_000:
            raise ValueError("Audio data must be between 1 byte and 5 MB.")
        return value

    @model_validator(mode="after")
    def validate_audio_signature(self):
        decoded = base64.b64decode(self.audio_base64, validate=True)
        signatures = {
            "audio/flac": decoded.startswith(b"fLaC"),
            "audio/mp4": len(decoded) >= 8 and decoded[4:8] == b"ftyp",
            "audio/mpeg": (
                decoded.startswith(b"ID3")
                or (
                    len(decoded) >= 2
                    and decoded[0] == 0xFF
                    and decoded[1] & 0xE0 == 0xE0
                )
            ),
            "audio/ogg": decoded.startswith(b"OggS"),
            "audio/wav": (
                len(decoded) >= 12
                and decoded.startswith(b"RIFF")
                and decoded[8:12] == b"WAVE"
            ),
            "audio/webm": decoded.startswith(b"\x1aE\xdf\xa3"),
        }
        if not signatures[self.mime_type]:
            raise ValueError("mime_type does not match the encoded audio data.")
        return self


class SpeechGenerationRequest(BaseModel):
    model_config = {"str_strip_whitespace": True}

    provider: str | None = Field(default=None, min_length=1, max_length=100)
    model: str | None = Field(default=None, min_length=1, max_length=512)
    min_context_length: int | None = Field(default=None, ge=1)
    text: str = Field(min_length=1, max_length=10000)
    voice: str = Field(min_length=1, max_length=128)
    response_format: Literal["aac", "flac", "mp3", "opus", "pcm", "wav"] = "mp3"
    record_history: bool = True
    paid_execution_authorized: bool = False
    budget_scope_id: str | None = Field(default=None, min_length=1, max_length=512)


VideoNegativePrompt = Annotated[str, Field(min_length=1, max_length=1000)]


class VideoGenerationRequest(BaseModel):
    model_config = {"str_strip_whitespace": True}

    provider: str | None = Field(default=None, min_length=1, max_length=100)
    model: str | None = Field(default=None, min_length=1, max_length=512)
    min_context_length: int | None = Field(default=None, ge=1)
    prompt: str = Field(min_length=1, max_length=10000)
    negative_prompt: list[VideoNegativePrompt] | None = Field(
        default=None,
        max_length=5,
    )
    num_frames: int = Field(default=17, ge=1, le=81)
    num_inference_steps: int = Field(default=30, ge=1, le=50)
    guidance_scale: float = Field(default=5.0, ge=0, le=20)
    seed: int | None = Field(default=None, ge=0, le=2_147_483_647)
    record_history: bool = True
    paid_execution_authorized: bool = False
    budget_scope_id: str | None = Field(default=None, min_length=1, max_length=512)


def resolve_media_model(
    model_id: str | None,
    capability: str,
    min_context_length: int | None,
    provider_name: str | None = None,
    required_operation: str = "generation",
) -> tuple[str, str, dict[str, Any] | None]:
    if model_id:
        registered_model = model_registry.get(model_id)
        resolved_provider = provider_name or (
            registered_model.provider if registered_model is not None else "huggingface"
        )
        return resolved_provider, model_id, None

    allocation = model_allocator.allocate(
        required_capabilities=[capability],
        provider_name=provider_name,
        min_context_length=min_context_length,
        require_execution_adapter=True,
        required_operation=required_operation,
    )
    selected = allocation.get("selected_model")
    if allocation.get("status") != "allocated" or not selected:
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"No executable model supports {capability} and {required_operation}.",
                "model_allocation": allocation,
            },
        )
    provider_name = selected.get("provider")
    selected_model_id = selected.get("model_id")
    if not provider_name or not selected_model_id:
        raise HTTPException(
            status_code=422,
            detail="Model allocation did not return a runnable provider/model pair.",
        )
    return provider_name, selected_model_id, allocation


@router.post(
    "/generate",
    response_model=ExecutionResult,
    dependencies=[Depends(require_operator)],
)
async def generate_execution(request: ExecutionRequest):
    provider_options = {}
    if request.instructions is not None:
        provider_options["instructions"] = request.instructions
    if request.max_output_tokens is not None:
        provider_options["max_output_tokens"] = request.max_output_tokens
    if request.options is not None:
        provider_options["options"] = request.options

    try:
        return await provider_manager.generate(
            provider_name=request.provider,
            model=request.model,
            prompt=request.prompt,
            record_history=request.record_history,
            **({"budget_scope_id": request.budget_scope_id} if request.budget_scope_id else {}),
            **({"paid_execution_authorized": True} if request.paid_execution_authorized else {}),
            **provider_options,
        )
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=str(error),
        ) from error


@router.post(
    "/operation",
    response_model=ExecutionResult,
    dependencies=[Depends(require_operator)],
)
async def execute_provider_operation(request: ProviderOperationRequest):
    try:
        return await provider_manager.execute_operation(
            provider_name=request.provider,
            model=request.model,
            operation=request.operation,
            input_payload=request.input_payload,
            input_schema=request.input_schema,
            output_schema=request.output_schema,
            options=request.options,
            max_output_tokens=request.max_output_tokens,
            record_history=request.record_history,
            paid_execution_authorized=request.paid_execution_authorized,
            **({"budget_scope_id": request.budget_scope_id} if request.budget_scope_id else {}),
        )
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/stream", dependencies=[Depends(require_operator)])
async def stream_execution(request: ExecutionRequest):
    provider = provider_manager.get_provider(request.provider)
    if provider is None:
        raise HTTPException(status_code=404, detail=f"Provider not registered: {request.provider}")
    if not provider.adapter_contract().get("streaming"):
        raise HTTPException(status_code=422, detail="Provider does not implement verified streaming.")
    try:
        provider_manager.authorize_execution(request.provider, request.paid_execution_authorized)
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error

    async def event_stream():
        try:
            async for event in provider_manager.stream_generate(
                request.provider,
                request.model,
                request.prompt,
                instructions=request.instructions,
                max_output_tokens=request.max_output_tokens or 2048,
                record_history=request.record_history,
                paid_execution_authorized=request.paid_execution_authorized,
                options=request.options,
                **({"budget_scope_id": request.budget_scope_id} if request.budget_scope_id else {}),
            ):
                yield f"data: {json.dumps(event, ensure_ascii=False, separators=(',', ':'))}\n\n"
        except ProviderExecutionNotAuthorized as error:
            yield f"data: {json.dumps({'type': 'failed', 'error': str(error)})}\n\n"

    return StreamingResponse(
        event_stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/stream/{execution_id}/cancel", dependencies=[Depends(require_operator)])
async def cancel_stream_execution(execution_id: str):
    return await provider_manager.cancel_stream(execution_id)


@router.post(
    "/embeddings",
    response_model=EmbeddingResult,
    dependencies=[Depends(require_operator)],
)
async def generate_embeddings(request: EmbeddingRequest):
    if provider_manager.get_provider(request.provider) is None:
        raise HTTPException(
            status_code=404,
            detail=f"Provider not registered: {request.provider}",
        )
    try:
        return await provider_manager.embed(
            provider_name=request.provider,
            model=request.model,
            inputs=request.inputs,
            record_history=request.record_history,
            **({"budget_scope_id": request.budget_scope_id} if request.budget_scope_id else {}),
            **({"paid_execution_authorized": True} if request.paid_execution_authorized else {}),
        )
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post(
    "/image-analysis",
    response_model=ExecutionResult,
    dependencies=[Depends(require_operator)],
)
async def analyze_image(request: ImageAnalysisRequest):
    provider, model, allocation = resolve_media_model(
        request.model,
        "vision",
        request.min_context_length,
        request.provider,
        "generation",
    )
    if provider_manager.get_provider(provider) is None:
        raise HTTPException(
            status_code=404,
            detail=f"Provider not registered: {provider}",
        )
    data_url = f"data:{request.mime_type};base64,{request.image_base64}"
    try:
        result = await provider_manager.generate(
            provider_name=provider,
            model=model,
            prompt=request.prompt,
            instructions=request.instructions,
            max_output_tokens=request.max_output_tokens,
            image_data_urls=[data_url],
            record_history=request.record_history,
            **({"budget_scope_id": request.budget_scope_id} if request.budget_scope_id else {}),
            **({"paid_execution_authorized": True} if request.paid_execution_authorized else {}),
        )
        if allocation is not None:
            result.metadata["model_selection"] = {
                "method": "capability_allocator",
                "required_capabilities": ["vision"],
                "candidate_count": allocation.get("candidate_count", 0),
            }
        return result
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post(
    "/audio-transcription",
    response_model=ExecutionResult,
    dependencies=[Depends(require_operator)],
)
async def transcribe_audio(request: AudioTranscriptionRequest):
    provider, model, allocation = resolve_media_model(
        request.model,
        "audio",
        request.min_context_length,
        request.provider,
        "audio_transcription",
    )
    if provider_manager.get_provider(provider) is None:
        raise HTTPException(
            status_code=404,
            detail=f"Provider not registered: {provider}",
        )
    audio = base64.b64decode(request.audio_base64, validate=True)
    try:
        result = await provider_manager.transcribe_audio(
            provider_name=provider,
            model=model,
            audio=audio,
            mime_type=request.mime_type,
            language=request.language,
            record_history=request.record_history,
            **({"budget_scope_id": request.budget_scope_id} if request.budget_scope_id else {}),
            **({"paid_execution_authorized": True} if request.paid_execution_authorized else {}),
        )
        if allocation is not None:
            result.metadata["model_selection"] = {
                "method": "capability_allocator",
                "required_capabilities": ["audio"],
                "candidate_count": allocation.get("candidate_count", 0),
            }
        return result
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post(
    "/speech-generation",
    response_model=SpeechGenerationResult,
    dependencies=[Depends(require_operator)],
)
async def generate_speech(request: SpeechGenerationRequest):
    provider, model, allocation = resolve_media_model(
        request.model, "speech_generation", request.min_context_length,
        request.provider, "speech_generation",
    )
    if provider_manager.get_provider(provider) is None:
        raise HTTPException(
            status_code=404,
            detail=f"Provider not registered: {provider}",
        )
    try:
        result = await provider_manager.synthesize_speech(
            provider_name=provider,
            model=model,
            text=request.text,
            voice=request.voice,
            response_format=request.response_format,
            record_history=request.record_history,
            **({"budget_scope_id": request.budget_scope_id} if request.budget_scope_id else {}),
            **({"paid_execution_authorized": True} if request.paid_execution_authorized else {}),
        )
        if allocation is not None:
            result.metadata["model_selection"] = {
                "method": "capability_allocator",
                "required_capabilities": ["speech_generation"],
                "candidate_count": allocation.get("candidate_count", 0),
            }
        return result
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post(
    "/video-generation",
    response_model=VideoGenerationResult,
    dependencies=[Depends(require_operator)],
)
async def generate_video(request: VideoGenerationRequest):
    provider, model, allocation = resolve_media_model(
        request.model, "video_generation", request.min_context_length,
        request.provider, "video_generation",
    )
    if provider_manager.get_provider(provider) is None:
        raise HTTPException(
            status_code=404,
            detail=f"Provider not registered: {provider}",
        )
    try:
        result = await provider_manager.generate_video(
            provider_name=provider,
            model=model,
            prompt=request.prompt,
            negative_prompt=request.negative_prompt,
            num_frames=request.num_frames,
            num_inference_steps=request.num_inference_steps,
            guidance_scale=request.guidance_scale,
            seed=request.seed,
            record_history=request.record_history,
            **({"budget_scope_id": request.budget_scope_id} if request.budget_scope_id else {}),
            **({"paid_execution_authorized": True} if request.paid_execution_authorized else {}),
        )
        if allocation is not None:
            result.metadata["model_selection"] = {
                "method": "capability_allocator",
                "required_capabilities": ["video_generation"],
                "candidate_count": allocation.get("candidate_count", 0),
            }
        return result
    except ProviderExecutionNotAuthorized as error:
        raise HTTPException(status_code=error.http_status_code, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

@router.get("/")
def list_executions(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    provider: str | None = None,
    model_id: str | None = None,
    success: bool | None = None,
    db: Session = Depends(get_db),
    role: str = Depends(require_api_key),
):
    repository = ExecutionHistoryRepository(db)
    principal_id = _history_owner(role)

    records = repository.list(
        limit=limit,
        offset=offset,
        provider=provider,
        model_id=model_id,
        success=success,
        principal_id=principal_id,
    )

    return {
        "count": len(records),
        "total": repository.count(
            provider=provider,
            model_id=model_id,
            success=success,
            principal_id=principal_id,
        ),
        "executions": [
            {
                "id": record.id,
                "provider": record.provider,
                "model_id": record.model_id,
                "success": record.success,
                "prompt": record.prompt,
                "response": record.response,
                "error": record.error,
                "usage": {
                    "prompt_tokens": record.prompt_tokens,
                    "completion_tokens": record.completion_tokens,
                    "total_tokens": record.total_tokens,
                },
                "execution_time_ms": record.execution_time_ms,
                "finish_reason": record.finish_reason,
                "metadata": record.execution_metadata,
                "created_at": record.created_at,
            }
            for record in records
        ],
    }

@router.get("/statistics")
def execution_statistics(
    db: Session = Depends(get_db),
    role: str = Depends(require_api_key),
):
    repository = ExecutionHistoryRepository(db)

    principal_id = _history_owner(role)
    return repository.get_statistics(principal_id=principal_id)


@router.get("/cost-summary")
def execution_cost_summary(
    limit: int = Query(default=10_000, ge=1, le=50_000),
    provider: str | None = None,
    model_id: str | None = None,
    db: Session = Depends(get_db),
    role: str = Depends(require_api_key),
):
    repository = ExecutionHistoryRepository(db)
    principal_id = _history_owner(role)
    return repository.get_cost_summary(
        limit=limit, provider=provider, model_id=model_id, principal_id=principal_id,
    )

@router.get("/performance")
def model_performance(
    provider: str | None = None,
    db: Session = Depends(get_db),
    role: str = Depends(require_api_key),
):
    repository = ExecutionHistoryRepository(db)

    results = repository.get_model_performance(
        provider=provider,
        principal_id=_history_owner(role),
    )

    return {
        "count": len(results),
        "performance": results,
    }

@router.post("/compare")
def compare_models(
    request: ModelComparisonRequest,
    db: Session = Depends(get_db),
    role: str = Depends(require_api_key),
):
    repository = ExecutionHistoryRepository(db)

    results = repository.compare_models(
        model_ids=request.model_ids,
        principal_id=_history_owner(role),
    )

    return {
        "requested_models": request.model_ids,
        "matched_models": len(results),
        "comparison": results,
        "unavailable_models": [
            model_id
            for model_id in request.model_ids
            if not any(
                result["model_id"] == model_id
                for result in results
            )
        ],
    }

@router.get("/{execution_id}")
def get_execution(
    execution_id: int,
    db: Session = Depends(get_db),
    role: str = Depends(require_api_key),
):
    repository = ExecutionHistoryRepository(db)

    principal_id = _history_owner(role)
    record = repository.get_by_id(execution_id, principal_id=principal_id)

    if record is None:
        raise HTTPException(
            status_code=404,
            detail="Execution record not found.",
        )

    return {
        "id": record.id,
        "provider": record.provider,
        "model_id": record.model_id,
        "success": record.success,
        "prompt": record.prompt,
        "response": record.response,
        "error": record.error,
        "usage": {
            "prompt_tokens": record.prompt_tokens,
            "completion_tokens": record.completion_tokens,
            "total_tokens": record.total_tokens,
        },
        "execution_time_ms": record.execution_time_ms,
        "finish_reason": record.finish_reason,
        "metadata": record.execution_metadata,
        "created_at": record.created_at,
    }
