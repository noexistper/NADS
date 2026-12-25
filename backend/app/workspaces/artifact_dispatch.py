from __future__ import annotations

import json
import math
import hashlib
import base64
from pathlib import Path
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from app.intelligence.io_compatibility import io_compatibility_evaluator
from app.schemas.content import ArtifactReference, IOFormatContract, UniversalInputEnvelope, UniversalOutputEnvelope
from app.schemas.model import ModelRecord


class ArtifactDispatchError(ValueError):
    pass


class ArtifactDataSharingDenied(PermissionError):
    http_status_code = 403


class ArtifactFormatAdapter(Protocol):
    content_kind: str
    format: str
    media_type: str

    def resolve_input(self, service, workspace_id, part, contract, data_sharing_authorized) -> str: ...
    def validate_contract(self, service, contract, label: str) -> None: ...
    def serialize_output(self, service, response: str, contract) -> bytes: ...


class ArtifactConversionAdapter(Protocol):
    """Preinstalled, explicitly selected byte conversion between typed formats."""

    converter_id: str
    source_content_kind: str
    source_format: str
    target_content_kind: str
    target_format: str
    max_input_bytes: int
    max_output_bytes: int

    def convert(self, content: bytes) -> bytes: ...


class TextArtifactAdapter:
    content_kind = "text"
    format = "text/plain"
    media_type = "text/plain"
    supports_output = True

    def resolve_input(self, service, workspace_id, part, contract, data_sharing_authorized) -> str:
        return service._resolve_text_parts(
            workspace_id, UniversalInputEnvelope(parts=[part]), contract, data_sharing_authorized,
        )

    def validate_contract(self, service, contract, label: str) -> None:
        service._validate_text_schema_definition(
            contract.schema_definition if contract else None, label,
        )

    def serialize_output(self, service, response: str, contract) -> bytes:
        raw = response.encode("utf-8", errors="strict")
        if contract and contract.max_bytes is not None and len(raw) > contract.max_bytes:
            raise ArtifactDispatchError("Provider output exceeds the model contract byte limit.")
        service._validate_text_schema(response, contract.schema_definition if contract else None, "Model output")
        return raw


class DocumentAdapter(TextArtifactAdapter):
    """UTF-8 source and documents are data. Never interpret or render them."""

    def __init__(self, kind, media):
        self.content_kind = kind
        self.format = self.media_type = media

    def resolve_input(self, service, workspace_id, part, contract, data_sharing_authorized):
        if part.media_type not in {None, self.media_type}:
            raise ArtifactDispatchError("Document media type does not match the declared format.")
        if part.artifact:
            if part.artifact.media_type != self.media_type:
                raise ArtifactDispatchError("Document reference has a different media type.")
            raw = service._load_referenced_artifact(workspace_id, part, contract, data_sharing_authorized)
            try:
                value = raw.decode("utf-8")
            except UnicodeError as error:
                raise ArtifactDispatchError("Documents require UTF-8.") from error
        else:
            value = part.inline_data
        if not isinstance(value, str) or not value.strip() or part.schema_definition is not None:
            raise ArtifactDispatchError("Document input must be nonempty text without inline schemas.")
        self.serialize_output(service, value, contract)
        return value


class VectorAdapter:
    content_kind = "embedding"
    format = media_type = "application/vnd.nads.vector+json"
    supports_output = True

    def validate_contract(self, service, contract, label):
        if contract and contract.schema_definition is not None:
            raise ArtifactDispatchError("Vector schemas are not supported.")

    @staticmethod
    def _encode(values, contract):
        if not isinstance(values, list) or not 1 <= len(values) <= 16384 or not all(
            type(v) in (float, int) and abs(v) <= 1e308 and math.isfinite(v) for v in values
        ):
            raise ArtifactDispatchError("Expected one bounded finite embedding vector.")
        raw = json.dumps(values, allow_nan=False, separators=(",", ":")).encode()
        if len(raw) > min(64000, (contract.max_bytes if contract and contract.max_bytes else 64000)):
            raise ArtifactDispatchError("Vector exceeds the handover byte limit.")
        return raw

    def resolve_input(self, service, workspace_id, part, contract, data_sharing_authorized):
        if part.schema_definition or not part.artifact or part.artifact.media_type != self.media_type:
            raise ArtifactDispatchError("Embedding input requires a typed vector artifact.")
        raw = service._load_referenced_artifact(workspace_id, part, contract, data_sharing_authorized)
        if len(raw) > 64000:
            raise ArtifactDispatchError("Vector exceeds the handover byte limit.")
        try:
            values = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError) as error:
            raise ArtifactDispatchError("Invalid vector artifact.") from error
        return self._encode(values, contract).decode()

    def serialize_output(self, service, response, contract):
        if len(response.embeddings) != 1:
            raise ArtifactDispatchError("Expected a single embedding.")
        return self._encode(response.embeddings[0], contract)


class JsonArtifactAdapter:
    content_kind = "structured_data"
    format = "application/json"
    media_type = "application/json"
    supports_output = True

    def resolve_input(self, service, workspace_id, part, contract, data_sharing_authorized) -> str:
        return service._resolve_json_part(workspace_id, part, contract, data_sharing_authorized)

    def validate_contract(self, service, contract, label: str) -> None:
        service._validate_json_schema_definition(
            contract.schema_definition if contract else None, label,
        )

    def serialize_output(self, service, response: str, contract) -> bytes:
        try:
            parsed = json.loads(response)
            raw = json.dumps(parsed, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError, json.JSONDecodeError) as error:
            raise ArtifactDispatchError("Provider output is not valid JSON.") from error
        if contract and contract.max_bytes is not None and len(raw) > contract.max_bytes:
            raise ArtifactDispatchError("Provider output exceeds the model contract byte limit.")
        service._validate_json_schema(parsed, contract.schema_definition if contract else None, "Model output")
        return raw


SPEECH_FORMATS = {"audio/wav": "wav", "audio/mpeg": "mp3", "audio/flac": "flac", "audio/ogg": "opus"}
VIDEO_FORMATS = {"video/mp4", "video/webm"}


