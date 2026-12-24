from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from app.database.financial_policy_repository import FinancialPolicyError, financial_policy_repository
from app.security.api_key import get_current_principal_id, require_api_key, require_operator


router = APIRouter(
    prefix="/api/v1/financial",
    tags=["Financial Controls"],
    dependencies=[Depends(require_api_key)],
)


class ProjectPolicy(BaseModel):
    model_config = {"extra": "forbid", "strict": True}

    local_only: bool = True
    paused: bool = False
    allowed_providers: list[str] = Field(default_factory=list, max_length=100)
    excluded_models: list[str] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def normalize_ids(self):
        if any(not key.strip() or len(key) > 512 for key in self.allowed_providers + self.excluded_models):
            raise ValueError("Project policy identifiers must be nonempty and bounded.")
        self.allowed_providers = sorted({key.strip().casefold() for key in self.allowed_providers})
        self.excluded_models = sorted({key.strip() for key in self.excluded_models})
        return self


class ProjectRequest(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}

    name: str = Field(min_length=1, max_length=160)
    objective: str = Field(min_length=1, max_length=20000)
    policy: ProjectPolicy = Field(default_factory=ProjectPolicy)


@router.get("/projects")
def list_projects():
    return {"projects": financial_policy_repository.projects(get_current_principal_id())}


@router.post("/projects", dependencies=[Depends(require_operator)], status_code=201)
def create_project(request: ProjectRequest):
    return financial_policy_repository.save_project(get_current_principal_id(), **request.model_dump())


@router.put("/projects/{project_id}", dependencies=[Depends(require_operator)])
def update_project(project_id: str, request: ProjectRequest):
    try:
        return financial_policy_repository.save_project(get_current_principal_id(), project_id=project_id,
                                                        **request.model_dump())
    except FinancialPolicyError as error:
        raise HTTPException(404, "Project not found.") from error


class FinancialPolicyUpdateRequest(BaseModel):
    model_config = {"extra": "forbid"}

    external_execution_enabled: bool
    max_spend_usd: float = Field(ge=0, le=1_000_000)

    @model_validator(mode="after")
    def require_positive_budget_when_enabled(self):
        if self.external_execution_enabled and self.max_spend_usd <= 0:
            raise ValueError("External execution requires a positive USD budget.")
        return self


class FinancialReservationReconciliationRequest(BaseModel):
    model_config = {"extra": "forbid"}

    amount_usd: float = Field(ge=0, le=1_000_000)
    basis: Literal["provider_reported", "pricing_estimate", "known_local_api_fee"]


class FinancialScopedBudgetRequest(BaseModel):
    model_config = {"extra": "forbid"}

    scope_type: Literal["provider", "model", "project", "user"]
    scope_id: str = Field(min_length=1, max_length=512)
    max_spend_usd: float = Field(gt=0, le=1_000_000)
    period: Literal["lifetime", "daily", "monthly"] = "lifetime"


@router.get("/policy")
def get_financial_policy():
    return financial_policy_repository.get_policy()


@router.put("/policy", dependencies=[Depends(require_operator)])
def update_financial_policy(
    request: FinancialPolicyUpdateRequest,
    actor_role: str = Depends(require_operator),
):
    try:
        return financial_policy_repository.update_policy(
            enabled=request.external_execution_enabled,
            max_spend_usd=request.max_spend_usd,
            actor_role=actor_role,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/policy/history")
def get_financial_policy_history(limit: int = Query(default=100, ge=1, le=500), role: str = Depends(require_api_key)):
    events = financial_policy_repository.list_history(limit)
    if role != "admin":
        owner = get_current_principal_id()
        events = [event for event in events if event.get("snapshot", {}).get("owner_id", owner) == owner
                  and event.get("snapshot", {}).get("scope_type") not in {"project", "user"}
                  and not event.get("snapshot", {}).get("reservation_id")]
    return {"count": len(events), "events": events}


@router.get("/reservations")
def get_financial_reservations(
    limit: int = Query(default=100, ge=1, le=500), role: str = Depends(require_api_key),
):
    reservations = financial_policy_repository.list_reservations(
        limit, user_id=get_current_principal_id(), include_all_users=role == "admin",
    )
    return {"count": len(reservations), "reservations": reservations}


@router.get("/budgets")
def get_financial_budgets(role: str = Depends(require_api_key)):
    return {"budgets": financial_policy_repository.list_budgets(
        user_id=get_current_principal_id(), include_all_users=role == "admin",
    )}


@router.put("/budgets", dependencies=[Depends(require_operator)])
def configure_financial_budget(
    request: FinancialScopedBudgetRequest,
    actor_role: str = Depends(require_operator),
):
    if actor_role != "admin" and request.scope_type == "user" and request.scope_id != get_current_principal_id():
        raise HTTPException(403, "User budget access denied.")
    try:
        return financial_policy_repository.configure_budget(
            scope_type=request.scope_type,
            scope_id=request.scope_id,
            max_spend_usd=request.max_spend_usd,
            actor_role=actor_role,
            period=request.period,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post(
    "/reservations/{reservation_id}/reconcile",
    dependencies=[Depends(require_operator)],
)
def reconcile_financial_reservation(
    reservation_id: str,
    request: FinancialReservationReconciliationRequest,
    actor_role: str = Depends(require_operator),
):
    try:
        return financial_policy_repository.reconcile(
            reservation_id, request.amount_usd, request.basis, actor_role,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
