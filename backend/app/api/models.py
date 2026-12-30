
from fastapi import APIRouter, Depends, HTTPException, Query
from datetime import datetime, timezone
import re
from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator

from app.providers.ollama import OllamaProvider
from app.database.model_repository import model_repository
from app.database.model_change_repository import model_change_repository
from app.database.model_lifecycle_repository import model_lifecycle_repository
from app.database.model_selection_policy_repository import model_selection_policy_repository
from app.database.benchmark_repository import benchmark_repository
from app.intelligence.model_registry import model_registry
from app.intelligence.model_evaluator import model_evaluator
from app.intelligence.io_compatibility import io_compatibility_evaluator
from app.providers import provider_manager
from app.providers.provider_manager import ProviderExecutionNotAuthorized
from app.schemas.model import (
    CustomModelRegistration,
    CapabilityEvidenceDetail,
    ModelRecord,
    ModelMetadata,
    ModelStatus,
    ProviderType,
)
from app.security.api_key import get_current_principal_id, require_api_key, require_operator


router = APIRouter(
    prefix="/api/v1/models",
    tags=["Model Intelligence"],
    dependencies=[Depends(require_api_key)],
)


class ModelPricingUpdateRequest(BaseModel):
    model_config = {"extra": "forbid"}

    currency: Literal["USD"] = "USD"
    input_cost_per_million_tokens: float | None = Field(default=None, ge=0, le=1_000_000)
    output_cost_per_million_tokens: float | None = Field(default=None, ge=0, le=1_000_000)


