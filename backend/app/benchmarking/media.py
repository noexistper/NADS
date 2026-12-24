"""Execute a fixed workspace fixture through the same adapters as durable handovers."""

import time
import psutil

from app.benchmarking.benchmark_engine import BenchmarkEngine
from app.schemas.content import UniversalInputEnvelope
from app.workspaces.artifact_dispatch import ArtifactDataSharingDenied, ArtifactDispatchError


async def run_media_benchmark(service, workspace_id, model, definition, request):
    if not request.data_sharing_authorized:
        raise ArtifactDataSharingDenied("Explicit sharing approval is required for this benchmark.")
    operation = definition.get("operation")
    needs_fixture = operation in {"image_input", "audio_transcription"}
    if not operation or needs_fixture != bool(request.fixture):
        raise ArtifactDispatchError("Select the fixture required by this media definition.")
    fixture = request.fixture
    if fixture and (fixture.format != fixture.media_type or fixture.byte_length > 5_000_000):
        raise ArtifactDispatchError("Use a typed media artifact of at most 5 MB.")

    def parameters(test):
        parts = []
        if operation != "audio_transcription":
            parts.append({"content_kind": "text", "format": "text/plain", "inline_data": test["prompt"]})
        if fixture:
            parts.append({"content_kind": "image" if operation == "image_input" else "audio",
                          "format": fixture.format, "media_type": fixture.media_type, "artifact": fixture})
        return dict(workspace_id=workspace_id, model=model, envelope=UniversalInputEnvelope(parts=parts),
                    voice=definition.get("voice"), output_format=definition["output_format"],
                    data_sharing_authorized=request.data_sharing_authorized, record_history=False,
                    paid_execution_authorized=request.paid_execution_authorized)

    for test in definition["prompts"]:
        await service.dispatch(**parameters(test), preflight=True)

    async def measure(test):
        start = time.monotonic()
        before = psutil.virtual_memory().available
        result = await service.dispatch(**parameters(test))
        reference = result["output"]["parts"][0]["artifact"]
        stored = service.artifacts.get(workspace_id, reference["artifact_id"])
        if not stored or stored["sha256"] != reference["sha256"]:
            raise ArtifactDispatchError("Benchmark output could not be verified.")
        measurement = {
            "workspace_id": workspace_id, "fixture_sha256": fixture.sha256 if fixture else None,
            "output": {key: reference[key] for key in ("artifact_id", "format", "sha256", "byte_length")},
            "wall_time_ms": round((time.monotonic() - start) * 1000, 3),
            "host_available_bytes_before": before,
            "host_available_bytes_after": psutil.virtual_memory().available,
        }
        return {"success": True, "measurement": measurement, "usage": result["usage"],
                "metadata": {"cost": result["cost"]}, "execution_time_ms": result["execution_time_ms"],
                "response": stored["content"].decode("utf-8") if reference["format"] == "text/plain" else None}

    return await BenchmarkEngine(service.providers, task_loader=lambda: {request.category: definition}).run_benchmark(
        model.provider, model.model_id, [request.category], budget_scope_id=workspace_id, media_dispatch=measure,
    )