class _BinaryMediaArtifactAdapter:
    """Resolve only integrity-checked artifacts; never accept inline binary."""

    def __init__(self, content_kind: str, format_name: str, media_type: str):
        self.content_kind = content_kind
        self.format = format_name
        self.media_type = media_type
        self.supports_output = media_type in SPEECH_FORMATS or media_type in VIDEO_FORMATS

    def resolve_input(self, service, workspace_id, part, contract, data_sharing_authorized):
        raw = service._load_referenced_artifact(
            workspace_id, part, contract, data_sharing_authorized,
        )
        if self.content_kind == "image":
            return f"data:{self.media_type};base64,{base64.b64encode(raw).decode('ascii')}"
        return raw

    def validate_contract(self, service, contract, label):
        if contract and contract.schema_definition is not None:
            raise ArtifactDispatchError(f"Binary {label.lower()} does not support inline JSON Schema conversion.")
        if contract and contract.media_type not in {None, self.media_type}:
            raise ArtifactDispatchError(f"Binary {label.lower()} media type does not match the adapter.")

    def serialize_output(self, service, response, contract):
        from app.database.artifact_repository import MAX_ARTIFACT_BYTES

        data = getattr(response, f"{self.content_kind}_base64", "")
        size = getattr(response, f"{self.content_kind}_bytes", 0)
        limit = min(MAX_ARTIFACT_BYTES, contract.max_bytes if contract and contract.max_bytes else MAX_ARTIFACT_BYTES)
        if (response.mime_type != self.media_type or not isinstance(data, str)
                or not 0 < size <= limit or len(data) != 4 * ((size + 2) // 3)):
            raise ArtifactDispatchError("Generated media violates the declared format or size limit.")
        try:
            raw = base64.b64decode(data, validate=True)
        except ValueError:
            raise ArtifactDispatchError("Invalid encoded media output.") from None
        signatures = {
            "audio/wav": raw.startswith(b"RIFF") and raw[8:12] == b"WAVE",
            "audio/mpeg": raw.startswith(b"ID3") or (len(raw) >= 2 and raw[0] == 255 and raw[1] & 224 == 224),
            "audio/flac": raw.startswith(b"fLaC"),
            "audio/ogg": raw.startswith(b"OggS"),
            "video/mp4": raw[4:8] == b"ftyp" and len(raw) >= 12,
            "video/webm": raw.startswith(b"\x1aE\xdf\xa3"),
        }
        if len(raw) != size or not signatures.get(self.media_type):
            raise ArtifactDispatchError("Generated media length or signature mismatch.")
        return raw


class ArtifactDispatchService:
    """Dispatch only formats explicitly declared by a model and adapter path."""

    def __init__(
        self, artifacts: Any, providers: Any,
        adapters: list[ArtifactFormatAdapter] | None = None,
        converters: list[ArtifactConversionAdapter] | None = None,
    ):
        self.artifacts = artifacts
        self.providers = providers
        self._adapters: dict[tuple[str, str], ArtifactFormatAdapter] = {}
        self._trusted_bindings: dict[tuple[str, str], tuple[str, str, str]] = {}
        self._converters: dict[str, ArtifactConversionAdapter] = {}
        built_ins = [TextArtifactAdapter(), JsonArtifactAdapter(), VectorAdapter(),
                     DocumentAdapter("document", "text/markdown"), DocumentAdapter("code", "text/x-source")]
        if adapters is None:
            built_ins.extend(
                _BinaryMediaArtifactAdapter("image", media, media)
                for media in ("image/png", "image/jpeg", "image/webp")
            )
            built_ins.extend(
                _BinaryMediaArtifactAdapter("audio", media, media)
                for media in ("audio/flac", "audio/mp4", "audio/mpeg", "audio/ogg", "audio/wav", "audio/webm")
            )
            built_ins.extend(_BinaryMediaArtifactAdapter("video", media, media) for media in VIDEO_FORMATS)
        for adapter in adapters if adapters is not None else built_ins:
            self.register_adapter(adapter)
        for converter in converters or []:
            self.register_conversion_adapter(converter)

    def register_conversion_adapter(self, converter: ArtifactConversionAdapter) -> None:
        """Register already-installed conversion code; this never loads packages."""
        fields = (
            "converter_id", "source_content_kind", "source_format",
            "target_content_kind", "target_format",
        )
        if any(
            not isinstance(getattr(converter, field, None), str)
            or not getattr(converter, field).strip()
            or len(getattr(converter, field)) > (128 if field == "converter_id" else 120)
            for field in fields
        ):
            raise ValueError("Artifact converters require non-empty identity and typed source/target labels.")
        if converter.converter_id in self._converters:
            raise ValueError("An artifact converter with this identity is already registered.")
        if not callable(getattr(converter, "convert", None)):
            raise ValueError("Artifact converters must implement convert(bytes).")
        from app.database.artifact_repository import MAX_ARTIFACT_BYTES
        for field in ("max_input_bytes", "max_output_bytes"):
            value = getattr(converter, field, None)
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_ARTIFACT_BYTES:
                raise ValueError("Artifact converter byte limits must be within the artifact storage limit.")
        if (converter.source_content_kind, converter.source_format) == (
            converter.target_content_kind, converter.target_format,
        ):
            raise ValueError("Artifact converters must change the typed format.")
        if self._adapters.get((converter.source_content_kind, converter.source_format)) is None:
            raise ValueError("Artifact converter source requires a registered format adapter.")
        if self._adapters.get((converter.target_content_kind, converter.target_format)) is None:
            raise ValueError("Artifact converter target requires a registered format adapter.")
        self._converters[converter.converter_id] = converter

    def _convert_handover_artifact(
        self, *, workspace_id: str, reference: ArtifactReference,
        source_kind: str, converter_id: str, target_contract,
        data_sharing_authorized: bool,
    ) -> dict[str, Any]:
        if not data_sharing_authorized:
            raise ArtifactDataSharingDenied("Artifact conversion requires explicit data-sharing authorization.")
        converter = self._converters.get(converter_id)
        if converter is None:
            raise ArtifactDispatchError("Requested artifact conversion is not registered.")
        if (converter.source_content_kind, converter.source_format) != (source_kind, reference.format):
            raise ArtifactDispatchError("Registered artifact conversion source does not match the dependency output.")
        source_contract = IOFormatContract(
            format=reference.format, media_type=reference.media_type,
            max_bytes=converter.max_input_bytes, supports_artifact_reference=True,
        )
        source_part = type("ArtifactPart", (), {
            "artifact": reference, "media_type": reference.media_type, "format": reference.format,
        })()
        raw = self._load_referenced_artifact(
            workspace_id, source_part, source_contract, data_sharing_authorized,
        )
        try:
            converted = converter.convert(raw)
        except Exception as error:
            raise ArtifactDispatchError("Registered artifact conversion failed.") from error
        if not isinstance(converted, bytes) or not converted:
            raise ArtifactDispatchError("Artifact conversion must return non-empty bytes.")
        if len(converted) > converter.max_output_bytes:
            raise ArtifactDispatchError("Converted artifact exceeds the registered output byte limit.")
        target = self._adapter_for(converter.target_content_kind, converter.target_format)
        if target_contract is None or not target_contract.supports_artifact_reference:
            raise ArtifactDispatchError("Target model does not declare artifact-reference input for the converted format.")
        if target_contract.media_type not in {None, target.media_type}:
            raise ArtifactDispatchError("Converted artifact media type does not satisfy the target model contract.")
        if target_contract.max_bytes is not None and len(converted) > target_contract.max_bytes:
            raise ArtifactDispatchError("Converted artifact exceeds the target model byte limit.")
        target.validate_contract(self, target_contract, "Converted model input")
        converted_ref = self.artifacts.create(
            workspace_id, converted, target.media_type, target.format,
            {
                "conversion_id": converter.converter_id,
                "source_artifact_sha256": reference.sha256,
                "source_format": reference.format,
                "target_format": target.format,
            },
        )
        return {
            "content_kind": target.content_kind, "format": target.format,
            "media_type": target.media_type, "artifact": converted_ref.model_dump(mode="json"),
        }

    def register_adapter(self, adapter: ArtifactFormatAdapter) -> None:
        key = (adapter.content_kind, adapter.format)
        if not all(isinstance(value, str) and value.strip() for value in key):
            raise ValueError("Artifact adapters require non-empty content_kind and format labels.")
        if key in self._adapters:
            raise ValueError(f"An artifact adapter is already registered for {key[0]}:{key[1]}.")
        if not all(callable(getattr(adapter, name, None)) for name in (
            "resolve_input", "validate_contract", "serialize_output",
        )):
            raise ValueError("Artifact adapters must implement input resolution, contract validation and output serialization.")
        self._adapters[key] = adapter

    def _load_referenced_artifact(self, workspace_id, part, contract, data_sharing_authorized) -> bytes:
        if part.artifact is None:
            raise ArtifactDispatchError("Binary input must be an opaque workspace artifact reference.")
        if contract is None or not contract.supports_artifact_reference:
            raise ArtifactDispatchError("Model input contract does not allow artifact references.")
        if not data_sharing_authorized:
            raise ArtifactDataSharingDenied(
                "Artifact-backed data requires explicit per-dispatch sharing authorization."
            )
        stored = self.artifacts.get(workspace_id, part.artifact.artifact_id)
        if stored is None:
            raise ArtifactDispatchError("Input artifact was not found in this workspace.")
        content = stored.get("content")
        if not isinstance(content, bytes):
            raise ArtifactDispatchError("Stored artifact content is not a byte sequence.")
        if (
            stored["sha256"].casefold() != part.artifact.sha256.casefold()
            or hashlib.sha256(content).hexdigest().casefold() != part.artifact.sha256.casefold()
            or stored["byte_length"] != part.artifact.byte_length
            or len(content) != part.artifact.byte_length
            or stored["media_type"] != part.artifact.media_type
            or stored["format"] != part.artifact.format
            or part.media_type not in {None, stored["media_type"]}
            or stored["format"] != part.format
        ):
            raise ArtifactDispatchError("Input artifact reference does not match stored metadata.")
        if contract.media_type and stored["media_type"] != contract.media_type:
            raise ArtifactDispatchError("Input artifact media type does not match the model contract.")
        if contract.max_bytes is not None and len(content) > contract.max_bytes:
            raise ArtifactDispatchError("Input artifact exceeds the model contract byte limit.")
        return content

    def register_trusted_extension(self, extension_id: str, adapter: ArtifactFormatAdapter, package_source_path: str) -> dict[str, Any]:
        """Register preloaded adapter code only when its exact digest was trusted."""
        from app.database.trusted_extension_repository import trusted_extension_repository

        manifest = trusted_extension_repository.get(extension_id)
        if manifest is None or manifest.get("state") != "trusted" or manifest.get("kind") != "artifact_adapter":
            raise ValueError("Artifact adapter extension is not explicitly trusted and active.")
        try:
            source_path = Path(package_source_path).resolve(strict=True)
            import inspect
            if Path(inspect.getfile(type(adapter))).resolve(strict=True) != source_path:
                raise ValueError
            if not source_path.is_file() or source_path.stat().st_size > 16_777_216:
                raise ValueError
            digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
        except (OSError, TypeError, ValueError, RuntimeError):
            raise ValueError("Artifact adapter source could not be verified.") from None
        metadata = manifest.get("metadata") or {}
        if digest != manifest.get("package_sha256"):
            raise ValueError("Artifact adapter digest does not match the trusted manifest.")
        if any(getattr(adapter, field, None) != metadata.get(field) for field in ("content_kind", "format", "media_type")):
            raise ValueError("Artifact adapter formats do not match the trusted manifest.")
        key = (adapter.content_kind, adapter.format)
        self.register_adapter(adapter)
        self._trusted_bindings[key] = (extension_id, digest, str(source_path))
        return {"extension_id": extension_id, "content_kind": key[0], "format": key[1], "state": "active"}

    def _adapter_for(self, content_kind: str, format_name: str) -> ArtifactFormatAdapter:
        key = (content_kind, format_name)
        binding = self._trusted_bindings.get(key)
        if binding is not None:
            from app.database.trusted_extension_repository import trusted_extension_repository
            extension_id, digest, source_path_value = binding
            manifest = trusted_extension_repository.get(extension_id)
            try:
                source_path = Path(source_path_value)
                source_valid = (
                    source_path.is_file() and not source_path.is_symlink()
                    and source_path.stat().st_size <= 16_777_216
                    and hashlib.sha256(source_path.read_bytes()).hexdigest() == digest
                )
            except OSError:
                source_valid = False
            if (manifest is None or manifest.get("state") != "trusted"
                    or manifest.get("package_sha256") != digest or not source_valid):
                raise ArtifactDispatchError("Trusted artifact adapter approval is missing or revoked.")
        adapter = self._adapters.get(key)
        if adapter is None:
            raise ArtifactDispatchError(
                f"No registered dispatch adapter supports {content_kind}:{format_name}."
            )
        return adapter

    @staticmethod
    def _validate_text_schema_definition(schema: dict[str, Any] | None, label: str) -> None:
        if schema is None:
            return
        if not isinstance(schema, dict):
            raise ArtifactDispatchError(f"{label} schema must be a JSON object.")
        supported = {"type", "const", "enum", "minLength", "maxLength"}
        unsupported = set(schema) - supported
        if unsupported:
            raise ArtifactDispatchError(
                f"{label} schema contains unsupported keywords: {', '.join(sorted(unsupported))}."
            )
        if schema.get("type", "string") != "string":
            raise ArtifactDispatchError(f"{label} text adapter supports only JSON Schema type string.")
        minimum = schema.get("minLength", 0)
        maximum = schema.get("maxLength")
        if (
            isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 0
            or (maximum is not None and (isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < minimum))
        ):
            raise ArtifactDispatchError(f"{label} string length constraints are invalid.")
        if "const" in schema and not isinstance(schema["const"], str):
            raise ArtifactDispatchError(f"{label} string constant must be text.")
        if "enum" in schema:
            values = schema["enum"]
            if not isinstance(values, list) or any(not isinstance(item, str) for item in values):
                raise ArtifactDispatchError(f"{label} string enum must contain only strings.")

    @staticmethod
    def _validate_json_schema_definition(schema: dict[str, Any] | None, label: str) -> None:
        """Validate a deliberately bounded JSON Schema subset before dispatch."""
        if schema is None:
            return
        allowed = {
            "type", "const", "enum", "minimum", "maximum", "minLength", "maxLength",
            "minItems", "maxItems", "items", "properties", "required", "additionalProperties",
        }
        try:
            encoded = json.dumps(schema, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        except (TypeError, ValueError) as error:
            raise ArtifactDispatchError(f"{label} schema must contain finite JSON values.") from error
        if len(encoded.encode("utf-8")) > 16_384:
            raise ArtifactDispatchError(f"{label} schema exceeds the 16 KB limit.")

        def check(node: Any, depth: int) -> None:
            if depth > 8 or not isinstance(node, dict):
                raise ArtifactDispatchError(f"{label} schema must be an object with nesting no deeper than eight.")
            if any(not isinstance(key, str) for key in node):
                raise ArtifactDispatchError(f"{label} schema keyword names must be strings.")
            unsupported = set(node) - allowed
            if unsupported:
                raise ArtifactDispatchError(
                    f"{label} schema contains unsupported keywords: {', '.join(sorted(unsupported))}."
                )
            kind = node.get("type")
            if kind is not None and (not isinstance(kind, str) or kind not in {"null", "boolean", "number", "integer", "string", "array", "object"}):
                raise ArtifactDispatchError(f"{label} schema uses an unsupported JSON type.")
            for key in ("minimum", "maximum"):
                value = node.get(key)
                if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                    raise ArtifactDispatchError(f"{label} schema {key} must be a finite number.")
            for low_key, high_key in (("minimum", "maximum"), ("minLength", "maxLength"), ("minItems", "maxItems")):
                low, high = node.get(low_key), node.get(high_key)
                if low_key != "minimum":
                    for value in (low, high):
                        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
                            raise ArtifactDispatchError(f"{label} schema {low_key}/{high_key} bounds are invalid.")
                if low is not None and high is not None and low > high:
                    raise ArtifactDispatchError(f"{label} schema {low_key} cannot exceed {high_key}.")
            if "enum" in node and (not isinstance(node["enum"], list) or not 1 <= len(node["enum"]) <= 100):
                raise ArtifactDispatchError(f"{label} schema enum must contain between one and 100 values.")
            if "required" in node:
                required = node["required"]
                if not isinstance(required, list) or len(required) > 64 or any(not isinstance(item, str) for item in required):
                    raise ArtifactDispatchError(f"{label} schema required must contain at most 64 property names.")
            if "properties" in node:
                properties = node["properties"]
                if not isinstance(properties, dict) or len(properties) > 64 or any(not isinstance(key, str) for key in properties):
                    raise ArtifactDispatchError(f"{label} schema properties must be an object with at most 64 names.")
                for child in properties.values():
                    check(child, depth + 1)
                if any(key not in properties for key in node.get("required", [])):
                    raise ArtifactDispatchError(f"{label} schema required names must be declared in properties.")
            elif node.get("required"):
                raise ArtifactDispatchError(f"{label} schema required needs a properties declaration.")
            if "items" in node:
                check(node["items"], depth + 1)
            if "additionalProperties" in node and type(node["additionalProperties"]) is not bool:
                raise ArtifactDispatchError(f"{label} schema additionalProperties must be boolean.")

        check(schema, 0)

    @classmethod
    def _validate_json_schema(cls, value: Any, schema: dict[str, Any] | None, label: str) -> None:
        cls._validate_json_schema_definition(schema, label)
        if schema is None:
            return
        kind = schema.get("type")
        checks = {
            "null": value is None,
            "boolean": type(value) is bool,
            "number": type(value) in (int, float) and math.isfinite(value),
            "integer": type(value) is int,
            "string": isinstance(value, str),
            "array": isinstance(value, list),
            "object": isinstance(value, dict),
        }
        if kind and not checks[kind]:
            raise ArtifactDispatchError(f"{label} does not satisfy JSON Schema type {kind}.")
        if "const" in schema and value != schema["const"]:
            raise ArtifactDispatchError(f"{label} does not match its JSON Schema constant.")
        if "enum" in schema and value not in schema["enum"]:
            raise ArtifactDispatchError(f"{label} is not an allowed JSON Schema enum value.")
        if type(value) in (int, float):
            if "minimum" in schema and value < schema["minimum"]:
                raise ArtifactDispatchError(f"{label} is below its JSON Schema minimum.")
            if "maximum" in schema and value > schema["maximum"]:
                raise ArtifactDispatchError(f"{label} exceeds its JSON Schema maximum.")
        if isinstance(value, str):
            if "minLength" in schema and len(value) < schema["minLength"]:
                raise ArtifactDispatchError(f"{label} is shorter than its JSON Schema minLength.")
            if "maxLength" in schema and len(value) > schema["maxLength"]:
                raise ArtifactDispatchError(f"{label} exceeds its JSON Schema maxLength.")
        if isinstance(value, list):
            if "minItems" in schema and len(value) < schema["minItems"]:
                raise ArtifactDispatchError(f"{label} has fewer items than its JSON Schema minItems.")
            if "maxItems" in schema and len(value) > schema["maxItems"]:
                raise ArtifactDispatchError(f"{label} exceeds its JSON Schema maxItems.")
            if "items" in schema:
                for item in value:
                    cls._validate_json_schema(item, schema["items"], label)
        if isinstance(value, dict):
            properties = schema.get("properties", {})
            missing = set(schema.get("required", [])) - value.keys()
            if missing:
                raise ArtifactDispatchError(f"{label} is missing required JSON Schema properties.")
            if schema.get("additionalProperties") is False and set(value) - set(properties):
                raise ArtifactDispatchError(f"{label} contains undeclared JSON Schema properties.")
            for key, child_schema in properties.items():
                if key in value:
                    cls._validate_json_schema(value[key], child_schema, f"{label}.{key}")

    @classmethod
    def _validate_text_schema(cls, value: str, schema: dict[str, Any] | None, label: str) -> None:
        cls._validate_text_schema_definition(schema, label)
        if schema is None:
            return
        minimum = schema.get("minLength", 0)
        maximum = schema.get("maxLength")
        if len(value) < minimum or (maximum is not None and len(value) > maximum):
            raise ArtifactDispatchError(f"{label} does not satisfy its string length constraints.")
        if "const" in schema and value != schema["const"]:
            raise ArtifactDispatchError(f"{label} does not match its string constant.")
        if "enum" in schema:
            values = schema["enum"]
            if value not in values:
                raise ArtifactDispatchError(f"{label} is not an allowed string enum value.")

    @staticmethod
    def _contract(model: ModelRecord, direction: str, format_name: str):
        contracts = getattr(model.metadata, f"{direction}_contracts", [])
        return next((contract for contract in contracts if contract.format == format_name), None)

    def _resolve_text_parts(
        self,
        workspace_id: str,
        envelope: UniversalInputEnvelope,
        input_contract,
        data_sharing_authorized: bool,
    ) -> str:
        contents = []
        for part in envelope.parts:
            if part.content_kind != "text" or part.format != "text/plain":
                raise ArtifactDispatchError(
                    f"No registered dispatch adapter supports {part.content_kind}:{part.format}."
                )
            if part.artifact is not None:
                if input_contract is None or not input_contract.supports_artifact_reference:
                    raise ArtifactDispatchError("Model input contract does not allow artifact references.")
                if part.artifact.format != part.format:
                    raise ArtifactDispatchError("Input part format does not match its artifact reference.")
                if not data_sharing_authorized:
                    raise ArtifactDataSharingDenied(
                        "Artifact-backed data requires explicit per-dispatch sharing authorization."
                    )
                stored = self.artifacts.get(workspace_id, part.artifact.artifact_id)
                if stored is None:
                    raise ArtifactDispatchError("Input artifact was not found in this workspace.")
                if (
                    stored["sha256"].casefold() != part.artifact.sha256.casefold()
                    or stored["byte_length"] != part.artifact.byte_length
                    or stored["media_type"] != part.artifact.media_type
                    or stored["format"] != part.artifact.format
                ):
                    raise ArtifactDispatchError("Input artifact reference does not match stored metadata.")
                raw = stored["content"]
                if stored["media_type"] != "text/plain":
                    raise ArtifactDispatchError("The text adapter accepts only text/plain artifacts.")
                if input_contract.media_type and stored["media_type"] != input_contract.media_type:
                    raise ArtifactDispatchError("Input artifact media type does not match the model contract.")
                if input_contract.max_bytes is not None and len(raw) > input_contract.max_bytes:
                    raise ArtifactDispatchError("Input artifact exceeds the model contract byte limit.")
                try:
                    value = raw.decode("utf-8", errors="strict")
                except UnicodeDecodeError as error:
                    raise ArtifactDispatchError("Text artifact is not valid UTF-8.") from error
            else:
                if not isinstance(part.inline_data, str):
                    raise ArtifactDispatchError("The text adapter requires string inline_data.")
                value = part.inline_data
                encoded_length = len(value.encode("utf-8"))
                if input_contract and input_contract.max_bytes is not None and encoded_length > input_contract.max_bytes:
                    raise ArtifactDispatchError("Inline input exceeds the model contract byte limit.")
            if input_contract and input_contract.media_type and part.media_type and part.media_type != input_contract.media_type:
                raise ArtifactDispatchError("Input part media type does not match the model contract.")
            self._validate_text_schema(value, input_contract.schema_definition if input_contract else None, "Model input")
            self._validate_text_schema(value, part.schema_definition, "Input part")
            contents.append(value)
        return "\n\n".join(contents)

    def _resolve_json_part(
        self,
        workspace_id: str,
        part,
        input_contract,
        data_sharing_authorized: bool,
    ) -> str:
        if part.content_kind != "structured_data" or part.format != "application/json":
            raise ArtifactDispatchError("The JSON adapter requires structured_data:application/json.")
        if input_contract and input_contract.media_type not in {None, "application/json"}:
            raise ArtifactDispatchError("JSON input media type does not match the model contract.")
        self._validate_json_schema_definition(
            input_contract.schema_definition if input_contract else None, "Model input",
        )
        self._validate_json_schema_definition(part.schema_definition, "Input part")
        if part.media_type not in {None, "application/json"}:
            raise ArtifactDispatchError("JSON input part must use the application/json media type.")

        if part.artifact is not None:
            if input_contract is None or not input_contract.supports_artifact_reference:
                raise ArtifactDispatchError("Model input contract does not allow artifact references.")
            if not data_sharing_authorized:
                raise ArtifactDataSharingDenied(
                    "Artifact-backed data requires explicit per-dispatch sharing authorization."
                )
            stored = self.artifacts.get(workspace_id, part.artifact.artifact_id)
            if stored is None:
                raise ArtifactDispatchError("Input artifact was not found in this workspace.")
            if (
                stored["sha256"].casefold() != part.artifact.sha256.casefold()
                or stored["byte_length"] != part.artifact.byte_length
                or stored["media_type"] != part.artifact.media_type
                or stored["format"] != part.artifact.format
            ):
                raise ArtifactDispatchError("Input artifact reference does not match stored metadata.")
            if stored["media_type"] != "application/json" or stored["format"] != "application/json":
                raise ArtifactDispatchError("The JSON adapter accepts only application/json artifacts.")
            raw = stored["content"]
            if input_contract.max_bytes is not None and len(raw) > input_contract.max_bytes:
                raise ArtifactDispatchError("Input artifact exceeds the model contract byte limit.")
            try:
                value = json.loads(raw.decode("utf-8", errors="strict"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise ArtifactDispatchError("JSON artifact is not valid UTF-8 JSON.") from error
        else:
            value = part.inline_data

        self._validate_json_schema(value, input_contract.schema_definition if input_contract else None, "Model input")
        self._validate_json_schema(value, part.schema_definition, "Input part")

        try:
            encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        except (TypeError, ValueError) as error:
            raise ArtifactDispatchError("JSON input is not finite JSON data.") from error
        if input_contract and input_contract.max_bytes is not None and len(encoded.encode("utf-8")) > input_contract.max_bytes:
            raise ArtifactDispatchError("Inline input exceeds the model contract byte limit.")
        return encoded

    def check_operation(self, model, input_kinds, output_kind, output_format, voice=None):
        provider = self.providers.get_provider(model.provider)
        if provider is None:
            raise ArtifactDispatchError("Model provider has no registered execution adapter.")
        if output_kind == "embedding":
            if (input_kinds != ["text"] or not model.capabilities.embeddings
                    or model.capability_evidence.get("embeddings", "declared") not in {"declared", "verified"}
                    or "embeddings" not in provider.adapter_contract().get("operations", [])):
                raise ArtifactDispatchError("Embedding generation requires one text input and declared embedding support.")
        if "video" in input_kinds:
            raise ArtifactDispatchError("No video input operation is registered.")
        if output_kind in {"audio", "video"}:
            if input_kinds != ["text"]:
                raise ArtifactDispatchError("Media generation requires exactly one text input.")
            operation = "speech_generation" if output_kind == "audio" else "video_generation"
            if output_kind == "audio" and (output_format not in SPEECH_FORMATS or not voice or not voice.strip()):
                raise ArtifactDispatchError("Speech generation requires a supported output format and explicit voice.")
            if (not getattr(model.capabilities, operation, False)
                    or model.capability_evidence.get(operation, "declared") not in {"declared", "verified"}
                    or operation not in provider.adapter_contract().get("operations", [])):
                raise ArtifactDispatchError(f"Model and provider must declare {operation}.")
        elif voice is not None:
            raise ArtifactDispatchError("Voice applies only to speech generation.")
        if "audio" in input_kinds:
            if input_kinds != ["audio"] or output_kind != "text":
                raise ArtifactDispatchError("Audio transcription requires a single audio input and text output.")
            if not model.capabilities.audio or model.capability_evidence.get("audio", "declared") not in {"declared", "verified"}:
                raise ArtifactDispatchError("Audio transcription requires a declared or verified audio capability.")
            if "audio_transcription" not in provider.adapter_contract().get("operations", []):
                raise ArtifactDispatchError("Model provider adapter does not implement audio transcription.")
        if "image" in input_kinds:
            if not model.capabilities.vision or model.capability_evidence.get("vision", "declared") not in {"declared", "verified"}:
                raise ArtifactDispatchError("Image input requires a declared or verified vision capability.")
            if not provider.adapter_contract().get("image_input"):
                raise ArtifactDispatchError("Model provider adapter does not implement image input.")

    async def dispatch(
        self,
        *,
        workspace_id: str,
        project_id: str | None = None,
        model: ModelRecord,
        envelope: UniversalInputEnvelope,
        instructions: str | None = None,
        max_output_tokens: int = 2048,
        data_sharing_authorized: bool = False,
        paid_execution_authorized: bool = False,
        output_format: str = "text/plain",
        output_content_kind: str | None = None,
        expected_output_sha256: str | None = None,
        voice: str | None = None,
        record_history: bool = True,
        preflight: bool = False,
    ) -> dict[str, Any]:
        requested_formats = [part.format for part in envelope.parts]
        output_adapters = [
            adapter for (kind, fmt), adapter in self._adapters.items()
            if fmt == output_format and getattr(adapter, "supports_output", True)
            and (output_content_kind is None or kind == output_content_kind)
        ]
        if len(output_adapters) != 1:
            raise ArtifactDispatchError(f"Output format {output_format} has no unique registered dispatch adapter.")
        output_adapter = self._adapter_for(output_adapters[0].content_kind, output_format)
        compatibility = io_compatibility_evaluator.evaluate(model, requested_formats, [output_format])
        if compatibility["state"] != "compatible":
            raise ArtifactDispatchError(
                f"Model I/O contract is {compatibility['state']}; dispatch requires explicit compatible declarations."
            )
        output_contract = self._contract(model, "output", output_format)
        for part in envelope.parts:
            input_contract = self._contract(model, "input", part.format)
            adapter = self._adapter_for(part.content_kind, part.format)
            if input_contract and input_contract.media_type not in {None, adapter.media_type}:
                raise ArtifactDispatchError(
                    f"The {part.format} dispatch adapter cannot satisfy the model input media type."
                )
            adapter.validate_contract(self, input_contract, "Model input")
        expected_output_media = output_adapter.media_type
        if output_contract and output_contract.media_type not in {None, expected_output_media}:
            raise ArtifactDispatchError("Output format does not match the model output media type.")
        output_adapter.validate_contract(self, output_contract, "Model output")
        prompt_parts = []
        image_data_urls = []
        audio_parts = []
        for part in envelope.parts:
            input_contract = self._contract(model, "input", part.format)
            adapter = self._adapter_for(part.content_kind, part.format)
            content = adapter.resolve_input(
                self, workspace_id, part, input_contract, data_sharing_authorized,
            )
            if adapter.content_kind == "image":
                image_data_urls.append(content)
            elif adapter.content_kind == "audio":
                audio_parts.append((adapter, content))
            else:
                prompt_parts.append(content if adapter.content_kind == "text" else f"{adapter.content_kind} input ({adapter.format}):\n{content}")
        prompt = "\n\n".join(prompt_parts)
        if audio_parts and (len(audio_parts) != 1 or image_data_urls or prompt_parts):
            raise ArtifactDispatchError("Audio transcription requires one audio artifact without mixed input parts.")
        if image_data_urls and not prompt and instructions:
            prompt, instructions = instructions, None
        if not audio_parts and not prompt.strip():
            raise ArtifactDispatchError("Dispatch input must contain non-whitespace text.")
        kind = output_adapter.content_kind
        self.check_operation(model, [part.content_kind for part in envelope.parts], kind, output_format, voice)
        if kind in {"audio", "video"} and (len(prompt) > 10000 or instructions):
            raise ArtifactDispatchError("Media generation takes up to 10,000 text characters without extra instructions.")
        if kind == "embedding" and (instructions or len(prompt) > 10000):
            raise ArtifactDispatchError("Embedding takes up to 10,000 characters without instructions.")
        if preflight:
            return compatibility
        common = dict(provider_name=model.provider, model=model.model_id, record_history=record_history,
                      paid_execution_authorized=paid_execution_authorized,
                      budget_scope_id=project_id or workspace_id)
        if kind == "embedding":
            execution = await self.providers.embed(**common, inputs=[prompt])
        elif kind == "audio":
            execution = await self.providers.synthesize_speech(
                **common, text=prompt, voice=voice, response_format=SPEECH_FORMATS[output_format],
            )
        elif kind == "video":
            execution = await self.providers.generate_video(**common, prompt=prompt)
        elif audio_parts:
            audio_adapter, audio = audio_parts[0]
            execution = await self.providers.transcribe_audio(
                **common, audio=audio, mime_type=audio_adapter.media_type,
            )
        else:
            execution = await self.providers.generate(
                **common, prompt=prompt, instructions=instructions, max_output_tokens=max_output_tokens,
                **({"image_data_urls": image_data_urls} if image_data_urls else {}),
            )
        if not execution.success:
            raise ArtifactDispatchError("Provider execution did not produce a successful result.")
        output_media_type = expected_output_media
        output_content_kind = output_adapter.content_kind
        output_adapter = self._adapter_for(kind, output_format)
        response = output_adapter.serialize_output(
            self, execution if kind in {"audio", "video", "embedding"} else execution.response, output_contract,
        )
        digest = hashlib.sha256(response).hexdigest()
        if expected_output_sha256 is not None and digest != expected_output_sha256:
            raise ArtifactDispatchError("Provider output failed reference digest verification.")
        reference = self.artifacts.create(
            workspace_id,
            response,
            output_media_type,
            output_format,
            {
                "provider": execution.provider,
                "model_id": execution.model_id,
                "input_formats": requested_formats,
                "input_content_kinds": [part.content_kind for part in envelope.parts],
                "input_conversion": "artifact_to_data_url" if image_data_urls else "artifact_to_provider_bytes" if audio_parts else "declared_text_or_json_transport",
                "authorization": execution.metadata.get("authorization", {}),
            },
        )
        output = UniversalOutputEnvelope(parts=[{
            "content_kind": output_content_kind,
            "format": output_format,
            "media_type": output_media_type,
            "artifact": reference.model_dump(mode="json"),
        }])
        return {
            "provider": execution.provider,
            "model_id": model.model_id,
            "reported_model_id": execution.model_id,
            "success": execution.success,
            "usage": execution.usage.model_dump(mode="json"),
            "cost": execution.metadata.get("cost"),
            "execution_time_ms": execution.execution_time_ms,
            "compatibility": compatibility,
            "output": output.model_dump(mode="json"),
        }

    async def dispatch_pipeline(
        self,
        *,
        workspace_id: str,
        project_id: str | None = None,
        models: list[ModelRecord],
        envelope: UniversalInputEnvelope,
        instructions: list[str | None] | None = None,
        voices: list[str | None] | None = None,
        output_formats: list[str] | None = None,
        output_content_kinds: list[str] | None = None,
        stage_dependencies: list[list[int]] | None = None,
        handover_conversions: list[dict[int, str]] | None = None,
        expected_hashes: list[str | None] | None = None,
        agreement_required: list[bool] | None = None,
        max_output_tokens: int = 2048,
        data_sharing_authorized: bool = False,
        paid_execution_authorized: bool = False,
        completed_stages: list[dict[str, Any]] | None = None,
        on_stage_completed: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
    ) -> dict[str, Any]:
        """Run a bounded typed model DAG, handing stages only persisted artifact refs."""
        count = len(models)
        if not 2 <= count <= 8:
            raise ArtifactDispatchError("A model handover pipeline requires between 2 and 8 stages.")
        if not data_sharing_authorized:
            raise ArtifactDataSharingDenied(
                "Model-to-model handover requires explicit data-sharing authorization."
            )
        voices = voices or [None] * count
        instructions = instructions or [None] * count
        output_formats = output_formats or ["text/plain"] * count
        if output_content_kinds is None:
            output_content_kinds = [""] * count
        if not all(len(values) == count for values in (instructions, voices, output_formats, output_content_kinds)):
            raise ArtifactDispatchError("Every pipeline stage requires matching output and instruction settings.")
        normalized_dependencies = self.validate_stage_dependencies(count, stage_dependencies)
        if handover_conversions is None:
            handover_conversions = [{} for _ in range(count)]
        if len(handover_conversions) != count:
            raise ArtifactDispatchError("Handover conversion settings must match the pipeline stage count.")
        normalized_conversions: list[dict[int, str]] = []
        for index, mapping in enumerate(handover_conversions):
            if not isinstance(mapping, dict) or any(
                isinstance(parent, bool) or not isinstance(parent, int) or not isinstance(converter_id, str)
                or not converter_id.strip() or len(converter_id) > 128
                for parent, converter_id in mapping.items()
            ):
                raise ArtifactDispatchError("Handover conversions must map dependency indexes to registered converter IDs.")
            if set(mapping) - set(normalized_dependencies[index]):
                raise ArtifactDispatchError("A handover conversion may target only a declared dependency.")
            normalized_conversions.append(dict(mapping))
        expected_hashes = expected_hashes if expected_hashes is not None else [None] * count
        agreement_required = agreement_required if agreement_required is not None else [False] * count
        if len(expected_hashes) != count or len(agreement_required) != count:
            raise ArtifactDispatchError("Verification settings must match pipeline stages.")
        for index, parents in enumerate(normalized_dependencies):
            if agreement_required[index] and (len(parents) < 2 or len({output_formats[i] for i in parents}) != 1
                    or len({(models[i].provider, models[i].model_id) for i in parents}) != len(parents)):
                raise ArtifactDispatchError("Agreement needs at least two independent models with matching formats.")
        resolved_kinds = []
        for requested, format_name in zip(output_content_kinds, output_formats):
            candidates = [kind for kind, fmt in self._adapters if fmt == format_name]
            resolved_kinds.append(requested or (candidates[0] if len(candidates) == 1 else ""))
        output_content_kinds = resolved_kinds
        for index, (content_kind, format_name) in enumerate(zip(output_content_kinds, output_formats)):
            if self._adapters.get((content_kind, format_name)) is None:
                raise ArtifactDispatchError(
                    f"Pipeline stage {index + 1} requires an unambiguous registered output adapter for {content_kind}:{format_name}."
                )
        for index, dependencies in enumerate(normalized_dependencies):
            input_formats = []
            for dependency in dependencies:
                converter_id = normalized_conversions[index].get(dependency)
                if converter_id is None:
                    input_formats.append(output_formats[dependency])
                    continue
                converter = self._converters.get(converter_id)
                if converter is None:
                    raise ArtifactDispatchError("Requested artifact conversion is not registered.")
                if (converter.source_content_kind, converter.source_format) != (
                    output_content_kinds[dependency], output_formats[dependency],
                ):
                    raise ArtifactDispatchError("Registered artifact conversion source does not match the dependency output.")
                input_formats.append(converter.target_format)
            if not dependencies:
                input_formats = [part.format for part in envelope.parts]
            compatibility = io_compatibility_evaluator.evaluate(
                models[index], input_formats, [output_formats[index]],
            )
            if compatibility["state"] != "compatible":
                raise ArtifactDispatchError(
                    f"Pipeline stage {index + 1} I/O contract is {compatibility['state']}; "
                    "all stage contracts must be compatible before execution."
                )
            for dependency in dependencies:
                previous_format = output_formats[dependency]
                previous_kind = output_content_kinds[dependency]
                converter_id = normalized_conversions[index].get(dependency)
                if converter_id is not None:
                    converter = self._converters[converter_id]
                    target = self._adapter_for(converter.target_content_kind, converter.target_format)
                    input_contract = self._contract(models[index], "input", converter.target_format)
                    if input_contract is None or not input_contract.supports_artifact_reference:
                        raise ArtifactDispatchError(
                            f"Pipeline stage {index + 1} does not declare artifact-reference input for converted format {converter.target_format}."
                        )
                    if input_contract.media_type not in {None, target.media_type}:
                        raise ArtifactDispatchError("Converted format media type does not match the target model contract.")
                    target.validate_contract(self, input_contract, "Converted model input")
                    continue
                adapter = self._adapters.get((previous_kind, previous_format))
                if adapter is None:
                    raise ArtifactDispatchError(
                        f"No registered adapter supports pipeline handover {previous_kind}:{previous_format}."
                    )
                input_contract = self._contract(models[index], "input", previous_format)
                if input_contract is None or not input_contract.supports_artifact_reference:
                    raise ArtifactDispatchError(
                        f"Pipeline stage {index + 1} does not declare artifact-reference input for {previous_format}."
                    )
                if input_contract.media_type not in {None, adapter.media_type}:
                    raise ArtifactDispatchError(
                        f"Pipeline stage {index + 1} cannot accept the previous stage media type."
                    )

            target = self._adapter_for(output_content_kinds[index], output_formats[index])
            if not getattr(target, "supports_output", True):
                raise ArtifactDispatchError("Unsupported pipeline output type.")
            target_contract = self._contract(models[index], "output", target.format)
            if target_contract and target_contract.media_type not in {None, target.media_type}:
                raise ArtifactDispatchError("Output format does not match the model output media type.")
            target.validate_contract(self, self._contract(models[index], "output", target.format), "Model output")
            if dependencies:
                for dependency in dependencies:
                    parent = self._adapter_for(output_content_kinds[dependency], output_formats[dependency])
                    parent.validate_contract(self, self._contract(models[index], "input", parent.format), "Model input")
                self.check_operation(models[index], [output_content_kinds[d] for d in dependencies],
                                     target.content_kind, target.format, voices[index])
                if target.content_kind in {"audio", "video", "embedding"} and instructions[index]:
                    raise ArtifactDispatchError("Media generation does not accept extra instructions.")
            else:
                await self.dispatch(workspace_id=workspace_id, model=models[index], envelope=envelope,
                                    instructions=instructions[index], output_format=target.format,
                                    output_content_kind=target.content_kind, voice=voices[index],
                                    data_sharing_authorized=data_sharing_authorized, preflight=True)

        completed_stages = completed_stages or []
        if len(completed_stages) > count:
            raise ArtifactDispatchError("Persisted pipeline checkpoints exceed the current stage count.")
        completed_by_index: dict[int, dict[str, Any]] = {}
        for checkpoint in completed_stages:
            if not isinstance(checkpoint, dict):
                raise ArtifactDispatchError("Persisted pipeline checkpoint is invalid.")
            index = checkpoint.get("index")
            if isinstance(index, bool) or not isinstance(index, int) or index < 0 or index >= count or index in completed_by_index:
                raise ArtifactDispatchError("Persisted pipeline checkpoint index is invalid.")
            if (
                checkpoint.get("provider") != models[index].provider
                or checkpoint.get("model_id") != models[index].model_id
                or checkpoint.get("success") is not True
                or any(dependency not in {item.get("index") for item in completed_stages if isinstance(item, dict)}
                       for dependency in normalized_dependencies[index])
            ):
                raise ArtifactDispatchError("Persisted pipeline checkpoint does not match its stage or dependencies.")
            output = checkpoint.get("output")
            parts = output.get("parts") if isinstance(output, dict) else None
            if not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], dict):
                raise ArtifactDispatchError("Persisted pipeline checkpoint has an invalid artifact output.")
            part = parts[0]
            if part.get("format") != output_formats[index] or part.get("content_kind") != output_content_kinds[index]:
                raise ArtifactDispatchError("Persisted pipeline output no longer matches its declared format.")
            try:
                reference = ArtifactReference.model_validate(part.get("artifact"))
            except Exception as error:
                raise ArtifactDispatchError("Persisted pipeline checkpoint has an invalid artifact reference.") from error
            stored = self.artifacts.get(workspace_id, reference.artifact_id)
            if stored is None or any(stored.get(key) != value for key, value in (
                ("sha256", reference.sha256), ("byte_length", reference.byte_length),
                ("media_type", reference.media_type), ("format", reference.format),
            )):
                raise ArtifactDispatchError("Persisted pipeline artifact is missing or changed.")
            if (not isinstance(stored.get("content"), bytes)
                    or hashlib.sha256(stored["content"]).hexdigest() != reference.sha256
                    or len(stored["content"]) != reference.byte_length
                    or reference.format != part["format"] or reference.media_type != part.get("media_type")):
                raise ArtifactDispatchError("Persisted pipeline artifact failed integrity verification.")
            completed_by_index[index] = checkpoint

        def verify(index, result=None):
            if agreement_required[index]:
                digests = {completed_by_index[i]["output"]["parts"][0]["artifact"]["sha256"]
                           for i in normalized_dependencies[index]}
                if len(digests) != 1:
                    raise ArtifactDispatchError(f"Stage {index + 1} blocked by conflicting parent artifacts.")
            if result is not None:
                digest = result["output"]["parts"][0]["artifact"]["sha256"]
                if expected_hashes[index] is not None and digest != expected_hashes[index]:
                    raise ArtifactDispatchError(f"Stage {index + 1} failed reference digest verification.")
                result["verification"] = {"sha256": digest, "reference_matched": bool(expected_hashes[index]),
                                          "independent_agreement": agreement_required[index]}

        for index, checkpoint in completed_by_index.items():
            verify(index, checkpoint)

        pending = set(range(count)) - set(completed_by_index)
        while pending:
            ready = [index for index in sorted(pending)
                     if all(dependency in completed_by_index for dependency in normalized_dependencies[index])]
            if not ready:
                raise ArtifactDispatchError("Pipeline could not find a dependency-ready stage.")
            index = ready[0]  # One stage at a time; central resource admission owns inference concurrency.
            model = models[index]
            verify(index)
            if normalized_dependencies[index]:
                input_parts = []
                stage_conversions = []
                for dependency in normalized_dependencies[index]:
                    previous = completed_by_index[dependency]["output"]["parts"]
                    if len(previous) != 1 or not previous[0].get("artifact"):
                        raise ArtifactDispatchError("Pipeline handover requires one persisted artifact output per dependency.")
                    previous_part = previous[0]
                    converter_id = normalized_conversions[index].get(dependency)
                    if converter_id:
                        reference = ArtifactReference.model_validate(previous_part["artifact"])
                        converter = self._converters[converter_id]
                        target_contract = self._contract(model, "input", converter.target_format)
                        converted_part = self._convert_handover_artifact(
                            workspace_id=workspace_id, reference=reference,
                            source_kind=previous_part["content_kind"], converter_id=converter_id,
                            target_contract=target_contract,
                            data_sharing_authorized=data_sharing_authorized,
                        )
                        input_parts.append(converted_part)
                        stage_conversions.append({
                            "dependency": dependency, "converter_id": converter_id,
                            "source_sha256": reference.sha256,
                            "target_sha256": converted_part["artifact"]["sha256"],
                        })
                    else:
                        input_parts.append({
                            "content_kind": previous_part["content_kind"],
                            "format": previous_part["format"],
                            "media_type": previous_part["media_type"],
                            "artifact": previous_part["artifact"],
                        })
                stage_input = UniversalInputEnvelope(parts=input_parts)
            else:
                stage_input = envelope
            result = await self.dispatch(
                workspace_id=workspace_id,
                project_id=project_id,
                model=model,
                envelope=stage_input,
                expected_output_sha256=expected_hashes[index],
                instructions=instructions[index], voice=voices[index],
                max_output_tokens=max_output_tokens,
                data_sharing_authorized=data_sharing_authorized,
                paid_execution_authorized=paid_execution_authorized,
                output_format=output_formats[index],
                output_content_kind=output_content_kinds[index],
            )
            stage = {"index": index, **result}
            if normalized_dependencies[index] and normalized_conversions[index]:
                stage["handover_conversions"] = stage_conversions
            verify(index, stage)
            completed_by_index[index] = stage
            pending.remove(index)
            if on_stage_completed is not None:
                callback_result = on_stage_completed(stage)
                if hasattr(callback_result, "__await__"):
                    await callback_result
        stages = [completed_by_index[index] for index in range(count)]
        dependency_indexes = {dependency for dependencies in normalized_dependencies for dependency in dependencies}
        sinks = [index for index in range(count) if index not in dependency_indexes]
        return {
            "workspace_id": workspace_id,
            "success": True,
            "stages": stages,
            "outputs": [stages[index]["output"] for index in sinks],
            "output": stages[sinks[-1]]["output"],
        }

    @staticmethod
    def validate_stage_dependencies(
        count: int, stage_dependencies: list[list[int]] | None,
    ) -> list[list[int]]:
        if stage_dependencies is None:
            stage_dependencies = [[]] + [[index - 1] for index in range(1, count)]
        if not isinstance(stage_dependencies, list) or len(stage_dependencies) != count:
            raise ArtifactDispatchError("Every pipeline stage requires a bounded dependency list.")
        normalized: list[list[int]] = []
        for index, dependencies in enumerate(stage_dependencies):
            if not isinstance(dependencies, list) or len(dependencies) > 3:
                raise ArtifactDispatchError("Each pipeline stage may have at most three dependencies.")
            if any(isinstance(item, bool) or not isinstance(item, int) for item in dependencies):
                raise ArtifactDispatchError("Pipeline dependencies must reference stage indexes.")
            if len(set(dependencies)) != len(dependencies) or any(
                item < 0 or item >= count or item == index for item in dependencies
            ):
                raise ArtifactDispatchError("Pipeline dependencies contain an invalid, duplicate or self reference.")
            normalized.append(list(dependencies))
        visited: set[int] = set()
        visiting: set[int] = set()

        def visit(index: int) -> None:
            if index in visiting:
                raise ArtifactDispatchError("Pipeline dependencies must not contain cycles.")
            if index in visited:
                return
            visiting.add(index)
            for dependency in normalized[index]:
                visit(dependency)
            visiting.remove(index)
            visited.add(index)

        for index in range(count):
            visit(index)
        return normalized
