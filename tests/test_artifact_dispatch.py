import asyncio
import hashlib
import importlib.util
import sys

import pytest

from app.schemas.content import ArtifactReference, IOFormatContract, UniversalInputEnvelope
from app.schemas.execution import ExecutionResult
from app.schemas.model import ModelCapabilities, ModelMetadata, ModelRecord, ModelStatus
from app.workspaces.artifact_dispatch import (
    ArtifactDataSharingDenied,
    ArtifactDispatchError,
    ArtifactDispatchService,
    TextArtifactAdapter,
)


def make_model(formats=("text/plain",), *, input_schema=None, output_schema=None, artifact_reference=False):
    return ModelRecord(
        model_id="private-provider:synthetic-r17",
        name="Synthetic R17",
        provider="private-provider",
        provider_type="custom",
        status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(),
        metadata=ModelMetadata(
            input_contracts=[IOFormatContract(
                format=value, schema_definition=input_schema,
                supports_artifact_reference=artifact_reference,
            ) for value in formats],
            output_contracts=[IOFormatContract(format="text/plain", schema_definition=output_schema)],
        ),
    )


def make_json_model(*, artifact_reference=False, input_schema=None, output_schema=None):
    return ModelRecord(
        model_id="private-provider:synthetic-json-r23",
        name="Synthetic JSON R23",
        provider="private-provider",
        provider_type="custom",
        status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(),
        metadata=ModelMetadata(
            input_contracts=[IOFormatContract(
                format="application/json", media_type="application/json",
                supports_artifact_reference=artifact_reference, schema_definition=input_schema,
            )],
            output_contracts=[IOFormatContract(
                format="application/json", media_type="application/json",
                schema_definition=output_schema,
            )],
        ),
    )


class FakeArtifacts:
    def __init__(self):
        self.saved = []
        self.content = b"artifact input"
        self.created = {}

    def get(self, workspace_id, artifact_id):
        if workspace_id != "workspace-a":
            return None
        if artifact_id.startswith("artifact:output"):
            return self.created.get(artifact_id)
        if artifact_id != "artifact:input01":
            return None
        return {
            "content": self.content,
            "sha256": hashlib.sha256(self.content).hexdigest(),
            "byte_length": len(self.content),
            "media_type": "text/plain",
            "format": "text/plain",
        }

    def create(self, workspace_id, content, media_type, format, provenance):
        self.saved.append((workspace_id, content, media_type, format, provenance))
        reference = ArtifactReference(
            artifact_id=f"artifact:output{len(self.saved):02d}",
            sha256=hashlib.sha256(content).hexdigest(),
            byte_length=len(content),
            media_type=media_type,
            format=format,
        )
        self.created[reference.artifact_id] = {
            "content": content,
            "sha256": reference.sha256,
            "byte_length": reference.byte_length,
            "media_type": media_type,
            "format": format,
        }
        return reference


class FakeProviders:
    def __init__(self):
        self.calls = []

    def get_provider(self, provider):
        return object() if provider == "private-provider" else None

    async def generate(self, **kwargs):
        self.calls.append(kwargs)
        return ExecutionResult(
            provider=kwargs["provider_name"], model_id=kwargs["model"],
            response="safe generated output", metadata={"authorization": {"approved": False}},
        )


class JsonFakeProviders(FakeProviders):
    async def generate(self, **kwargs):
        self.calls.append(kwargs)
        return ExecutionResult(
            provider=kwargs["provider_name"], model_id=kwargs["model"],
            response='{"accepted":true,"count":2}',
        )


def test_json_schema_subset_validates_nested_input_and_output_contracts():
    schema = {
        "type": "object",
        "properties": {
            "accepted": {"type": "boolean"},
            "count": {"type": "integer", "minimum": 1, "maximum": 10},
        },
        "required": ["accepted", "count"],
        "additionalProperties": False,
    }
    providers = JsonFakeProviders()
    artifacts = FakeArtifacts()
    model = make_json_model(input_schema=schema, output_schema=schema)
    service = ArtifactDispatchService(artifacts, providers)

    result = asyncio.run(service.dispatch(
        workspace_id="workspace-a", model=model,
        envelope=UniversalInputEnvelope(parts=[{
            "content_kind": "structured_data", "format": "application/json",
            "inline_data": {"accepted": True, "count": 2},
        }]),
        output_format="application/json",
    ))

    assert result["success"] is True
    assert artifacts.saved[0][1] == b'{"accepted":true,"count":2}'
    assert len(providers.calls) == 1


@pytest.mark.parametrize("value", [
    {"accepted": True},
    {"accepted": True, "count": 0},
    {"accepted": True, "count": 2, "extra": "denied"},
])
def test_invalid_json_input_schema_fails_before_provider_call(value):
    schema = {
        "type": "object", "properties": {
            "accepted": {"type": "boolean"}, "count": {"type": "integer", "minimum": 1},
        }, "required": ["accepted", "count"], "additionalProperties": False,
    }
    providers = JsonFakeProviders()
    envelope = UniversalInputEnvelope(parts=[{
        "content_kind": "structured_data", "format": "application/json", "inline_data": value,
    }])
    with pytest.raises(ArtifactDispatchError, match="JSON Schema"):
        asyncio.run(ArtifactDispatchService(FakeArtifacts(), providers).dispatch(
            workspace_id="workspace-a", model=make_json_model(input_schema=schema),
            envelope=envelope, output_format="application/json",
        ))
    assert providers.calls == []


