import pytest
from pydantic import ValidationError

from app.intelligence.io_compatibility import IOCompatibilityEvaluator
from app.schemas.content import (
    ArtifactReference,
    ContentPart,
    IOFormatContract,
    UniversalInputEnvelope,
    UniversalOutputEnvelope,
)
from app.schemas.model import ModelMetadata, ModelRecord, ModelStatus


def test_open_format_contracts_compare_exactly_and_report_unknown_separately():
    model = ModelRecord(
        model_id="private:spatial-r17",
        name="Private Spatial R17",
        provider="lab-gateway",
        provider_type="private-runtime",
        status=ModelStatus.DISCOVERED,
        metadata=ModelMetadata(
            input_contracts=[
                IOFormatContract(
                    format="spatial_tensor/v2",
                    media_type="application/vnd.lab.spatial+json",
                    version="2",
                )
            ],
            output_formats=["trajectory/v1"],
        ),
    )
    evaluator = IOCompatibilityEvaluator()

    compatible = evaluator.evaluate(
        model, ["spatial_tensor/v2"], ["trajectory/v1"]
    )
    incompatible = evaluator.evaluate(
        model, ["application/pdf"], ["trajectory/v1"]
    )
    unknown_model = model.model_copy(update={"metadata": ModelMetadata()})
    unknown = evaluator.evaluate(unknown_model, ["spatial_tensor/v2"], [])

    assert compatible["state"] == "compatible"
    assert compatible["schema_validation_performed"] is False
    assert incompatible["state"] == "incompatible"
    assert unknown["state"] == "unknown"


def test_versioned_content_envelope_accepts_custom_artifact_reference():
    artifact = ArtifactReference(
        artifact_id="artifact:opaque-01",
        sha256="a" * 64,
        byte_length=4096,
        media_type="application/vnd.lab.trajectory+json",
        format="trajectory/v1",
        provenance={"provider": "lab-gateway", "model_id": "private:spatial-r17"},
    )
    envelope = UniversalInputEnvelope(
        contract_version="custom-contract-7",
        parts=[
            ContentPart(
                content_kind="predicted-trajectory",
                format="trajectory/v1",
                media_type="application/vnd.lab.trajectory+json",
                artifact=artifact,
            )
        ],
    )
    result = UniversalOutputEnvelope(
        contract_version=envelope.contract_version,
        parts=[ContentPart(content_kind="summary", format="text/plain", inline_data="route safe")],
    )

    assert envelope.parts[0].artifact.sha256 == "a" * 64
    assert result.parts[0].inline_data == "route safe"


def test_content_part_rejects_ambiguous_or_oversized_inline_payloads():
    with pytest.raises(ValidationError):
        ContentPart(content_kind="text", format="text/plain")
    with pytest.raises(ValidationError):
        ContentPart(
            content_kind="text",
            format="text/plain",
            inline_data="x",
            artifact=ArtifactReference(
                artifact_id="artifact:01",
                sha256="b" * 64,
                byte_length=1,
                media_type="text/plain",
                format="text/plain",
            ),
        )
    with pytest.raises(ValidationError):
        ContentPart(
            content_kind="text",
            format="text/plain",
            inline_data="x" * 1_000_001,
        )
