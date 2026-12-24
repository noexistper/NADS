from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from app.database.financial_policy_repository import financial_policy_repository
from app.security.api_key import get_current_principal_id, require_api_key, require_operator


router = APIRouter(
    prefix="/api/v1/financial",
    tags=["Financial Controls"],
    dependencies=[Depends(require_api_key)],
)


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
def get_financial_policy_history(limit: int = Query(default=100, ge=1, le=500)):
    events = financial_policy_repository.list_history(limit)
    return {"count": len(events), "events": events}


@router.get("/reservations")
def get_financial_reservations(
    limit: int = Query(default=100, ge=1, le=500), role: str = Depends(require_api_key),
):
    reservations = financial_policy_repository.list_reservations(
        limit, user_id=get_current_principal_id(), include_all_users=role in {"admin", "operator"},
    )
    return {"count": len(reservations), "reservations": reservations}


@router.get("/budgets")
def get_financial_budgets(role: str = Depends(require_api_key)):
    return {"budgets": financial_policy_repository.list_budgets(
        user_id=get_current_principal_id(), include_all_users=role in {"admin", "operator"},
    )}


@router.put("/budgets", dependencies=[Depends(require_operator)])
def configure_financial_budget(
    request: FinancialScopedBudgetRequest,
    actor_role: str = Depends(require_operator),
):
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