def test_unsupported_json_schema_fails_preflight_before_provider_call():
    providers = JsonFakeProviders()
    with pytest.raises(ArtifactDispatchError, match="unsupported keywords"):
        asyncio.run(ArtifactDispatchService(FakeArtifacts(), providers).dispatch(
            workspace_id="workspace-a", model=make_json_model(input_schema={"$ref": "remote-schema"}),
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "structured_data", "format": "application/json", "inline_data": {"x": 1},
            }]),
            output_format="application/json", preflight=True,
        ))
    assert providers.calls == []


def test_unsupported_json_output_schema_fails_preflight_before_provider_call():
    providers = JsonFakeProviders()
    with pytest.raises(ArtifactDispatchError, match="unsupported keywords"):
        asyncio.run(ArtifactDispatchService(FakeArtifacts(), providers).dispatch(
            workspace_id="workspace-a", model=make_json_model(output_schema={"$ref": "remote-schema"}),
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "structured_data", "format": "application/json", "inline_data": {"x": 1},
            }]),
            output_format="application/json", preflight=True,
        ))
    assert providers.calls == []


class PrivateFormatAdapter:
    supports_output = True

    def __init__(self, kind, format_name):
        self.content_kind = kind
        self.format = format_name
        self.media_type = format_name

    def resolve_input(self, service, workspace_id, part, contract, data_sharing_authorized):
        raw = service._load_referenced_artifact(workspace_id, part, contract, data_sharing_authorized)
        return raw.decode("utf-8")

    def validate_contract(self, service, contract, label):
        if contract and contract.schema_definition:
            raise ArtifactDispatchError("Private format does not define a schema.")

    def serialize_output(self, service, response, contract):
        raw = response.encode("utf-8")
        if contract and contract.max_bytes and len(raw) > contract.max_bytes:
            raise ArtifactDispatchError("Private format exceeds its output limit.")
        return raw


class PrivateFormatConversion:
    converter_id = "private-record-to-envelope-r3"
    source_content_kind = "private_record"
    source_format = "application/x-record-r3"
    target_content_kind = "private_envelope"
    target_format = "application/x-envelope-r3"
    max_input_bytes = 4096
    max_output_bytes = 4096

    def convert(self, content):
        return b"enveloped:" + content


def test_pipeline_uses_only_explicit_registered_conversion_and_preserves_integrity():
    source_format = "application/x-record-r3"
    target_format = "application/x-envelope-r3"
    artifacts = FakeArtifacts()
    providers = FakeProviders()
    first = ModelRecord(
        model_id="private-provider:producer-r3", name="Producer", provider="private-provider",
        provider_type="custom", status=ModelStatus.AVAILABLE, capabilities=ModelCapabilities(),
        metadata=ModelMetadata(
            input_contracts=[IOFormatContract(format="text/plain")],
            output_contracts=[IOFormatContract(format=source_format, media_type=source_format)],
        ),
    )
    second = ModelRecord(
        model_id="private-provider:consumer-r3", name="Consumer", provider="private-provider",
        provider_type="custom", status=ModelStatus.AVAILABLE, capabilities=ModelCapabilities(),
        metadata=ModelMetadata(
            input_contracts=[IOFormatContract(
                format=target_format, media_type=target_format, supports_artifact_reference=True,
            )],
            output_contracts=[IOFormatContract(format="text/plain")],
        ),
    )
    service = ArtifactDispatchService(
        artifacts, providers,
        adapters=[
            TextArtifactAdapter(), PrivateFormatAdapter("private_record", source_format),
            PrivateFormatAdapter("private_envelope", target_format),
        ],
        converters=[PrivateFormatConversion()],
    )
    envelope = UniversalInputEnvelope(parts=[{
        "content_kind": "text", "format": "text/plain", "inline_data": "make a private record",
    }])

    with pytest.raises(ArtifactDispatchError, match="incompatible"):
        asyncio.run(service.dispatch_pipeline(
            workspace_id="workspace-a", models=[first, second], envelope=envelope,
            output_formats=[source_format, "text/plain"],
            output_content_kinds=["private_record", "text"],
            stage_dependencies=[[], [0]], data_sharing_authorized=True,
        ))
    assert providers.calls == []

    result = asyncio.run(service.dispatch_pipeline(
        workspace_id="workspace-a", models=[first, second], envelope=envelope,
        output_formats=[source_format, "text/plain"],
        output_content_kinds=["private_record", "text"],
        stage_dependencies=[[], [0]],
        handover_conversions=[{}, {0: "private-record-to-envelope-r3"}],
        data_sharing_authorized=True,
    ))
    converted = artifacts.saved[1]
    assert converted[1] == b"enveloped:safe generated output"
    assert converted[4]["source_artifact_sha256"] == result["stages"][0]["output"]["parts"][0]["artifact"]["sha256"]
    assert result["stages"][1]["handover_conversions"][0]["converter_id"] == "private-record-to-envelope-r3"
    assert "enveloped:safe generated output" in providers.calls[1]["prompt"]


