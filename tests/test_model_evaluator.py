from app.intelligence.model_evaluator import ModelEvaluator
from app.schemas.model import (
    ModelCapabilities,
    ModelMetadata,
    ModelRecord,
    ModelStatus,
    ProviderType,
)


def test_evaluator_keeps_tag_inference_separate_from_confirmation():
    model = ModelRecord(
        model_id="huggingface:example-coder",
        name="Example Coder",
        provider="huggingface",
        provider_type=ProviderType.HUGGINGFACE,
        status=ModelStatus.DISCOVERED,
        capabilities=ModelCapabilities(),
        tags=["coding"],
    )

    result = ModelEvaluator().evaluate(model)

    assert result["inferred_capabilities"] == {"coding": True}
    assert result["capability_evidence"]["coding"]["status"] == "inferred"
    assert result["scores"]["confirmed_capabilities"] == 0
    assert result["task_suitability"]["coding"]["level"] == "potential"
    assert result["readiness"]["readiness"] == "discovered_only"


def test_evaluator_reports_verified_capability_metadata_and_pricing():
    model = ModelRecord(
        model_id="ollama:verified-coder",
        name="Verified Coder",
        provider="ollama",
        provider_type=ProviderType.LOCAL,
        status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(coding=True),
        capability_evidence={"coding": "verified"},
        metadata=ModelMetadata(
            context_length=8192,
            parameter_size="7B",
            architecture="transformer",
        ),
        cost_per_million_input_tokens=0.25,
        cost_per_million_output_tokens=0.75,
    )

    result = ModelEvaluator().evaluate(model)

    assert result["capability_evidence"]["coding"]["status"] == "verified"
    assert result["task_suitability"]["coding"]["level"] == "verified"
    assert result["readiness"]["runtime_available"] is True
    assert result["cost_assessment"]["pricing_available"] is True
    assert result["cost_assessment"]["input_cost"] == 0.25


def test_evaluator_accepts_registered_open_vocabulary_capability():
    evaluator = ModelEvaluator()
    evaluator.register_capability("robotics_navigation", {"rover-control"})
    evaluator.register_task_requirements(
        "mobile_robot_route_planning", ["robotics_navigation"]
    )
    model = ModelRecord(
        model_id="lab:private-route-model-r17",
        name="Private Route Model R17",
        provider="lab",
        provider_type="research-runtime",
        status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(robotics_navigation=True),
        capability_evidence={"robotics_navigation": "verified"},
        tags=["rover-control"],
    )

    result = evaluator.evaluate(model)

    assert result["capability_evidence"]["robotics_navigation"]["status"] == "verified"
    assert result["task_suitability"]["mobile_robot_route_planning"]["level"] == "verified"
