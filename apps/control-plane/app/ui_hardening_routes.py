"""FastAPI Control Plane API & Stitch UI routes for UI-23 — Cross-Workflow E2E,
Accessibility, Responsive, Visual Token & Performance Hardening.
"""

from __future__ import annotations

from typing import Annotated, Any

from app.auth import require_permission
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse

from packages.common_models.rbac import Permission, Role
from packages.common_models.ui_hardening import (
    E2EWorkflowRecordRequest,
    PerformanceBudgetConfig,
    SurfaceAuditRequest,
)
from packages.foundry_ui.ui_hardening import (
    UIHardeningService,
    render_ui_hardening_html,
)

router = APIRouter(
    prefix="/api/v1/ux/hardening",
    tags=["ux-hardening"],
)

_SERVICE = UIHardeningService()

ReadRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_READ))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def get_ui_hardening_service() -> UIHardeningService:
    """Return the active in-process UIHardeningService."""
    return _SERVICE


def reset_ui_hardening_service(
    budgets: PerformanceBudgetConfig | None = None,
) -> UIHardeningService:
    """Reset the in-process UIHardeningService (used in tests)."""
    global _SERVICE
    _SERVICE = UIHardeningService(budgets=budgets)
    return _SERVICE


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List the 8 L3-verified ENVIOR capabilities reused by UI-23."""
    return get_ui_hardening_service().list_l3_capabilities()


@router.get("/report")
def get_hardening_report(_role: ReadRole) -> dict[str, Any]:
    """Return the full UI-23 cross-workflow E2E, a11y, responsive, visual & perf report."""
    return get_ui_hardening_service().build_report().model_dump(mode="json")


@router.get("/gate")
def get_hardening_gate(_role: ReadRole) -> dict[str, Any]:
    """Return the fail-closed UI-23 release hardening gate (Section 17.3)."""
    return get_ui_hardening_service().build_report().gate.model_dump(mode="json")


@router.post("/audit-surface", status_code=status.HTTP_200_OK)
def audit_surface(payload: SurfaceAuditRequest, _role: ReadRole) -> dict[str, Any]:
    """Audit an HTML surface for WCAG 2.2 AA, responsive breakpoints, visual tokens, and perf."""
    result = get_ui_hardening_service().audit_surface(
        route_path=payload.route_path,
        html_content=payload.html,
        render_latency_ms=payload.render_latency_ms,
    )
    return result.model_dump(mode="json")


@router.post("/e2e/record", status_code=status.HTTP_201_CREATED)
def record_e2e_workflow(payload: E2EWorkflowRecordRequest, _role: WriteRole) -> dict[str, Any]:
    """Record verified execution evidence for one of the 15 mandatory E2E workflows."""
    try:
        record = get_ui_hardening_service().record_e2e_workflow(payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.get("/ui", response_class=HTMLResponse)
def get_hardening_ui() -> HTMLResponse:
    """Serve the WCAG 2.2 AA & Stitch-ready UI-23 Hardening Control Center HTML."""
    report = get_ui_hardening_service().build_report()
    return HTMLResponse(content=render_ui_hardening_html(report))