def test_conversion_output_limit_blocks_downstream_provider_dispatch():
    source_format = "application/x-record-r4"
    target_format = "application/x-envelope-r4"
    converter = PrivateFormatConversion()
    converter.converter_id = "bounded-private-converter-r4"
    converter.source_format = source_format
    converter.target_format = target_format
    converter.max_output_bytes = 8
    providers = FakeProviders()
    service = ArtifactDispatchService(
        FakeArtifacts(), providers,
        adapters=[
            TextArtifactAdapter(), PrivateFormatAdapter("private_record", source_format),
            PrivateFormatAdapter("private_envelope", target_format),
        ],
        converters=[converter],
    )
    first = ModelRecord(
        model_id="private-provider:producer-r4", name="Producer", provider="private-provider",
        provider_type="custom", status=ModelStatus.AVAILABLE, capabilities=ModelCapabilities(),
        metadata=ModelMetadata(
            input_contracts=[IOFormatContract(format="text/plain")],
            output_contracts=[IOFormatContract(format=source_format, media_type=source_format)],
        ),
    )
    second = ModelRecord(
        model_id="private-provider:consumer-r4", name="Consumer", provider="private-provider",
        provider_type="custom", status=ModelStatus.AVAILABLE, capabilities=ModelCapabilities(),
        metadata=ModelMetadata(
            input_contracts=[IOFormatContract(
                format=target_format, media_type=target_format, supports_artifact_reference=True,
            )], output_contracts=[IOFormatContract(format="text/plain")],
        ),
    )
    with pytest.raises(ArtifactDispatchError, match="output byte limit"):
        asyncio.run(service.dispatch_pipeline(
            workspace_id="workspace-a", models=[first, second],
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "text", "format": "text/plain", "inline_data": "make record",
            }]),
            output_formats=[source_format, "text/plain"],
            output_content_kinds=["private_record", "text"],
            stage_dependencies=[[], [0]],
            handover_conversions=[{}, {0: converter.converter_id}],
            data_sharing_authorized=True,
        ))
    assert len(providers.calls) == 1


class ImageFakeProviders(FakeProviders):
    def get_provider(self, provider):
        class Adapter:
            def adapter_contract(self):
                return {"image_input": True}
        return Adapter() if provider == "private-provider" else None


class AudioFakeProviders(FakeProviders):
    def get_provider(self, provider):
        class Adapter:
            def adapter_contract(self):
                return {"operations": ["audio_transcription"]}
        return Adapter() if provider == "private-provider" else None

    async def transcribe_audio(self, **kwargs):
        self.calls.append(kwargs)
        return ExecutionResult(
            provider=kwargs["provider_name"], model_id=kwargs["model"],
            response="transcribed words",
        )


def make_media_model(media_type, *, capability):
    fmt = media_type
    return ModelRecord(
        model_id="private-provider:unlisted-media-model",
        name="Unlisted media model", provider="private-provider", provider_type="custom",
        status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(**{capability: True}),
        metadata=ModelMetadata(
            input_contracts=[
                IOFormatContract(format="text/plain", media_type="text/plain"),
                IOFormatContract(
                    format=fmt, media_type=media_type, supports_artifact_reference=True,
                    max_bytes=1024,
                ),
            ],
            output_contracts=[IOFormatContract(format="text/plain", media_type="text/plain")],
        ),
        capability_evidence={capability: "declared"},
    )


def make_media_artifacts(media_type, content):
    artifacts = FakeArtifacts()
    artifacts.content = content

    def get(workspace_id, artifact_id):
        if workspace_id == "workspace-a" and artifact_id.startswith("artifact:output"):
            return artifacts.created.get(artifact_id)
        if workspace_id != "workspace-a" or artifact_id != "artifact:input01":
            return None
        return {
            "content": content, "sha256": hashlib.sha256(content).hexdigest(),
            "byte_length": len(content), "media_type": media_type, "format": media_type,
        }

    artifacts.get = get
    reference = ArtifactReference(
        artifact_id="artifact:input01", sha256=hashlib.sha256(content).hexdigest(),
        byte_length=len(content), media_type=media_type, format=media_type,
    )
    return artifacts, reference


def test_image_artifact_is_integrity_checked_and_converted_for_declared_vision_adapter():
    content = b"synthetic png bytes"
    artifacts, reference = make_media_artifacts("image/png", content)
    providers = ImageFakeProviders()
    result = asyncio.run(ArtifactDispatchService(artifacts, providers).dispatch(
        workspace_id="workspace-a", model=make_media_model("image/png", capability="vision"),
        envelope=UniversalInputEnvelope(parts=[
            {"content_kind": "text", "format": "text/plain", "inline_data": "Describe this."},
            {"content_kind": "image", "format": "image/png", "media_type": "image/png",
             "artifact": reference.model_dump()},
        ]),
        data_sharing_authorized=True,
    ))

    assert providers.calls[0]["prompt"] == "Describe this."
    assert providers.calls[0]["image_data_urls"] == [
        "data:image/png;base64," + __import__("base64").b64encode(content).decode("ascii")
    ]
    assert result["success"] is True
    assert artifacts.saved[0][4]["input_conversion"] == "artifact_to_data_url"


