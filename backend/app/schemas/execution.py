from typing import Any, Optional

from pydantic import BaseModel, Field


class ExecutionUsage(BaseModel):
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


class ExecutionRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=512)
    prompt: str = Field(min_length=1, max_length=100000)
    instructions: str | None = Field(default=None, max_length=20000)
    max_output_tokens: int | None = Field(default=None, ge=1, le=100000)
    options: dict[str, Any] | None = None
    record_history: bool = True
    paid_execution_authorized: bool = False
    budget_scope_id: str | None = Field(default=None, min_length=1, max_length=512)


class ExecutionResult(BaseModel):
    success: bool = True

    provider: str
    model_id: str

    response: str

    finish_reason: Optional[str] = None

    usage: ExecutionUsage = Field(
        default_factory=ExecutionUsage
    )

    execution_time_ms: Optional[float] = None

    metadata: dict[str, Any] = Field(
        default_factory=dict
    )

    error: Optional[str] = None


class EmbeddingResult(BaseModel):
    success: bool = True
    provider: str
    model_id: str
    embeddings: list[list[float]] = Field(default_factory=list)
    dimensions: int | None = None
    usage: ExecutionUsage = Field(default_factory=ExecutionUsage)
    execution_time_ms: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class SpeechGenerationResult(BaseModel):
    usage: ExecutionUsage = Field(default_factory=ExecutionUsage)
    success: bool = True
    provider: str
    model_id: str
    audio_base64: str = ""
    mime_type: str | None = None
    audio_bytes: int = 0
    execution_time_ms: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class VideoGenerationResult(BaseModel):
    usage: ExecutionUsage = Field(default_factory=ExecutionUsage)
    success: bool = True
    provider: str
    model_id: str
    video_base64: str = ""
    mime_type: str | None = None
    video_bytes: int = 0
    execution_time_ms: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
