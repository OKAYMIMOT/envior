"""FastAPI Control Plane API & Stitch UI routes for UI-21 — Model/Tool/Cost Inspection."""

from __future__ import annotations

from typing import Annotated, Any

from app.auth import require_permission
from app.cost_performance_telemetry_routes import get_cost_telemetry_service
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from packages.common_models.cost_performance_telemetry import (
    BudgetOverrunAction,
    BudgetPolicy,
)
from packages.common_models.model_tool_cost import (
    L3_VERIFIED_CAPABILITIES,
    ModelSelectionOverride,
    RoutingInvocationRecord,
    RoutingReasonCategory,
)
from packages.common_models.rbac import Permission, Role
from packages.foundry_ui.model_tool_cost import (
    ModelPolicyViolationError,
    ModelSelectionPermissionError,
    ModelToolCostInspectionService,
    render_model_tool_cost_html,
)

router = APIRouter(
    prefix="/api/v1/ux/model-tool-cost",
    tags=["ux-model-tool-cost"],
)

_SERVICE = ModelToolCostInspectionService(cost_service=get_cost_telemetry_service())

ReadRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_READ))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def get_model_tool_cost_service() -> ModelToolCostInspectionService:
    """Return the active ModelToolCostInspectionService."""
    return _SERVICE


def reset_model_tool_cost_service() -> ModelToolCostInspectionService:
    """Reset the in-process ModelToolCostInspectionService (used in tests)."""
    global _SERVICE
    _SERVICE = ModelToolCostInspectionService()
    return _SERVICE


class BudgetLimitUpsertRequest(BaseModel):
    scope: str = Field(pattern="^(global|project|task)$")
    scope_id: str = Field(min_length=1, max_length=128)
    max_spend_usd: float | None = Field(default=None, ge=0.0)
    max_tokens: int | None = Field(default=None, ge=0)
    max_requests: int | None = Field(default=None, ge=0)
    overrun_action: BudgetOverrunAction = BudgetOverrunAction.WARN
    warning_threshold_pct: float = Field(default=80.0, ge=1.0, le=100.0)


class ModelSelectionRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    reason_category: RoutingReasonCategory
    provider: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=128)
    updated_by: str = Field(default="operator", min_length=1, max_length=128)


@router.get("/capabilities/l3")
def list_l3_capabilities(_role: ReadRole) -> dict[str, dict[str, str]]:
    """List the 8 L3-verified ENVIOR capabilities reused by UI-21."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/inspection")
def get_model_tool_cost_inspection(
    role: ReadRole,
    project_id: str | None = Query(default=None, max_length=128),
    provider: str | None = Query(default=None, max_length=128),
    model_id: str | None = Query(default=None, max_length=128),
    reason_category: RoutingReasonCategory | None = Query(default=None),
) -> dict[str, Any]:
    """Return truthful, redacted Model/Tool/Cost inspection telemetry & policy state."""
    state = get_model_tool_cost_service().get_inspection_state(
        role=role,
        project_id=project_id,
        provider=provider,
        model_id=model_id,
        reason_category=reason_category,
    )
    return state.model_dump(mode="json")


@router.post(
    "/invocations",
    response_model=RoutingInvocationRecord,
    status_code=status.HTTP_201_CREATED,
)
def record_routing_invocation(
    payload: RoutingInvocationRecord,
    _role: WriteRole,
) -> RoutingInvocationRecord:
    """Record a measured model or tool invocation with automatic secret redaction."""
    return get_model_tool_cost_service().record_invocation(payload)


@router.put("/budgets", response_model=BudgetPolicy)
def upsert_inspection_budget(
    payload: BudgetLimitUpsertRequest,
    role: ReadRole,
) -> BudgetPolicy:
    """Upsert a budget policy with server-side RBAC enforcement."""
    policy = BudgetPolicy(
        scope=payload.scope,
        scope_id=payload.scope_id,
        max_spend_usd=payload.max_spend_usd,
        max_tokens=payload.max_tokens,
        max_requests=payload.max_requests,
        overrun_action=payload.overrun_action,
    )
    try:
        return get_model_tool_cost_service().upsert_budget_policy(
            policy,
            role=role,
            warning_threshold_pct=payload.warning_threshold_pct,
        )
    except ModelSelectionPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.put("/selection", response_model=ModelSelectionOverride)
def update_model_selection(
    payload: ModelSelectionRequest,
    role: ReadRole,
) -> ModelSelectionOverride:
    """Update model selection while enforcing both server-side RBAC and ENVIOR model policy."""
    try:
        return get_model_tool_cost_service().select_model(
            project_id=payload.project_id,
            reason_category=payload.reason_category,
            provider=payload.provider,
            model_id=payload.model_id,
            role=role,
            updated_by=payload.updated_by,
        )
    except ModelSelectionPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    except ModelPolicyViolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.get("/ui", response_class=HTMLResponse)
def render_model_tool_cost_ui(
    role: ReadRole,
    project_id: str | None = Query(default=None, max_length=128),
    provider: str | None = Query(default=None, max_length=128),
    model_id: str | None = Query(default=None, max_length=128),
    reason_category: RoutingReasonCategory | None = Query(default=None),
) -> HTMLResponse:
    """Serve the Stitch-aligned HTML view for UI-21 Model/Tool/Cost Inspection."""
    state = get_model_tool_cost_service().get_inspection_state(
        role=role,
        project_id=project_id,
        provider=provider,
        model_id=model_id,
        reason_category=reason_category,
    )
    return HTMLResponse(content=render_model_tool_cost_html(state))