def test_image_artifact_requires_consent_verified_vision_and_adapter_support():
    artifacts, reference = make_media_artifacts("image/png", b"png")
    model = make_media_model("image/png", capability="vision")
    envelope = UniversalInputEnvelope(parts=[
        {"content_kind": "text", "format": "text/plain", "inline_data": "describe"},
        {"content_kind": "image", "format": "image/png", "artifact": reference.model_dump()},
    ])
    providers = FakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    with pytest.raises(ArtifactDataSharingDenied):
        asyncio.run(service.dispatch(workspace_id="workspace-a", model=model, envelope=envelope))
    assert providers.calls == []

    model.capability_evidence["vision"] = "inferred"
    with pytest.raises(ArtifactDispatchError, match="declared or verified vision"):
        asyncio.run(service.dispatch(
            workspace_id="workspace-a", model=model, envelope=envelope, data_sharing_authorized=True,
        ))
    assert providers.calls == []


def test_audio_artifact_uses_transcription_operation_and_persists_text_output():
    content = b"synthetic wav bytes"
    artifacts, reference = make_media_artifacts("audio/wav", content)
    providers = AudioFakeProviders()
    result = asyncio.run(ArtifactDispatchService(artifacts, providers).dispatch(
        workspace_id="workspace-a", model=make_media_model("audio/wav", capability="audio"),
        envelope=UniversalInputEnvelope(parts=[{
            "content_kind": "audio", "format": "audio/wav", "media_type": "audio/wav",
            "artifact": reference.model_dump(),
        }]),
        data_sharing_authorized=True,
    ))

    assert providers.calls[0]["audio"] == content
    assert providers.calls[0]["mime_type"] == "audio/wav"
    assert providers.calls[0]["budget_scope_id"] == "workspace-a"
    assert result["success"] is True
    assert artifacts.saved[0][1] == b"transcribed words"
    assert artifacts.saved[0][4]["input_conversion"] == "artifact_to_provider_bytes"


def test_audio_artifact_rejects_provider_without_transcription_contract():
    artifacts, reference = make_media_artifacts("audio/wav", b"wav")
    providers = FakeProviders()
    providers.get_provider = lambda provider: type(
        "Adapter", (), {"adapter_contract": lambda self: {"operations": ["generation"]}}
    )()
    with pytest.raises(ArtifactDispatchError, match="does not implement audio transcription"):
        asyncio.run(ArtifactDispatchService(artifacts, providers).dispatch(
            workspace_id="workspace-a", model=make_media_model("audio/wav", capability="audio"),
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "audio", "format": "audio/wav", "artifact": reference.model_dump(),
            }]), data_sharing_authorized=True,
        ))
    assert providers.calls == []


def test_binary_artifact_rejects_content_digest_mismatch_before_provider_call():
    artifacts, reference = make_media_artifacts("image/png", b"original")
    artifacts.get = lambda workspace_id, artifact_id: {
        "content": b"tampered", "sha256": reference.sha256,
        "byte_length": reference.byte_length, "media_type": "image/png", "format": "image/png",
    }
    providers = ImageFakeProviders()
    with pytest.raises(ArtifactDispatchError, match="metadata"):
        asyncio.run(ArtifactDispatchService(artifacts, providers).dispatch(
            workspace_id="workspace-a", model=make_media_model("image/png", capability="vision"),
            envelope=UniversalInputEnvelope(parts=[
                {"content_kind": "text", "format": "text/plain", "inline_data": "describe"},
                {"content_kind": "image", "format": "image/png", "artifact": reference.model_dump()},
            ]), data_sharing_authorized=True,
        ))
    assert providers.calls == []


@pytest.mark.parametrize("media_type,capability,content_kind", [
    ("image/png", "vision", "image"),
    ("audio/wav", "audio", "audio"),
])
def test_heterogeneous_pipeline_hands_media_result_to_text_model_as_verified_artifact(
    media_type, capability, content_kind,
):
    media_bytes = b"synthetic typed media"
    artifacts, reference = make_media_artifacts(media_type, media_bytes)

    class VisionThenTextProviders:
        def __init__(self):
            self.calls = []

        def get_provider(self, provider):
            class Adapter:
                def adapter_contract(self):
                    return {
                        "image_input": True,
                        "operations": ["generation", "image_input", "audio_transcription"],
                    }
            return Adapter() if provider == "private-provider" else None

        async def generate(self, **kwargs):
            self.calls.append(kwargs)
            response = "A blue geometric shape." if kwargs.get("image_data_urls") else "The image contains a blue shape."
            return ExecutionResult(
                provider=kwargs["provider_name"], model_id=kwargs["model"], response=response,
            )

        async def transcribe_audio(self, **kwargs):
            self.calls.append(kwargs)
            return ExecutionResult(
                provider=kwargs["provider_name"], model_id=kwargs["model"],
                response="A train horn sounds.",
            )

    providers = VisionThenTextProviders()
    initial_parts = []
    if content_kind == "image":
        initial_parts.append({
            "content_kind": "text", "format": "text/plain", "inline_data": "Describe the image.",
        })
    initial_parts.append({
        "content_kind": content_kind, "format": media_type,
        "media_type": media_type, "artifact": reference.model_dump(),
    })
    result = asyncio.run(ArtifactDispatchService(artifacts, providers).dispatch_pipeline(
        workspace_id="workspace-a",
        models=[make_media_model(media_type, capability=capability), make_model(artifact_reference=True)],
        envelope=UniversalInputEnvelope(parts=initial_parts),
        data_sharing_authorized=True,
    ))

    assert result["success"] is True
    if content_kind == "image":
        assert providers.calls[0]["image_data_urls"][0].startswith("data:image/png;base64,")
        assert providers.calls[1]["prompt"] == "A blue geometric shape."
    else:
        assert providers.calls[0]["audio"] == media_bytes
        assert providers.calls[1]["prompt"] == "A train horn sounds."
    assert [stage["index"] for stage in result["stages"]] == [0, 1]
    assert len(artifacts.saved) == 2  # vision result and text result
    assert result["output"]["parts"][0]["format"] == "text/plain"


