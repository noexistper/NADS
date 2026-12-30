
import math
from typing import Any

from app.schemas.model import ModelRecord

class ModelEvaluator:
    """
    Evidence-based model intelligence evaluator.

    Evaluates:
    - Capability confidence
    - Task suitability
    - Model readiness
    - Evidence quality
    - Metadata completeness
    - Available cost information

    This evaluator does not perform actual model benchmarks
    or execute model inference tests.
    """

    CAPABILITY_TAGS = {
        "reasoning": {
            "reasoning",
            "reasoning-model",
            "chain-of-thought",
            "chain_of_thought",
        },
        "coding": {
            "code",
            "coding",
            "code-generation",
            "code_generation",
            "codegen",
            "programming",
        },
        "vision": {
            "vision",
            "image-input",
            "image_input",
            "visual-question-answering",
            "image-to-text",
        },
        "audio": {
            "audio",
            "speech-recognition",
            "automatic-speech-recognition",
            "text-to-speech",
            "speech-synthesis",
        },
        "tools": {
            "tools",
            "tool-use",
            "tool_use",
            "function-calling",
            "function_calling",
        },
        "thinking": {
            "thinking",
            "thinking-model",
            "extended-thinking",
        },
        "embeddings": {
            "embedding",
            "embeddings",
            "feature-extraction",
        },
        "image_generation": {
            "text-to-image",
            "text_to_image",
            "image-generation",
            "image_generation",
        },
        "video_generation": {
            "text-to-video",
            "text_to_video",
            "video-generation",
            "video_generation",
        },
    }

    TASK_REQUIREMENTS = {
        "reasoning": ["reasoning"],
        "coding": ["coding"],
        "vision": ["vision"],
        "audio": ["audio"],
        "tool_use": ["tools"],
        "embeddings": ["embeddings"],
        "image_generation": ["image_generation"],
        "video_generation": ["video_generation"],
    }

    def register_capability(self, capability: str, tags: set[str] | None = None) -> None:
        name = capability.strip().lower().replace("-", "_")
        if not name or len(name) > 80:
            raise ValueError("Capability names must contain 1 to 80 characters.")
        self.CAPABILITY_TAGS[name] = {
            str(tag).strip().lower() for tag in (tags or set()) if str(tag).strip()
        }

    def register_task_requirements(self, task: str, capabilities: list[str]) -> None:
        name = task.strip().lower()
        normalized = [item.strip().lower() for item in capabilities]
        if not name or len(name) > 120 or any(not item or len(item) > 80 for item in normalized):
            raise ValueError("Task and capability names must be non-empty and bounded.")
        self.TASK_REQUIREMENTS[name] = list(dict.fromkeys(normalized))

    METADATA_FIELDS = {
        "context_length": "Context length",
        "parameter_size": "Parameter size",
        "quantization": "Quantization",
        "architecture": "Architecture",
        "licence": "Licence",
    }

    def _normalise_tags(self, model: ModelRecord) -> set[str]:
        return {
            str(tag).strip().lower()
            for tag in model.tags
            if tag
        }

    def _evaluate_capabilities(
        self,
        model: ModelRecord,
    ) -> dict[str, Any]:

        registered = model.capabilities.model_dump()
        tags = self._normalise_tags(model)

        evaluated = {}
        inferred = {}
        unknown = []
        evidence = {}

        counts = {
            "verified": 0,
            "declared": 0,
            "inferred": 0,
            "unknown": 0,
        }

        for capability, recognised_tags in self.CAPABILITY_TAGS.items():

            registered_value = registered.get(capability, False)

            source_status = model.capability_evidence_status(capability, default="unknown")

            matching_tags = sorted(
                tags.intersection(recognised_tags)
            )

            if registered_value is True and source_status == "expired":
                status = "unknown"
                source = "expired_capability_evidence"

            elif registered_value is True and source_status == "verified":

                status = "verified"
                source = "provider_or_runtime_verification"

            elif registered_value is True:

                status = "declared"
                source = "registered_provider_metadata"

            elif matching_tags:

                status = "inferred"
                source = "exact_metadata_tags"
                inferred[capability] = True

            else:

                status = "unknown"
                source = None
                unknown.append(capability)

            evaluated[capability] = status in {
                "verified",
                "declared",
                "inferred",
            }

            counts[status] += 1

            evidence[capability] = {
                "status": status,
                "source": source,
                "matched_tags": matching_tags,
            }

        # Open vocabulary capabilities use only their explicit registry
        # evidence. Names are not used to infer model behavior.
        for capability, registered_value in registered.items():
            if capability in self.CAPABILITY_TAGS:
                continue
            source_status = model.capability_evidence_status(capability)
            if registered_value is True and source_status == "expired":
                status, source = "unknown", "expired_capability_evidence"
                unknown.append(capability)
            elif registered_value is True and source_status == "verified":
                status, source = "verified", "provider_or_runtime_verification"
            elif registered_value is True and source_status == "declared":
                status, source = "declared", "registered_provider_metadata"
            elif registered_value is True and source_status == "inferred":
                status, source = "inferred", "registered_inference"
                inferred[capability] = True
            else:
                status, source = "unknown", None
                unknown.append(capability)

            evaluated[capability] = status in {"verified", "declared", "inferred"}
            counts[status] += 1
            evidence[capability] = {
                "status": status,
                "source": source,
                "matched_tags": [],
            }

        return {
            "registered": registered,
            "evaluated": evaluated,
            "inferred": inferred,
            "unknown": unknown,
            "evidence": evidence,
            "counts": counts,
        }

    def _evaluate_task_suitability(
        self,
        capability_result: dict[str, Any],
        execution_evidence: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:

        evidence = capability_result["evidence"]
        suitability = {}

        for task, requirements in self.TASK_REQUIREMENTS.items():

            required_results = []

            for capability in requirements:
                status = evidence[capability]["status"]

                required_results.append(status)

            if all(status == "verified" for status in required_results):
                level = "verified"

            elif all(
                status in {"verified", "declared"}
                for status in required_results
            ):
                level = "declared"

            elif any(
                status in {"verified", "declared", "inferred"}
                for status in required_results
            ):
                level = "potential"

            else:
                level = "unknown"

            measured = execution_evidence.get(task)
            suitability[task] = {
                "level": f"measured_{measured['status']}" if measured else level,
                "capability_level": level,
                "required_capabilities": requirements,
                "evidence": required_results,
                "benchmark_performed": task in execution_evidence,
                "execution_evidence": measured,
            }

        for category, measured in execution_evidence.items():
            if category not in suitability:
                suitability[category] = {
                    "level": f"measured_{measured['status']}",
                    "required_capabilities": [],
                    "evidence": [],
                    "benchmark_performed": True,
                    "execution_evidence": measured,
                }
        return suitability

    @staticmethod
    def _normalise_execution_evidence(rows: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
        """Keep only persisted, aggregate results from completed benchmark inference."""
        evidence = {}
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            category = row.get("category")
            runs = row.get("benchmark_runs")
            total = row.get("total_tests")
            passed = row.get("passed_tests")
            score = row.get("average_score_percent")
            duration = row.get("average_duration_ms")
            if (not isinstance(category, str) or not category.strip() or
                    type(runs) is not int or runs < 1 or type(total) is not int or total < 1 or
                    type(passed) is not int or not 0 <= passed <= total):
                continue
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 100:
                score = None
            if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration < 0:
                duration = None
            evidence[category] = {
                "benchmark_runs": runs,
                "average_score_percent": score,
                "total_tests": total,
                "passed_tests": passed,
                "pass_rate_percent": round(passed / total * 100, 2),
                "average_duration_ms": duration,
                "status": "passed" if passed == total else "partial" if passed else "failed",
                "source": "persisted_model_benchmark_execution",
            }
        return evidence

    def _evaluate_metadata(
        self,
        model: ModelRecord,
    ) -> dict[str, Any]:

        metadata = {
            field: getattr(model.metadata, field)
            for field in self.METADATA_FIELDS
        }

        available = sum(
            value is not None and value != ""
            for value in metadata.values()
        )

        total = len(metadata)

        score = round((available / total) * 100) if total else 0

        return {
            "score": score,
            "available_fields": available,
            "total_fields": total,
            "fields": {
                field: {
                    "label": self.METADATA_FIELDS[field],
                    "available": value is not None and value != "",
                    "value": value,
                }
                for field, value in metadata.items()
            },
        }

    def _evaluate_readiness(
        self,
        model: ModelRecord,
        metadata_result: dict[str, Any],
    ) -> dict[str, Any]:

        status = model.status.value

        runtime_available = status in {
            "available",
            "deployed",
        }

        if status == "error":
            readiness = "error"

        elif status == "offline":
            readiness = "offline"

        elif not runtime_available:
            readiness = "discovered_only"

        elif metadata_result["score"] >= 60:
            readiness = "available_with_metadata"

        else:
            readiness = "available_with_limited_metadata"

        return {
            "readiness": readiness,
            "runtime_available": runtime_available,
            "runtime_status": status,
            "execution_tested": False,
            "note": (
                "Runtime status indicates provider availability, "
                "not successful end-to-end inference."
            ),
        }

    def _evaluate_evidence_quality(
        self,
        capability_result: dict[str, Any],
    ) -> dict[str, Any]:

        counts = capability_result["counts"]
        total = sum(counts.values())

        if total == 0:
            score = 0
        else:
            weighted = (
                counts["verified"] * 1.0
                + counts["declared"] * 0.75
                + counts["inferred"] * 0.4
            )

            score = round((weighted / total) * 100)

        return {
            "score": score,
            "counts": counts,
            "method": "evidence_weighted",
            "note": (
                "Evidence quality is not a performance benchmark "
                "or a guarantee of capability."
            ),
        }

    def _evaluate_cost(
        self,
        model: ModelRecord,
    ) -> dict[str, Any]:

        input_cost = model.cost_per_million_input_tokens
        output_cost = model.cost_per_million_output_tokens

        return {
            "pricing_available": (
                input_cost is not None or output_cost is not None
            ),
            "currency": "USD",
            "unit": "per million tokens",
            "input_cost": input_cost,
            "output_cost": output_cost,
            "note": (
                "Missing pricing means unknown, not free."
            ),
        }

    def evaluate(
        self,
        model: ModelRecord,
        execution_evidence: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:

        capability_result = self._evaluate_capabilities(model)

        metadata_result = self._evaluate_metadata(model)

        readiness_result = self._evaluate_readiness(
            model,
            metadata_result,
        )

        evidence_result = self._evaluate_evidence_quality(
            capability_result,
        )

        measured = self._normalise_execution_evidence(execution_evidence)
        task_suitability = self._evaluate_task_suitability(capability_result, measured)
        readiness_result["execution_tested"] = bool(measured)
        if measured:
            readiness_result["note"] = (
                "Provider availability is supplemented by persisted benchmark inference results; "
                "these results apply only to the recorded benchmark categories."
            )

        counts = capability_result["counts"]

        # Preserve the original evaluator's output fields.
        return {
            "model_id": model.model_id,
            "model_name": model.name,
            "provider": model.provider,

            "runtime": {
                "status": model.status.value,
                "available": readiness_result["runtime_available"],
            },

            "scores": {
                "metadata_completeness": metadata_result["score"],
                "confirmed_capabilities": (
                    counts["verified"] + counts["declared"]
                ),
                "inferred_capabilities": counts["inferred"],
                "evidence_quality": evidence_result["score"],
            },

            "registered_capabilities": capability_result["registered"],

            "inferred_capabilities": capability_result["inferred"],

            "unknown_capabilities": capability_result["unknown"],

            "evaluated_capabilities": capability_result["evaluated"],

            "capability_evidence": capability_result["evidence"],

            "capability_confidence": counts,

            "task_suitability": task_suitability,

            "execution_evidence": measured,

            "readiness": readiness_result,

            "evidence_quality": evidence_result,

            "metadata_completeness": {
                field: details["available"]
                for field, details in metadata_result["fields"].items()
            },

            "metadata_assessment": metadata_result,

            "cost_assessment": self._evaluate_cost(model),

            "assessment": {
                "confirmed_count": (
                    counts["verified"] + counts["declared"]
                ),
                "verified_count": counts["verified"],
                "declared_count": counts["declared"],
                "inferred_count": counts["inferred"],
                "unknown_count": counts["unknown"],
                "metadata_fields_available": (
                    metadata_result["available_fields"]
                ),
                "metadata_fields_total": (
                    metadata_result["total_fields"]
                ),
                "evaluation_method": "evidence_based",
                "benchmark_performed": bool(measured),
                "execution_tested": bool(measured),
            },
        }

model_evaluator = ModelEvaluator()
