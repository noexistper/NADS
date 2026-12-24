import asyncio
import hashlib

import pytest

from app.schemas.content import ArtifactReference, IOFormatContract, UniversalInputEnvelope
from app.schemas.execution import ExecutionResult
from app.schemas.model import ModelCapabilities, ModelMetadata, ModelRecord, ModelStatus
from app.workspaces.artifact_dispatch import (
    ArtifactDataSharingDenied,
    ArtifactDispatchError,
    ArtifactDispatchService,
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


class FakeArtifacts:
    def __init__(self):
        self.saved = []
        self.content = b"artifact input"

    def get(self, workspace_id, artifact_id):
        if workspace_id != "workspace-a" or artifact_id != "artifact:input01":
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
        return ArtifactReference(
            artifact_id="artifact:output01",
            sha256=hashlib.sha256(content).hexdigest(),
            byte_length=len(content),
            media_type=media_type,
            format=format,
        )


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