class PrivateRecordAdapter:
    content_kind = "private_record"
    format = "application/x-private-record-r17"
    media_type = "application/x-private-record-r17"

    def resolve_input(self, service, workspace_id, part, contract, data_sharing_authorized):
        if not isinstance(part.inline_data, dict) or not isinstance(part.inline_data.get("value"), str):
            raise ArtifactDispatchError("Private records require a string value.")
        return f"private record: {part.inline_data['value']}"

    def validate_contract(self, service, contract, label):
        if contract and contract.schema_definition:
            raise ArtifactDispatchError("This private adapter has no schema validator.")

    def serialize_output(self, service, response, contract):
        raw = response.encode("utf-8")
        if contract and contract.max_bytes and len(raw) > contract.max_bytes:
            raise ArtifactDispatchError("Private output is too large.")
        return raw


def test_artifact_dispatch_requires_declared_formats_and_returns_persisted_output_ref():
    artifacts = FakeArtifacts()
    providers = FakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    result = asyncio.run(service.dispatch(
        workspace_id="workspace-a",
        model=make_model(),
        envelope=UniversalInputEnvelope(parts=[{
            "content_kind": "text", "format": "text/plain", "inline_data": "hello NADS",
        }]),
    ))

    assert providers.calls[0]["prompt"] == "hello NADS"
    assert artifacts.saved[0][1] == b"safe generated output"
    output_part = result["output"]["parts"][0]
    assert output_part["artifact"]["artifact_id"] == "artifact:output01"
    assert output_part["inline_data"] is None


def test_artifact_dispatch_requires_explicit_data_sharing_and_workspace_scope():
    artifacts = FakeArtifacts()
    providers = FakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    reference = ArtifactReference(
        artifact_id="artifact:input01",
        sha256=hashlib.sha256(artifacts.content).hexdigest(),
        byte_length=len(artifacts.content),
        media_type="text/plain",
        format="text/plain",
    )
    envelope = UniversalInputEnvelope(parts=[{
        "content_kind": "text", "format": "text/plain", "artifact": reference.model_dump(),
    }])

    with pytest.raises(ArtifactDataSharingDenied):
        asyncio.run(service.dispatch(workspace_id="workspace-a", model=make_model(artifact_reference=True), envelope=envelope))
    assert providers.calls == []

    result = asyncio.run(service.dispatch(
        workspace_id="workspace-a", model=make_model(artifact_reference=True), envelope=envelope,
        data_sharing_authorized=True,
    ))
    assert providers.calls[0]["prompt"] == "artifact input"
    assert result["success"] is True


def test_typed_model_pipeline_requires_consent_and_hands_off_persisted_json_artifacts():
    artifacts = FakeArtifacts()
    providers = JsonFakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    first = make_json_model(artifact_reference=True)
    second = make_json_model(artifact_reference=True)
    input_envelope = UniversalInputEnvelope(parts=[{
        "content_kind": "structured_data", "format": "application/json",
        "inline_data": {"objective": "summarize"},
    }])

    with pytest.raises(ArtifactDataSharingDenied):
        asyncio.run(service.dispatch_pipeline(
            workspace_id="workspace-a", models=[first, second], envelope=input_envelope,
        ))
    assert providers.calls == []

    result = asyncio.run(service.dispatch_pipeline(
        workspace_id="workspace-a", models=[first, second], envelope=input_envelope,
        output_formats=["application/json", "application/json"],
        data_sharing_authorized=True,
    ))

    assert len(providers.calls) == 2
    assert providers.calls[0]["prompt"] == 'structured_data input (application/json):\n{"objective":"summarize"}'
    assert providers.calls[1]["prompt"] == 'structured_data input (application/json):\n{"accepted":true,"count":2}'
    assert len(artifacts.saved) == 2
    assert result["success"] is True
    assert len(result["stages"]) == 2
    assert result["output"]["parts"][0]["artifact"]["format"] == "application/json"


def test_typed_artifact_pipeline_runs_dependency_dag_and_joins_persisted_parent_outputs():
    artifacts = FakeArtifacts()
    providers = JsonFakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    models = [make_json_model(artifact_reference=True) for _ in range(4)]
    envelope = UniversalInputEnvelope(parts=[{
        "content_kind": "structured_data", "format": "application/json",
        "inline_data": {"objective": "fan out and join"},
    }])

    result = asyncio.run(service.dispatch_pipeline(
        workspace_id="workspace-a", models=models, envelope=envelope,
        output_formats=["application/json"] * 4,
        stage_dependencies=[[], [0], [0], [1, 2]],
        data_sharing_authorized=True,
    ))

    assert [call["prompt"] for call in providers.calls] == [
        'structured_data input (application/json):\n{"objective":"fan out and join"}',
        'structured_data input (application/json):\n{"accepted":true,"count":2}',
        'structured_data input (application/json):\n{"accepted":true,"count":2}',
        ('structured_data input (application/json):\n{"accepted":true,"count":2}'
         '\n\nstructured_data input (application/json):\n{"accepted":true,"count":2}'),
    ]
    assert [stage["index"] for stage in result["stages"]] == [0, 1, 2, 3]
    assert len(result["outputs"]) == 1
    assert len(artifacts.saved) == 4


