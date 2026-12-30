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


def test_evaluator_separates_measured_execution_from_declared_capability():
    model = ModelRecord(
        model_id="local:benchmarked-model",
        name="Benchmarked Model",
        provider="local",
        provider_type=ProviderType.LOCAL,
        status=ModelStatus.AVAILABLE,
        capabilities=ModelCapabilities(coding=True),
        capability_evidence={"coding": "declared"},
    )

    result = ModelEvaluator().evaluate(model, execution_evidence=[{
        "category": "coding",
        "benchmark_runs": 2,
        "average_score_percent": 75.0,
        "total_tests": 4,
        "passed_tests": 3,
        "average_duration_ms": 1200.0,
    }, {
        "category": "repair",
        "benchmark_runs": 1,
        "average_score_percent": 0,
        "total_tests": 2,
        "passed_tests": 0,
        "average_duration_ms": 2400,
    }])

    assert result["task_suitability"]["coding"]["level"] == "measured_partial"
    assert result["task_suitability"]["coding"]["capability_level"] == "declared"
    assert result["task_suitability"]["coding"]["benchmark_performed"] is True
    assert result["task_suitability"]["coding"]["execution_evidence"]["status"] == "partial"
    assert result["task_suitability"]["repair"]["level"] == "measured_failed"
    assert result["task_suitability"]["repair"]["execution_evidence"]["status"] == "failed"
    assert result["readiness"]["execution_tested"] is True
    assert result["assessment"]["benchmark_performed"] is True
