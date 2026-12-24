from __future__ import annotations

from typing import Any

from app.intelligence.io_compatibility import io_compatibility_evaluator
from app.schemas.content import ArtifactReference, UniversalInputEnvelope, UniversalOutputEnvelope
from app.schemas.model import ModelRecord


class ArtifactDispatchError(ValueError):
    pass


class ArtifactDataSharingDenied(PermissionError):
    pass


class ArtifactDispatchService:
    """Dispatch only formats explicitly declared by a model and adapter path."""

    def __init__(self, artifacts: Any, providers: Any):
        self.artifacts = artifacts
        self.providers = providers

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

    async def dispatch(
        self,
        *,
        workspace_id: str,
        model: ModelRecord,
        envelope: UniversalInputEnvelope,
        instructions: str | None = None,
        max_output_tokens: int = 2048,
        data_sharing_authorized: bool = False,
        paid_execution_authorized: bool = False,
    ) -> dict[str, Any]:
        requested_formats = [part.format for part in envelope.parts]
        compatibility = io_compatibility_evaluator.evaluate(model, requested_formats, ["text/plain"])
        if compatibility["state"] != "compatible":
            raise ArtifactDispatchError(
                f"Model I/O contract is {compatibility['state']}; dispatch requires explicit compatible declarations."
            )
        input_contract = self._contract(model, "input", "text/plain")
        output_contract = self._contract(model, "output", "text/plain")
        for direction, contract in (("input", input_contract), ("output", output_contract)):
            if contract and contract.media_type not in {None, "text/plain"}:
                raise ArtifactDispatchError(
                    f"The text/plain dispatch adapter cannot satisfy the model's {direction} media type."
                )
            self._validate_text_schema_definition(
                contract.schema_definition if contract else None,
                f"Model {direction}",
            )
        prompt = self._resolve_text_parts(
            workspace_id, envelope, input_contract, data_sharing_authorized,
        )
        if not prompt.strip():
            raise ArtifactDispatchError("Dispatch input must contain non-whitespace text.")
        provider = self.providers.get_provider(model.provider)
        if provider is None:
            raise ArtifactDispatchError("Model provider has no registered execution adapter.")
        execution = await self.providers.generate(
            provider_name=model.provider,
            model=model.model_id,
            prompt=prompt,
            instructions=instructions,
            max_output_tokens=max_output_tokens,
            paid_execution_authorized=paid_execution_authorized,
            budget_scope_id=workspace_id,
        )
        if not execution.success:
            raise ArtifactDispatchError("Provider execution did not produce a successful result.")
        response = execution.response.encode("utf-8")
        if output_contract and output_contract.max_bytes is not None and len(response) > output_contract.max_bytes:
            raise ArtifactDispatchError("Provider output exceeds the model contract byte limit.")
        try:
            output_text = response.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise ArtifactDispatchError("Provider output is not valid UTF-8 text.") from error
        self._validate_text_schema(
            output_text, output_contract.schema_definition if output_contract else None, "Model output",
        )
        reference = self.artifacts.create(
            workspace_id,
            response,
            "text/plain",
            "text/plain",
            {
                "provider": execution.provider,
                "model_id": execution.model_id,
                "input_format": "text/plain",
                "authorization": execution.metadata.get("authorization", {}),
            },
        )
        output = UniversalOutputEnvelope(parts=[{
            "content_kind": "text",
            "format": "text/plain",
            "media_type": "text/plain",
            "artifact": reference.model_dump(mode="json"),
        }])
        return {
            "provider": execution.provider,
            "model_id": execution.model_id,
            "success": execution.success,
            "usage": execution.usage.model_dump(mode="json"),
            "cost": execution.metadata.get("cost"),
            "execution_time_ms": execution.execution_time_ms,
            "compatibility": compatibility,
            "output": output.model_dump(mode="json"),
        }