def test_typed_artifact_dag_resume_reuses_fanout_checkpoints_and_runs_join_once():
    artifacts = FakeArtifacts()
    providers = JsonFakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    models = [make_json_model(artifact_reference=True) for _ in range(4)]
    envelope = UniversalInputEnvelope(parts=[{
        "content_kind": "structured_data", "format": "application/json", "inline_data": {"x": 1},
    }])
    checkpoints = []

    async def interrupt_after_right_branch(stage):
        checkpoints.append(stage)
        if stage["index"] == 2:
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.dispatch_pipeline(
            workspace_id="workspace-a", models=models, envelope=envelope,
            output_formats=["application/json"] * 4,
            stage_dependencies=[[], [0], [0], [1, 2]], data_sharing_authorized=True,
            on_stage_completed=interrupt_after_right_branch,
        ))
    assert [stage["index"] for stage in checkpoints] == [0, 1, 2]
    assert len(providers.calls) == 3

    result = asyncio.run(service.dispatch_pipeline(
        workspace_id="workspace-a", models=models, envelope=envelope,
        output_formats=["application/json"] * 4,
        stage_dependencies=[[], [0], [0], [1, 2]], data_sharing_authorized=True,
        completed_stages=checkpoints,
    ))
    assert len(providers.calls) == 4
    assert [stage["index"] for stage in result["stages"]] == [0, 1, 2, 3]


def test_failed_artifact_dag_stage_never_dispatches_its_join_dependant():
    class FailingBranchProviders(JsonFakeProviders):
        async def generate(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 2:
                raise RuntimeError("synthetic branch failure")
            return ExecutionResult(provider=kwargs["provider_name"], model_id=kwargs["model"],
                                   response='{"ok":true}')

    providers = FailingBranchProviders()
    service = ArtifactDispatchService(FakeArtifacts(), providers)
    with pytest.raises(RuntimeError, match="synthetic branch failure"):
        asyncio.run(service.dispatch_pipeline(
            workspace_id="workspace-a", models=[make_json_model(artifact_reference=True) for _ in range(4)],
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "structured_data", "format": "application/json", "inline_data": {"x": 1},
            }]),
            output_formats=["application/json"] * 4,
            stage_dependencies=[[], [0], [0], [1, 2]], data_sharing_authorized=True,
        ))
    assert len(providers.calls) == 2


@pytest.mark.parametrize("dependencies", [
    [[2], [0], [1]],
    [[], [0, 0]],
])
def test_typed_artifact_pipeline_rejects_invalid_dependency_graphs_before_provider_calls(dependencies):
    artifacts = FakeArtifacts()
    providers = JsonFakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    models = [make_json_model(artifact_reference=True) for _ in range(len(dependencies))]
    envelope = UniversalInputEnvelope(parts=[{
        "content_kind": "structured_data", "format": "application/json", "inline_data": {"x": 1},
    }])
    with pytest.raises(ArtifactDispatchError):
        asyncio.run(service.dispatch_pipeline(
            workspace_id="workspace-a", models=models, envelope=envelope,
            output_formats=["application/json"] * len(models), stage_dependencies=dependencies,
            data_sharing_authorized=True,
        ))
    assert providers.calls == []


def test_model_pipeline_bounds_stage_count_and_keeps_contract_mismatch_fail_closed():
    artifacts = FakeArtifacts()
    providers = JsonFakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    model = make_json_model(artifact_reference=True)
    envelope = UniversalInputEnvelope(parts=[{
        "content_kind": "structured_data", "format": "application/json", "inline_data": {"x": 1},
    }])
    with pytest.raises(ArtifactDispatchError, match="between 2 and 8"):
        asyncio.run(service.dispatch_pipeline(
            workspace_id="workspace-a", models=[model], envelope=envelope,
            data_sharing_authorized=True,
        ))

    text_model = make_model(artifact_reference=True)
    with pytest.raises(ArtifactDispatchError):
        asyncio.run(service.dispatch_pipeline(
            workspace_id="workspace-a", models=[model, text_model], envelope=envelope,
            data_sharing_authorized=True,
        ))
    assert providers.calls == []