class CapabilityEvidenceUpdateRequest(BaseModel):
    model_config = {"extra": "forbid"}

    model_id: str = Field(min_length=1, max_length=512)
    status: Literal["declared", "inferred"]
    source: str = Field(min_length=1, max_length=160)
    expires_at: datetime | None = None

    @field_validator("source")
    @classmethod
    def trim_source(cls, value):
        return value.strip()

    @field_validator("expires_at")
    @classmethod
    def require_timezone(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("Capability evidence expiry must include a timezone.")
        return value


class ModelSelectionPolicyUpdateRequest(BaseModel):
    model_config = {"extra": "forbid"}

    selection_mode: Literal["manual", "recommend_then_confirm", "authorized_auto"]
    allowed_provider_names: list[str] = Field(default_factory=list, max_length=100)
    preferred_model_ids: list[str] = Field(default_factory=list, max_length=200)
    pinned_model_ids: list[str] = Field(default_factory=list, max_length=200)
    excluded_model_ids: list[str] = Field(default_factory=list, max_length=200)
    local_only: bool = False
    project_id: str | None = Field(default=None, min_length=8, max_length=80)

    @classmethod
    def _normalize_names(cls, values):
        if not isinstance(values, list):
            return values
        output = []
        seen = set()
        for value in values:
            if not isinstance(value, str):
                raise ValueError("Selection policy entries must be text identifiers.")
            value = value.strip()
            if not value or len(value) > 512:
                raise ValueError("Selection policy identifiers must contain 1 to 512 characters.")
            folded = value.casefold()
            if folded in seen:
                continue
            seen.add(folded)
            output.append(value)
        return output

    @model_validator(mode="before")
    @classmethod
    def normalize_policy_lists(cls, obj):
        if isinstance(obj, dict):
            obj = dict(obj)
            for key in ("allowed_provider_names", "preferred_model_ids", "pinned_model_ids", "excluded_model_ids"):
                obj[key] = cls._normalize_names(obj.get(key, []))
        return obj


@router.get("/selection-policy")
async def get_model_selection_policy(
    project_id: str | None = Query(default=None, min_length=8, max_length=80),
    role: str = Depends(require_api_key),
):
    owner_id = get_current_principal_id() if role != "admin" else None
    try:
        return {
            "policy": model_selection_policy_repository.get_policy(owner_id, project_id=project_id),
            "history": model_selection_policy_repository.list_history(
                20, owner_id=owner_id, project_id=project_id,
            ),
        }
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error


@router.put("/selection-policy", dependencies=[Depends(require_operator)])
async def update_model_selection_policy(
    request: ModelSelectionPolicyUpdateRequest,
    actor_role: str = Depends(require_operator),
):
    try:
        values = request.model_dump(exclude={"project_id"})
        return model_selection_policy_repository.update_policy(
            values=values, actor_role=actor_role,
            owner_id=get_current_principal_id() if actor_role != "admin" else None,
            project_id=request.project_id,
        )
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


# Existing live Ollama endpoint.
@router.get("/local")
async def get_local_models():

    provider = OllamaProvider()

    available = await provider.is_available()

    if not available:
        return {
            "connected": False,
            "provider": "ollama",
            "model_count": 0,
            "models": []
        }

    models = await provider.discover_models()

    snapshot = {
        "connected": True,
        "provider": "ollama",
        "model_count": len(models),
        "models": models
    }


# Inventory statistics.
# Specific routes must be registered before the catch-all model route.
@router.get("/stats/overview")
async def get_model_statistics():

    models = model_repository.list_all(limit=1000)

    providers = {}

    for model in models:
        provider = model["provider"]

        providers[provider] = providers.get(provider, 0) + 1

    return {
        "total_models": model_repository.count(),
        "providers": providers
    }


# Persistent model inventory.
@router.get("/")
async def get_all_models(
    provider: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
):

    models = model_repository.list_all(
        provider=provider,
        limit=limit
    )

    return {
        "total": len(models),
        "provider_filter": provider,
        "models": models
    }


@router.post("/custom", dependencies=[Depends(require_operator)])
async def register_custom_model(request: CustomModelRegistration):
    model_id = (
        request.model_id
        if request.model_id.startswith("custom:")
        else f"custom:{request.model_id}"
    )
    existing = model_repository.get(model_id)
    if existing and existing.get("provider") != "custom":
        raise HTTPException(
            status_code=409,
            detail="That model ID is already registered by another provider.",
        )

    model = ModelRecord(
        model_id=model_id,
        name=request.name,
        provider="custom",
        provider_type=ProviderType.CUSTOM,
        status=ModelStatus.DISCOVERED,
        capabilities=request.capabilities,
        capability_evidence={
            name: "declared"
            for name, enabled in request.capabilities.model_dump().items()
            if enabled is True
        },
        capability_evidence_details={
            name: {"source": "operator_custom_model_registration", "observed_at": datetime.now(timezone.utc)}
            for name, enabled in request.capabilities.model_dump().items()
            if enabled is True
        },
        metadata=ModelMetadata(
            input_formats=request.input_formats,
            output_formats=request.output_formats,
            input_contracts=request.input_contracts,
            output_contracts=request.output_contracts,
        ),
        api_endpoint=request.api_endpoint,
        cost_per_million_input_tokens=request.cost_per_million_input_tokens,
        cost_per_million_output_tokens=request.cost_per_million_output_tokens,
        tags=["custom", "chat-completions"],
    )
    model_repository.save_many([model])
    model_registry.register(model)

    return model.model_dump(mode="json")


@router.put("/capabilities/{capability}/evidence", dependencies=[Depends(require_operator)])
def update_capability_evidence(capability: str, request: CapabilityEvidenceUpdateRequest):
    model_id = request.model_id
    capability = capability.strip().lower().replace("-", "_")
    if not re.fullmatch(r"[a-z][a-z0-9_.]{0,79}", capability):
        raise HTTPException(status_code=422, detail="Capability identity must be a bounded open-vocabulary label.")
    stored = model_repository.get(model_id)
    if stored is None:
        raise HTTPException(status_code=404, detail=f"Model not found: {model_id}")
    try:
        model = ModelRecord.model_validate(stored)
    except Exception as error:
        raise HTTPException(status_code=409, detail="Stored model record is invalid.") from error
    previous = {
        "enabled": model.capabilities.model_dump().get(capability, False),
        "evidence": model.capability_evidence.get(capability),
        "details": model.capability_evidence_details.get(capability),
    }
    setattr(model.capabilities, capability, True)
    model.capability_evidence[capability] = request.status
    model.capability_evidence_details[capability] = CapabilityEvidenceDetail(
        source=request.source.strip(),
        observed_at=datetime.now(timezone.utc),
        expires_at=request.expires_at,
    )
    model_repository.save_many([model])
    model_registry.register(model)
    model_change_repository.save_many([{
        "model_id": model.model_id, "provider": model.provider,
        "change_type": "capability_evidence_updated",
        "previous_value": str(previous),
        "new_value": f"{request.status}; source={request.source.strip()}; expires_at={request.expires_at}",
        "description": "Operator updated open-vocabulary capability evidence and its expiry boundary.",
    }])
    return {
        "model_id": model.model_id, "capability": capability,
        "enabled": True, "evidence": model.capability_evidence_status(capability),
        "details": model.capability_evidence_details[capability].model_dump(mode="json"),
    }


@router.get("/custom/retired", dependencies=[Depends(require_operator)])
def list_retired_custom_models():
    """Expose only the fields an operator needs to inspect and restore a connection."""
    models = model_repository.list_inactive(provider="custom", limit=200)
    return {"models": [{
        "model_id": item["model_id"],
        "name": item["name"],
        "api_endpoint": item["api_endpoint"],
        "capabilities": item["capabilities"],
        "metadata": item["metadata"],
        "cost_per_million_input_tokens": item["cost_per_million_input_tokens"],
        "cost_per_million_output_tokens": item["cost_per_million_output_tokens"],
        "retired_at": item["last_updated_at"],
    } for item in models]}


@router.delete("/custom/{model_id:path}", dependencies=[Depends(require_operator)])
def deactivate_custom_model(model_id: str):
    model_id = model_id if model_id.startswith("custom:") else f"custom:{model_id}"
    stored = model_repository.get(model_id)
    if stored is None or not stored.get("is_active", True):
        raise HTTPException(status_code=404, detail="Active custom model not found.")
    if stored.get("provider") != "custom":
        raise HTTPException(status_code=409, detail="Only custom-provider models can be retired through this route.")
    if not model_repository.deactivate(model_id, provider="custom"):
        raise HTTPException(status_code=409, detail="Custom model changed before it could be retired.")
    model_registry.remove(model_id)
    model_change_repository.save_many([{
        "model_id": model_id,
        "provider": "custom",
        "change_type": "removed_model",
        "previous_value": "active",
        "new_value": "inactive",
        "description": "Operator retired custom model from active NADS inventory; persisted record and history were preserved.",
    }])
    return {"model_id": model_id, "state": "inactive", "record_preserved": True}


@router.put("/{model_id:path}/pricing", dependencies=[Depends(require_operator)])
def update_model_pricing(model_id: str, request: ModelPricingUpdateRequest):
    stored = model_repository.get(model_id)
    if stored is None:
        raise HTTPException(status_code=404, detail=f"Model not found: {model_id}")
    try:
        model = ModelRecord.model_validate(stored)
    except Exception as error:
        raise HTTPException(status_code=409, detail="Stored model record is invalid.") from error
    previous = {
        "input_cost_per_million_tokens": model.cost_per_million_input_tokens,
        "output_cost_per_million_tokens": model.cost_per_million_output_tokens,
        "currency": model.provider_metadata.get("pricing_currency", "USD"),
        "source": model.provider_metadata.get("pricing_source", "unknown"),
    }
    model.cost_per_million_input_tokens = request.input_cost_per_million_tokens
    model.cost_per_million_output_tokens = request.output_cost_per_million_tokens
    model.provider_metadata = {
        **model.provider_metadata,
        "pricing_currency": request.currency,
        "pricing_source": "operator_configured",
        "pricing_updated_at": datetime.now(timezone.utc).isoformat(),
    }
    model_repository.save_many([model])
    model_registry.register(model)
    model_change_repository.save_many([{
        "model_id": model.model_id,
        "provider": model.provider,
        "change_type": "pricing_updated",
        "field_name": "pricing",
        "previous_value": previous,
        "new_value": {
            "input_cost_per_million_tokens": model.cost_per_million_input_tokens,
            "output_cost_per_million_tokens": model.cost_per_million_output_tokens,
            "currency": request.currency,
            "source": "operator_configured",
        },
        "description": "Operator configured model pricing used for transparent cost estimates.",
    }])
    return {
        "model_id": model.model_id,
        "currency": request.currency,
        "input_cost_per_million_tokens": model.cost_per_million_input_tokens,
        "output_cost_per_million_tokens": model.cost_per_million_output_tokens,
        "source": "operator_configured",
    }


@router.get("/{model_id:path}/lifecycle")
async def get_model_lifecycle(
    model_id: str, project_id: str | None = Query(default=None, min_length=1, max_length=512),
    requested_operation: str | None = Query(default=None, alias="operation", min_length=1, max_length=100),
    role: str = Depends(require_api_key),
):
    stored = model_repository.get(model_id)
    if stored is None:
        raise HTTPException(status_code=404, detail=f"Model not found: {model_id}")
    try:
        model = ModelRecord.model_validate(stored)
    except Exception as error:
        raise HTTPException(
            status_code=409,
            detail="Stored model record is not valid for lifecycle evaluation.",
        ) from error

    provider = provider_manager.get_provider(model.provider)
    extension_trust = provider_manager.extension_trust_status(provider)
    observed_at = datetime.now(timezone.utc).isoformat()
    connectivity = provider_manager.availability_details(model.provider)
    try:
        authentication = (
            provider.authentication_status() if provider is not None else "adapter_missing"
        )
    except Exception:
        authentication = "unknown"
    try:
        scope = provider.availability_scope() if provider is not None else "unknown"
    except Exception:
        scope = "unknown"
    try:
        adapter_contract = (
            provider.adapter_contract()
            if provider is not None and callable(getattr(provider, "adapter_contract", None))
            else {"contract_version": "unknown", "protocol": "unspecified", "operations": []}
        )
    except Exception:
        adapter_contract = {"contract_version": "unknown", "protocol": "unspecified", "operations": []}
    measured = benchmark_repository.execution_evidence(
        model.model_id, owner_id=get_current_principal_id(),
    )
    evaluation = model_evaluator.evaluate(model, execution_evidence=measured)
    selection_denial = None
    try:
        selection_args = dict(
            provider_name=model.provider, model_id=model.model_id,
            execution_scope=getattr(provider, "execution_scope", "external") if provider else "external",
        )
        if project_id is not None:
            selection_args["project_id"] = project_id
        selection_denial = model_selection_policy_repository.permission_reason(**selection_args)
    except Exception:
        selection_denial = "Saved model selection policy could not be verified."

    if provider is not None and not extension_trust.get("execution_allowed", False):
        readiness = "trusted_extension_blocked"
        reason = extension_trust.get("reason", "Provider extension is not trusted for execution.")
    elif provider is None:
        readiness = "adapter_missing"
        reason = "No execution adapter is registered for the model provider."
    elif model.status not in {ModelStatus.AVAILABLE, ModelStatus.DEPLOYED}:
        readiness = "model_not_available"
        reason = f"Inventory status is {model.status.value}."
    elif authentication == "required":
        readiness = "authentication_required"
        reason = "Provider credentials are not configured."
    elif scope == "configuration_only":
        readiness = "connectivity_unverified"
        reason = "The adapter only confirms local endpoint configuration."
    elif connectivity["state"] == "unknown":
        readiness = "connectivity_unknown"
        reason = "No recent explicit provider connectivity check is recorded."
    elif connectivity["state"] == "unavailable":
        readiness = "provider_unavailable"
        reason = "The latest provider connectivity check failed."
    elif authentication == "unknown":
        readiness = "authentication_unknown"
        reason = "The adapter does not report authentication configuration state."
    elif selection_denial:
        readiness = "selection_policy_blocked"
        reason = selection_denial
    else:
        readiness = "ready_to_attempt"
        reason = "Provider connectivity and configuration are available. See operation and resource evidence below."

    operation_capabilities = adapter_contract.get("operation_capability_requirements", {})
    operation_readiness = {}
    for supported_operation in adapter_contract.get("operations", []):
        capability_declared = supported_operation in operation_capabilities
        capability = operation_capabilities.get(supported_operation)
        if capability_declared and capability is None:
            state = "provider_supported_model_capability_not_required"
        elif not capability_declared:
            state = "provider_support_only_model_capability_unknown"
        elif capability is None:
            state = "provider_support_only_model_evidence_unknown"
        elif not getattr(model.capabilities, capability, False):
            state = "model_capability_unavailable"
        elif model.capability_evidence_status(capability) not in {"declared", "verified"}:
            state = "model_capability_unverified"
        else:
            state = "model_capability_confirmed"
        operation_readiness[supported_operation] = {
            "state": state, "required_capability": capability,
            "capability_evidence": model.capability_evidence_status(capability) if capability else None,
        }
    requested_operation_readiness = None
    if requested_operation is not None:
        if provider is None or requested_operation not in adapter_contract.get("operations", []):
            requested_operation_readiness = {
                "operation": requested_operation, "state": "provider_operation_unsupported",
                "required_capability": None,
            }
        elif requested_operation not in operation_capabilities:
            requested_operation_readiness = {
                "operation": requested_operation, "state": "provider_support_only_model_capability_unknown",
                "required_capability": None,
            }
        else:
            required_capability = operation_capabilities[requested_operation]
            if required_capability is None:
                operation_state = "provider_supported_model_capability_not_required"
            elif not bool(getattr(model.capabilities, required_capability, False)):
                operation_state = "model_capability_unavailable"
            elif model.capability_evidence_status(required_capability) not in {"declared", "verified"}:
                operation_state = "model_capability_unverified"
            else:
                operation_state = "model_capability_confirmed"
            requested_operation_readiness = {
                "operation": requested_operation, "state": operation_state,
                "required_capability": required_capability,
                "capability_evidence": model.capability_evidence_status(required_capability)
                if required_capability else None,
            }
    resource_state = {"state": "not_assessed", "reason": "Resource admission is evaluated when a task is scheduled."}
    runtime_control = getattr(provider_manager, "runtime_control", None)
    runtime_availability = {
        "state": "unknown", "source": "no_runtime_observation", "observed_at": None,
    }
    try:
        normalize_runtime_model = getattr(provider_manager, "_model_call_key", None)
        runtime_key = normalize_runtime_model(model.provider, model.model_id) if callable(
            normalize_runtime_model
        ) else (model.provider.casefold(), model.model_id.casefold())
        active_states = provider_manager.model_runtime_states()
        current = next((item for item in active_states
                        if (item.get("provider"), item.get("model_id")) == runtime_key), None)
        if current is not None:
            runtime_availability = {
                "state": current.get("state", "unknown"),
                "source": current.get("observed_by", "nads_provider_manager"),
                "active_calls": current.get("active_calls", 0),
                "queued_calls": current.get("queued_calls", 0),
                "observed_at": observed_at,
            }
        else:
            runtime_status_method = getattr(runtime_control, "status", None)
            runtime_status = runtime_status_method() if callable(runtime_status_method) else {}
            normalized_provider, normalized_model = runtime_key
            for activity in reversed(runtime_status.get("activity", [])):
                activity_provider = str(activity.get("provider", "")).casefold()
                activity_model = str(activity.get("model", "")).casefold()
                if (activity_provider, activity_model) == (normalized_provider, normalized_model):
                    activity_observed_at = datetime.fromisoformat(str(activity.get("observed_at", "")))
                    activity_age = (
                        datetime.now(timezone.utc) - activity_observed_at.astimezone(timezone.utc)
                    ).total_seconds()
                    if 0 <= activity_age <= 60:
                        runtime_availability = {
                            "state": activity.get("state", "unknown"),
                            "source": "persisted_runtime_activity",
                            "observed_at": activity.get("observed_at"),
                            "evidence_max_age_seconds": 60,
                        }
                    else:
                        runtime_availability = {
                            "state": "unknown", "last_observed_state": activity.get("state"),
                            "source": "stale_persisted_runtime_activity",
                            "observed_at": activity.get("observed_at"),
                            "evidence_max_age_seconds": 60,
                        }
                    break
    except Exception:
        runtime_availability = {
            "state": "unknown", "source": "runtime_observation_unavailable", "observed_at": None,
        }
    project_denial = None
    if project_id and provider is not None:
        if not callable(getattr(provider_manager, "authorize_scope", None)):
            project_denial = "Project policy check is unavailable."
        else:
            try:
                provider_manager.authorize_scope(provider, model.model_id, project_id)
            except ProviderExecutionNotAuthorized as error:
                project_denial = str(error)
    if provider is not None and getattr(provider, "execution_scope", "external") == "local" and runtime_control:
        try:
            status_method = getattr(runtime_control, "status", None)
            status = status_method() if callable(status_method) else {}
            assessments = status.get("assessments", {}) if isinstance(status, dict) else {}
            assessment = assessments.get(model.provider.casefold()) if isinstance(assessments, dict) else None
            if (isinstance(assessment, dict)
                    and str(assessment.get("model_id", "")).casefold() == model.model_id.casefold()):
                observed_at = datetime.fromisoformat(str(assessment.get("observed_at", "")))
                age_seconds = (datetime.now(timezone.utc) - observed_at.astimezone(timezone.utc)).total_seconds()
                if not 0 <= age_seconds <= 60:
                    raise ValueError("Cached resource admission evidence is outside its 60-second lifetime.")
                resource_state = {
                    **assessment, "state": "eligible" if assessment.get("eligible") else "blocked",
                    "evidence_max_age_seconds": 60,
                }
            else:
                resource_state = {
                    "state": "unknown", "eligible": None,
                    "reason": "No fresh cached resource admission evidence exists for this model.",
                    "evidence_max_age_seconds": 60,
                }
        except Exception:
            resource_state = {"state": "unknown", "reason": "Local resource state could not be verified."}
    if project_denial:
        readiness = "project_policy_blocked"
        reason = project_denial
    elif resource_state.get("eligible") is False:
        readiness = "resource_blocked"
        reason = "; ".join(resource_state.get("reasons") or ["Current resource policy denied admission."])
    elif resource_state.get("state") == "unknown":
        readiness = "resource_state_unknown"
        reason = resource_state["reason"]
    elif (requested_operation_readiness is not None
          and requested_operation_readiness["state"] not in {
              "provider_supported_model_capability_not_required", "model_capability_confirmed",
          }):
        readiness = requested_operation_readiness["state"]
        reason = f"Requested operation '{requested_operation}' is not verified as executable: {readiness}."
    if provider is not None and not extension_trust.get("execution_allowed", False):
        readiness = "trusted_extension_blocked"
        reason = extension_trust.get("reason", "Provider extension is not trusted for execution.")

    history_evidence = {"state": "unknown", "success": None,
                        "reason": "No persisted execution-history evidence is available."}
    try:
        from app.database.connection import SessionLocal
        from app.database.execution_history_repository import ExecutionHistoryRepository
        with SessionLocal() as db:
            previous = ExecutionHistoryRepository(db).list(
                limit=1, provider=model.provider, model_id=model.model_id,
                principal_id=get_current_principal_id() if role != "admin" else None,
            )
        if previous:
            latest = previous[0]
            history_evidence = {
                "state": "recorded", "success": bool(latest.success),
                "observed_at": latest.created_at.isoformat() if latest.created_at else None,
                "prompt_tokens": latest.prompt_tokens, "completion_tokens": latest.completion_tokens,
                "execution_time_ms": latest.execution_time_ms,
            }
        else:
            history_evidence = {"state": "no_recorded_execution", "success": None}
    except Exception:
        pass

    snapshot = {
        "model_id": model.model_id,
        "snapshot_at": observed_at,
        "discovery": {
            "state": "registered",
            "first_discovered_at": stored.get("first_discovered_at"),
            "last_inventory_update": stored.get("last_updated_at"),
            "inventory_status": model.status.value,
        },
        "configuration": {
            "state": "configured" if provider is not None else "adapter_missing",
            "provider": model.provider,
            "provider_type": model.provider_type,
            "endpoint_configured": bool(model.api_endpoint),
            "adapter_contract": adapter_contract,
        },
        "provider_trust": extension_trust,
        "authentication": {
            "state": authentication,
            "credential_material_exposed": False,
        },
        "connectivity": {**connectivity, "scope": scope},
        "runtime_availability": {
            **runtime_availability,
            "inventory_status": model.status.value,
        },
        "capability_evaluation": evaluation["capability_evidence"],
        "execution_readiness": {
            "state": readiness,
            "reason": reason,
            "inference_tested": history_evidence.get("state") == "recorded",
            "selection_policy": {"allowed": selection_denial is None, "reason": selection_denial},
            "operations": operation_readiness,
            "requested_operation": requested_operation_readiness,
            "resources": resource_state,
            "last_recorded_execution": history_evidence,
            "project_policy": {"project_id": project_id, "allowed": project_denial is None,
                               "reason": project_denial},
        },
        "authorization": {
            "state": "operator_required_for_execution",
            "paid_usage_authorized": False,
        },
    }
    event = model_lifecycle_repository.record_observation(
        model.model_id, snapshot, principal_id=get_current_principal_id(),
    )
    snapshot["history"] = event
    return snapshot


@router.post("/{model_id:path}/lifecycle/health-check", dependencies=[Depends(require_operator)])
async def check_model_lifecycle_health(
    model_id: str,
    project_id: str | None = Query(default=None, min_length=1, max_length=512),
    requested_operation: str | None = Query(default=None, alias="operation", min_length=1, max_length=100),
    actor: str = Depends(require_operator),
):
    """Explicitly probe one registered provider, then persist the owner's resulting snapshot."""
    stored = model_repository.get(model_id)
    if stored is None:
        raise HTTPException(status_code=404, detail=f"Model not found: {model_id}")
    provider_name = stored.get("provider")
    if not provider_name or provider_manager.get_provider(provider_name) is None:
        raise HTTPException(status_code=409, detail="No execution adapter is registered for this model.")
    health = await provider_manager.check_provider(provider_name)
    snapshot = await get_model_lifecycle(
        model_id, project_id, requested_operation, actor,
    )
    return {"health_check": health, "lifecycle": snapshot}


@router.get("/{model_id:path}/lifecycle/history")
def get_model_lifecycle_history(
    model_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    before_id: int | None = Query(default=None, ge=1),
    role: str = Depends(require_api_key),
):
    if model_repository.get(model_id) is None:
        raise HTTPException(status_code=404, detail=f"Model not found: {model_id}")
    owner_id = None if role == "admin" else get_current_principal_id()
    events = model_lifecycle_repository.list_for_model(
        model_id, limit, before_id, principal_id=owner_id,
    )
    return {"model_id": model_id, "count": len(events), "events": events}


@router.get("/{model_id:path}/io-compatibility")
async def check_model_io_compatibility(
    model_id: str,
    input_format: list[str] | None = Query(default=None),
    output_format: list[str] | None = Query(default=None),
):
    stored = model_repository.get(model_id)
    if stored is None:
        raise HTTPException(status_code=404, detail=f"Model not found: {model_id}")
    try:
        model = ModelRecord.model_validate(stored)
    except Exception as error:
        raise HTTPException(
            status_code=409,
            detail="Stored model record is not valid for compatibility evaluation.",
        ) from error
    requested_inputs = input_format or []
    requested_outputs = output_format or []
    if len(requested_inputs) > 32 or len(requested_outputs) > 32:
        raise HTTPException(status_code=422, detail="At most 32 formats per direction are allowed.")
    if any(not value.strip() or len(value) > 120 for value in requested_inputs + requested_outputs):
        raise HTTPException(status_code=422, detail="Format labels must contain 1 to 120 characters.")
    return io_compatibility_evaluator.evaluate(
        model,
        input_formats=requested_inputs,
        output_formats=requested_outputs,
    )


# Individual model lookup.
# Keep this catch-all route LAST.
@router.get("/{model_id:path}")
async def get_model(model_id: str):

    model = model_repository.get(model_id)

    if model is None:
        raise HTTPException(
            status_code=404,
            detail=f"Model not found: {model_id}"
        )

    return model
