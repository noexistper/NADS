
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator
from app.security.custom_endpoint import validate_custom_api_endpoint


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


class ModelRecord(BaseModel):
    model_id: str
    name: str
    provider: str
    provider_type: ProviderType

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

    api_endpoint: Optional[str] = None

    cost_per_million_input_tokens: Optional[float] = None
    cost_per_million_output_tokens: Optional[float] = None

    tags: list[str] = Field(default_factory=list)


class CustomModelRegistration(BaseModel):
    model_config = {"str_strip_whitespace": True}

    model_id: str = Field(min_length=1, max_length=450)
    name: str = Field(min_length=1, max_length=512)
    api_endpoint: str = Field(min_length=1, max_length=2048)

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