def test_model_pipeline_resumes_from_verified_artifact_checkpoint_without_repeating_stage():
    artifacts = FakeArtifacts()
    providers = JsonFakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    models = [make_json_model(artifact_reference=True), make_json_model(artifact_reference=True)]
    envelope = UniversalInputEnvelope(parts=[{
        "content_kind": "structured_data", "format": "application/json", "inline_data": {"x": 1},
    }])
    checkpoints = []

    async def stop_after_durable_stage(stage):
        checkpoints.append(stage)
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.dispatch_pipeline(
            workspace_id="workspace-a", models=models, envelope=envelope,
            output_formats=["application/json", "application/json"],
            data_sharing_authorized=True, on_stage_completed=stop_after_durable_stage,
        ))
    assert len(providers.calls) == 1
    assert checkpoints[0]["index"] == 0

    result = asyncio.run(service.dispatch_pipeline(
        workspace_id="workspace-a", models=models, envelope=envelope,
        output_formats=["application/json", "application/json"],
        data_sharing_authorized=True, completed_stages=checkpoints,
    ))

    assert len(providers.calls) == 2
    assert [stage["index"] for stage in result["stages"]] == [0, 1]
    assert result["success"] is True


def test_artifact_dispatch_rejects_envelope_reference_format_mismatch():
    artifacts = FakeArtifacts()
    service = ArtifactDispatchService(artifacts, FakeProviders())
    reference = ArtifactReference(
        artifact_id="artifact:input01",
        sha256=hashlib.sha256(artifacts.content).hexdigest(),
        byte_length=len(artifacts.content),
        media_type="text/plain",
        format="application/pdf",
    )
    with pytest.raises(ArtifactDispatchError, match="does not match"):
        asyncio.run(service.dispatch(
            workspace_id="workspace-a", model=make_model(artifact_reference=True),
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "text", "format": "text/plain", "artifact": reference.model_dump(),
            }]),
            data_sharing_authorized=True,
        ))


def test_artifact_dispatch_fails_closed_for_unknown_format_or_cross_workspace_ref():
    artifacts = FakeArtifacts()
    providers = FakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    with pytest.raises(ArtifactDispatchError, match="compatible declarations"):
        asyncio.run(service.dispatch(
            workspace_id="workspace-a", model=make_model(("application/pdf",)),
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "text", "format": "text/plain", "inline_data": "hello",
            }]),
        ))
    reference = ArtifactReference(
        artifact_id="artifact:input01",
        sha256=hashlib.sha256(artifacts.content).hexdigest(),
        byte_length=len(artifacts.content),
        media_type="text/plain",
        format="text/plain",
    )
    with pytest.raises(ArtifactDispatchError, match="not found in this workspace"):
        asyncio.run(service.dispatch(
            workspace_id="workspace-b", model=make_model(artifact_reference=True),
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "text", "format": "text/plain", "artifact": reference.model_dump(),
            }]),
            data_sharing_authorized=True,
        ))
    assert providers.calls == []


def test_artifact_dispatch_validates_supported_input_and_output_string_contracts():
    artifacts = FakeArtifacts()
    providers = FakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    model = make_model(
        input_schema={"type": "string", "minLength": 5, "maxLength": 20},
        output_schema={"type": "string", "enum": ["approved"]},
    )
    with pytest.raises(ArtifactDispatchError, match="length constraints"):
        asyncio.run(service.dispatch(
            workspace_id="workspace-a", model=model,
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "text", "format": "text/plain", "inline_data": "tiny",
            }]),
        ))
    assert providers.calls == []

    with pytest.raises(ArtifactDispatchError, match="enum value"):
        asyncio.run(service.dispatch(
            workspace_id="workspace-a", model=model,
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "text", "format": "text/plain", "inline_data": "valid input",
            }]),
        ))
    assert len(providers.calls) == 1
    assert artifacts.saved == []


def test_artifact_dispatch_rejects_unsupported_schema_before_provider_execution():
    providers = FakeProviders()
    service = ArtifactDispatchService(FakeArtifacts(), providers)
    with pytest.raises(ArtifactDispatchError, match="unsupported keywords"):
        asyncio.run(service.dispatch(
            workspace_id="workspace-a",
            model=make_model(input_schema={"type": "string", "pattern": "^safe"}),
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "text", "format": "text/plain", "inline_data": "safe input",
            }]),
        ))
    assert providers.calls == []

    with pytest.raises(ArtifactDispatchError, match="unsupported keywords"):
        asyncio.run(service.dispatch(
            workspace_id="workspace-a",
            model=make_model(output_schema={"type": "string", "pattern": "^safe"}),
            envelope=UniversalInputEnvelope(parts=[{
                "content_kind": "text", "format": "text/plain", "inline_data": "safe input",
            }]),
        ))
    assert providers.calls == []


def test_artifact_dispatch_supports_declared_structured_json_input_and_output():
    artifacts = FakeArtifacts()
    providers = JsonFakeProviders()
    service = ArtifactDispatchService(artifacts, providers)

    result = asyncio.run(service.dispatch(
        workspace_id="workspace-a",
        model=make_json_model(),
        envelope=UniversalInputEnvelope(parts=[{
            "content_kind": "structured_data",
            "format": "application/json",
            "media_type": "application/json",
            "inline_data": {"task": "summarize", "items": [1, 2]},
        }]),
        output_format="application/json",
    ))

    assert '"task":"summarize"' in providers.calls[0]["prompt"]
    assert artifacts.saved[0][1] == b'{"accepted":true,"count":2}'
    assert artifacts.saved[0][2:4] == ("application/json", "application/json")
    output_part = result["output"]["parts"][0]
    assert output_part["content_kind"] == "structured_data"
    assert output_part["format"] == "application/json"
    assert output_part["artifact"]["artifact_id"] == "artifact:output01"


