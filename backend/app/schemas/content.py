import json
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator


class IOFormatContract(BaseModel):
    """Open-vocabulary format declaration for an adapter/model boundary."""

    format: str = Field(min_length=1, max_length=120)
    media_type: str | None = Field(default=None, max_length=120)
    version: str | None = Field(default=None, max_length=40)
    schema_definition: dict[str, Any] | None = None
    max_bytes: int | None = Field(default=None, ge=1, le=1_000_000_000)
    supports_artifact_reference: bool = False

    @field_validator("format")
    @classmethod
    def validate_format(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(character) < 32 for character in value):
            raise ValueError("Format labels must be printable and non-empty.")
        return value


class ArtifactReference(BaseModel):
    """Opaque artifact metadata; it is not itself an authorization grant."""

    artifact_id: str = Field(min_length=1, max_length=256)
    sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    byte_length: int = Field(ge=0, le=1_000_000_000)
    media_type: str = Field(min_length=1, max_length=120)
    format: str = Field(min_length=1, max_length=120)
    provenance: dict[str, Any] = Field(default_factory=dict)


class ContentPart(BaseModel):
    """Versioned content descriptor with bounded inline data or an artifact ref."""

    content_kind: str = Field(min_length=1, max_length=80)
    format: str = Field(min_length=1, max_length=120)
    media_type: str | None = Field(default=None, max_length=120)
    inline_data: Any = None
    artifact: ArtifactReference | None = None
    schema_definition: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_payload(self):
        inline_was_provided = "inline_data" in self.model_fields_set
        # JSON null is a valid inline value. A serialized artifact envelope may
        # also contain inline_data:null beside its artifact reference, which
        # must continue to mean that no inline payload was supplied.
        has_inline = inline_was_provided and (
            self.inline_data is not None or self.artifact is None
        )
        if has_inline == (self.artifact is not None):
            raise ValueError("Provide exactly one of inline_data or artifact.")
        if has_inline:
            try:
                size = len(json.dumps(self.inline_data, ensure_ascii=False).encode("utf-8"))
            except (TypeError, ValueError) as error:
                raise ValueError("Inline content must be JSON-compatible.") from error
            if size > 1_000_000:
                raise ValueError("Inline content exceeds the 1 MB limit; use an artifact reference.")
        return self


class UniversalInputEnvelope(BaseModel):
    contract_version: str = Field(default="1", min_length=1, max_length=40)
    parts: list[ContentPart] = Field(min_length=1, max_length=32)


class UniversalOutputEnvelope(BaseModel):
    contract_version: str = Field(default="1", min_length=1, max_length=40)
    parts: list[ContentPart] = Field(default_factory=list, max_length=32)
