
from enum import Enum
from datetime import datetime, timezone
import re
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator
from app.security.custom_endpoint import validate_custom_api_endpoint
from app.schemas.content import IOFormatContract


class ProviderType(str, Enum):
    LOCAL = "local"
    CLOUD = "cloud"
    HUGGINGFACE = "huggingface"
    CUSTOM = "custom"


class ModelStatus(str, Enum):
    AVAILABLE = "available"
    OFFLINE = "offline"
    DISCOVERED = "discovered"
    DEPLOYED = "deployed"
    ERROR = "error"


class ModelCapabilities(BaseModel):
    model_config = {"extra": "allow"}

    __pydantic_extra__: dict[str, bool] = Field(init=False)

    reasoning: bool = False
    coding: bool = False
    vision: bool = False
    audio: bool = False
    tools: bool = False
    thinking: bool = False
    embeddings: bool = False
    image_generation: bool = False
    video_generation: bool = False


class ModelMetadata(BaseModel):
    context_length: Optional[int] = None
    parameter_size: Optional[str] = None
    quantization: Optional[str] = None
    architecture: Optional[str] = None
    licence: Optional[str] = None
    input_formats: list[str] = Field(default_factory=list)
    output_formats: list[str] = Field(default_factory=list)
    input_contracts: list[IOFormatContract] = Field(default_factory=list)
    output_contracts: list[IOFormatContract] = Field(default_factory=list)


class CapabilityEvidenceDetail(BaseModel):
    model_config = {"extra": "forbid"}

    source: str = Field(min_length=1, max_length=160)
    observed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime | None = None

    @field_validator("source")
    @classmethod
    def validate_source_label(cls, value):
        value = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,159}", value):
            raise ValueError("Capability evidence source must be a bounded provenance label.")
        return value

    @field_validator("observed_at", "expires_at")
    @classmethod
    def require_timezone(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("Capability evidence timestamps must include a timezone.")
        return value


class ModelRecord(BaseModel):
    model_id: str
    name: str
    provider: str
    # Provider types are an open label. ProviderType retains convenient
    # built-in constants, while custom runtimes can use their own values.
    provider_type: str = Field(min_length=1, max_length=100)

    status: ModelStatus = ModelStatus.DISCOVERED

    capabilities: ModelCapabilities = Field(
        default_factory=ModelCapabilities
    )

    metadata: ModelMetadata = Field(
        default_factory=ModelMetadata
    )

    # Preserve provider-specific fields, including fields
    # NADS does not understand yet.
    provider_metadata: dict[str, Any] = Field(
        default_factory=dict
    )

    # Evidence is separate from capability booleans.
    # Allowed values: declared, inferred, verified.
    capability_evidence: dict[str, str] = Field(
        default_factory=dict
    )
    capability_evidence_details: dict[str, CapabilityEvidenceDetail] = Field(default_factory=dict)

    api_endpoint: Optional[str] = None

    cost_per_million_input_tokens: Optional[float] = None
    cost_per_million_output_tokens: Optional[float] = None

    tags: list[str] = Field(default_factory=list)

    def capability_evidence_status(self, capability: str, default: str = "declared",
                                   now: datetime | None = None) -> str:
        status = self.capability_evidence.get(capability, default)
        if status not in {"declared", "inferred", "verified"}:
            return "unknown"
        detail = self.capability_evidence_details.get(capability)
        if detail is not None and detail.expires_at is not None:
            moment = now or datetime.now(timezone.utc)
            if moment >= detail.expires_at:
                return "expired"
        return status


class CustomModelRegistration(BaseModel):
    model_config = {"str_strip_whitespace": True}

    model_id: str = Field(min_length=1, max_length=450)
    name: str = Field(min_length=1, max_length=512)
    api_endpoint: str = Field(min_length=1, max_length=2048)
    capabilities: ModelCapabilities = Field(default_factory=ModelCapabilities)
    input_formats: list[str] = Field(default_factory=list, max_length=40)
    output_formats: list[str] = Field(default_factory=list, max_length=40)
    input_contracts: list[IOFormatContract] = Field(default_factory=list, max_length=40)
    output_contracts: list[IOFormatContract] = Field(default_factory=list, max_length=40)
    cost_per_million_input_tokens: float | None = Field(default=None, ge=0, le=1_000_000)
    cost_per_million_output_tokens: float | None = Field(default=None, ge=0, le=1_000_000)

    @field_validator("model_id")
    @classmethod
    def validate_model_id(cls, model_id: str) -> str:
        if model_id.removeprefix("custom:").strip() == "":
            raise ValueError("Custom model ID must include a model name.")
        return model_id

    @field_validator("api_endpoint")
    @classmethod
    def validate_api_endpoint(cls, endpoint: str) -> str:
        return validate_custom_api_endpoint(endpoint)

    @field_validator("input_formats", "output_formats")
    @classmethod
    def validate_formats(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value or len(value) > 100 for value in normalized):
            raise ValueError("Input/output format labels must contain 1 to 100 characters.")
        return list(dict.fromkeys(normalized))