def test_json_null_is_a_present_inline_payload():
    envelope = UniversalInputEnvelope(parts=[{
        "content_kind": "structured_data", "format": "application/json",
        "media_type": "application/json", "inline_data": None,
    }])
    providers = JsonFakeProviders()

    asyncio.run(ArtifactDispatchService(FakeArtifacts(), providers).dispatch(
        workspace_id="workspace-a", model=make_json_model(), envelope=envelope,
        output_format="application/json",
    ))

    assert 'structured_data input (application/json):\nnull' in providers.calls[0]["prompt"]


def test_trusted_registered_adapter_handles_an_unknown_typed_format():
    custom_format = "application/x-private-record-r17"
    model = make_model()
    model.metadata.input_contracts = [IOFormatContract(format=custom_format, media_type=custom_format)]
    model.metadata.output_contracts = [IOFormatContract(format=custom_format, media_type=custom_format)]
    providers = FakeProviders()
    artifacts = FakeArtifacts()
    service = ArtifactDispatchService(artifacts, providers, adapters=[PrivateRecordAdapter()])

    result = asyncio.run(service.dispatch(
        workspace_id="workspace-a", model=model,
        envelope=UniversalInputEnvelope(parts=[{
            "content_kind": "private_record", "format": custom_format,
            "media_type": custom_format, "inline_data": {"value": "new model family"},
        }]),
        output_format=custom_format,
    ))

    assert "private record: new model family" in providers.calls[0]["prompt"]
    assert artifacts.saved[0][1:4] == (b"safe generated output", custom_format, custom_format)
    assert result["output"]["parts"][0]["content_kind"] == "private_record"


def test_trusted_artifact_adapter_source_tampering_blocks_later_dispatch(tmp_path, monkeypatch):
    source_path = tmp_path / "private_artifact_adapter.py"
    source = (
        "class PrivateAdapter:\n"
        "    content_kind = 'private_record'\n"
        "    format = 'application/x-private-record-r92'\n"
        "    media_type = 'application/x-private-record-r92'\n"
        "    def resolve_input(self, service, workspace_id, part, contract, data_sharing_authorized): return 'record'\n"
        "    def validate_contract(self, service, contract, label): return None\n"
        "    def serialize_output(self, service, response, contract): return str(response).encode()\n"
    )
    source_path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("nads_private_artifact_adapter", source_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    adapter = module.PrivateAdapter()
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    manifest = {"state": "trusted", "kind": "artifact_adapter", "package_sha256": digest,
                "metadata": {"content_kind": adapter.content_kind, "format": adapter.format,
                             "media_type": adapter.media_type}}

    class Repository:
        def get(self, extension_id):
            return dict(manifest)

    repository_module = importlib.import_module("app.database.trusted_extension_repository")
    monkeypatch.setattr(repository_module, "trusted_extension_repository", Repository())
    service = ArtifactDispatchService(FakeArtifacts(), FakeProviders(), adapters=[])
    service.register_trusted_extension("private-artifact-r92", adapter, str(source_path))
    source_path.write_text(source + "# changed after approval\n", encoding="utf-8")
    with pytest.raises(ArtifactDispatchError, match="approval is missing or revoked"):
        service._adapter_for(adapter.content_kind, adapter.format)


def test_artifact_dispatch_requires_consent_for_json_artifact_and_rejects_invalid_output():
    artifacts = FakeArtifacts()
    artifacts.content = b'{"message":"artifact input"}'
    artifacts.get = lambda workspace_id, artifact_id: {
        "content": artifacts.content,
        "sha256": hashlib.sha256(artifacts.content).hexdigest(),
        "byte_length": len(artifacts.content),
        "media_type": "application/json",
        "format": "application/json",
    } if workspace_id == "workspace-a" and artifact_id == "artifact:input01" else None
    reference = ArtifactReference(
        artifact_id="artifact:input01",
        sha256=hashlib.sha256(artifacts.content).hexdigest(),
        byte_length=len(artifacts.content),
        media_type="application/json",
        format="application/json",
    )
    providers = JsonFakeProviders()
    service = ArtifactDispatchService(artifacts, providers)
    envelope = UniversalInputEnvelope(parts=[{
        "content_kind": "structured_data",
        "format": "application/json",
        "media_type": "application/json",
        "artifact": reference.model_dump(),
    }])

    with pytest.raises(ArtifactDataSharingDenied):
        asyncio.run(service.dispatch(
            workspace_id="workspace-a", model=make_json_model(artifact_reference=True),
            envelope=envelope, output_format="application/json",
        ))
    assert providers.calls == []

    invalid = FakeProviders()
    invalid.response = "unused"
    async def invalid_generate(**kwargs):
        invalid.calls.append(kwargs)
        return ExecutionResult(
            provider=kwargs["provider_name"], model_id=kwargs["model"], response="not-json",
        )
    invalid.generate = invalid_generate
    with pytest.raises(ArtifactDispatchError, match="not valid JSON"):
        asyncio.run(ArtifactDispatchService(artifacts, invalid).dispatch(
            workspace_id="workspace-a", model=make_json_model(artifact_reference=True),
            envelope=envelope, data_sharing_authorized=True,
            output_format="application/json",
        ))
    assert invalid.calls[0]["prompt"].find("artifact input") >= 0
    assert artifacts.saved == []
