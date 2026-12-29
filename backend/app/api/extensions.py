import json
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.database.trusted_extension_repository import trusted_extension_repository
from app.security.api_key import get_current_principal_id, require_api_key, require_operator


router = APIRouter(
    prefix="/api/v1/extensions", tags=["Trusted Extensions"],
    dependencies=[Depends(require_api_key)],
)


class ExtensionManifestRequest(BaseModel):
    extension_id: str = Field(min_length=3, max_length=160)
    kind: Literal["provider", "external_agent", "runtime", "artifact_adapter"]
    version: str = Field(min_length=1, max_length=80)
    package_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    provider_name: str | None = Field(default=None, min_length=1, max_length=100)
    protocol: str = Field(min_length=1, max_length=120)
    operations: list[str] = Field(default_factory=list, max_length=80)
    metadata: dict = Field(default_factory=dict)


class ExtensionReviewRequest(BaseModel):
    package_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def _manifest(request: ExtensionManifestRequest) -> dict:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{2,159}", request.extension_id):
        raise HTTPException(status_code=400, detail="Extension ID contains unsupported characters.")
    if request.kind in {"provider", "external_agent"} and not request.provider_name:
        raise HTTPException(status_code=400, detail="Provider and external-agent manifests require a provider identity.")
    if len(set(request.operations)) != len(request.operations) or any(
        not isinstance(item, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,100}", item)
        for item in request.operations
    ):
        raise HTTPException(status_code=400, detail="Operations must be unique bounded protocol identifiers.")
    if request.kind in {"provider", "external_agent"}:
        metadata = request.metadata
        if not isinstance(metadata.get("entrypoint"), str) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]{0,127}", metadata["entrypoint"],
        ):
            raise HTTPException(status_code=400, detail="Provider extension metadata requires a Python class entrypoint.")
        generic = metadata.get("generic_operations", [])
        requirements = metadata.get("operation_capability_requirements", {})
        if (not isinstance(generic, list) or len(generic) > 80
                or any(not isinstance(item, str) or item not in request.operations for item in generic)
                or len(set(generic)) != len(generic)):
            raise HTTPException(status_code=400, detail="Generic operations must be unique manifest operation names.")
        if (not isinstance(requirements, dict) or len(requirements) > 80
                or any(key not in request.operations or (value is not None and not isinstance(value, str))
                       for key, value in requirements.items())):
            raise HTTPException(status_code=400, detail="Operation capability requirements are invalid.")
        scope = metadata.get("execution_scope", "external")
        if not isinstance(scope, str) or scope not in {"local", "external"}:
            raise HTTPException(status_code=400, detail="Provider execution_scope must be local or external.")
        if "managed_connection" in metadata and not isinstance(metadata["managed_connection"], bool):
            raise HTTPException(status_code=400, detail="managed_connection must be boolean.")
        constructor = metadata.get("constructor_kwargs", {})
        if not isinstance(constructor, dict):
            raise HTTPException(status_code=400, detail="constructor_kwargs must be a JSON object.")
    try:
        encoded = json.dumps(request.metadata, allow_nan=False, ensure_ascii=False)
    except (TypeError, ValueError, RecursionError) as error:
        raise HTTPException(status_code=400, detail="Extension metadata must be finite JSON.") from error
    if len(encoded.encode("utf-8")) > 16_384:
        raise HTTPException(status_code=400, detail="Extension metadata exceeds 16 KB.")

    def validate_metadata_depth(value, depth=0):
        if depth > 64:
            raise HTTPException(status_code=400, detail="Extension metadata exceeds the 64-level nesting limit.")
        if isinstance(value, dict):
            for item in value.values():
                validate_metadata_depth(item, depth + 1)
        elif isinstance(value, list):
            for item in value:
                validate_metadata_depth(item, depth + 1)

    validate_metadata_depth(request.metadata)
    if request.kind == "runtime":
        metadata = request.metadata
        name = metadata.get("language")
        image = metadata.get("image")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name):
            raise HTTPException(status_code=400, detail="Runtime metadata requires a lowercase language identifier.")
        if not isinstance(image, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            raise HTTPException(status_code=400, detail="Runtime images must be identified by a local SHA-256 image ID.")
        for field_name in ("source_suffixes", "test_suffixes"):
            values = metadata.get(field_name)
            if not isinstance(values, list) or not values or len(values) > 20 or any(
                not isinstance(value, str) or not re.fullmatch(r"\.[a-zA-Z0-9.*_-]{1,24}", value)
                for value in values
            ):
                raise HTTPException(status_code=400, detail=f"Runtime {field_name} must be a bounded suffix list.")
        command = metadata.get("test_command")
        if not isinstance(command, list) or not 1 <= len(command) <= 20 or any(
            not isinstance(value, str) or not value or len(value) > 128 or "\x00" in value
            for value in command
        ):
            raise HTTPException(status_code=400, detail="Runtime test_command must be a bounded argument list.")
        for field_name, default, minimum, maximum in (
            ("memory_mb", 256, 128, 2048), ("timeout_seconds", 30, 15, 300),
            ("scratch_mb", 32, 16, 512),
        ):
            value = metadata.get(field_name, default)
            if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
                raise HTTPException(status_code=400, detail=f"Runtime {field_name} is outside its safe bound.")
        manifests = metadata.get("manifest_files", [])
        if not isinstance(manifests, list) or len(manifests) > 20 or any(
            not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", value)
            for value in manifests
        ):
            raise HTTPException(status_code=400, detail="Runtime manifest_files are invalid.")
    if request.kind == "artifact_adapter":
        for field_name in ("content_kind", "format", "media_type"):
            value = request.metadata.get(field_name)
            if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_.+-]{1,100}(?:/[a-zA-Z0-9_.+-]{1,100})?", value):
                raise HTTPException(status_code=400, detail=f"Artifact adapter {field_name} is invalid.")
    return request.model_dump()


@router.get("/")
def list_extensions():
    return {"extensions": trusted_extension_repository.list_all()}


@router.get("/{extension_id}/history")
def extension_history(extension_id: str):
    return {"extension_id": extension_id, "events": trusted_extension_repository.history(extension_id)}


@router.post("/", status_code=201, dependencies=[Depends(require_operator)])
def submit_extension(request: ExtensionManifestRequest, actor_role: str = Depends(require_operator)):
    try:
        return trusted_extension_repository.submit(
            _manifest(request), get_current_principal_id() or actor_role,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post("/{extension_id}/trust", dependencies=[Depends(require_operator)])
def trust_extension(extension_id: str, request: ExtensionReviewRequest, actor_role: str = Depends(require_operator)):
    try:
        result = trusted_extension_repository.review(
            extension_id, request.package_sha256,
            get_current_principal_id() or actor_role, trust=True,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="Extension was not found.")
    return result


@router.post("/{extension_id}/revoke", dependencies=[Depends(require_operator)])
def revoke_extension(extension_id: str, request: ExtensionReviewRequest, actor_role: str = Depends(require_operator)):
    try:
        result = trusted_extension_repository.review(
            extension_id, request.package_sha256,
            get_current_principal_id() or actor_role, trust=False,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="Extension was not found.")
    return result
