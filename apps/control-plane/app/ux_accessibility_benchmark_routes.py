"""FastAPI Control Plane API routes for P6-08 UX Accessibility & Usability Benchmark."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import HTMLResponse

from packages.common_models.ux_accessibility_benchmark import (
    ErrorComprehensionScenario,
    HtmlAuditRequest,
    ManualAccessibilityUpdateRequest,
    UsabilityTaskRunCreate,
)
from packages.foundry_ui.ux_accessibility_benchmark import (
    UXAccessibilityBenchmarkService,
    audit_html_surface,
    evaluate_error_comprehension_scenario,
    render_ux_benchmark_html,
)

router = APIRouter(
    prefix="/api/v1/ux/accessibility-benchmark",
    tags=["ux-accessibility-benchmark"],
)

_SERVICE = UXAccessibilityBenchmarkService()


def get_ux_benchmark_service() -> UXAccessibilityBenchmarkService:
    """Return the active in-process UXAccessibilityBenchmarkService."""
    return _SERVICE


def reset_ux_benchmark_service() -> None:
    """Reset the in-process UXAccessibilityBenchmarkService (used in tests)."""
    global _SERVICE
    _SERVICE = UXAccessibilityBenchmarkService()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List the 8 L3-verified ENVIOR capabilities reused by P6-08."""
    return get_ux_benchmark_service().list_l3_capabilities()


@router.get("/report")
def get_ux_benchmark_report() -> dict[str, Any]:
    """Run and return the full P6-08 UX Accessibility & Usability Benchmark report."""
    return get_ux_benchmark_service().run_benchmark().model_dump(mode="json")


@router.get("/regression-gate")
def get_ux_regression_gate() -> dict[str, Any]:
    """Return the CI UX regression gate status comparing current metrics to baseline."""
    report = get_ux_benchmark_service().run_benchmark()
    return report.regression_gate.model_dump(mode="json")


@router.post("/audit-html")
def audit_html(payload: HtmlAuditRequest) -> dict[str, Any]:
    """Audit an HTML surface for keyboard, screen-reader, visual a11y, and responsive compliance."""
    result = audit_html_surface(payload.html, target_id=payload.target_id)
    return result.model_dump(mode="json")


@router.post("/usability/runs", status_code=status.HTTP_201_CREATED)
def record_usability_run(payload: UsabilityTaskRunCreate) -> dict[str, Any]:
    """Record a representative user usability task run."""
    try:
        run = get_ux_benchmark_service().record_usability_run(payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return run.model_dump(mode="json")


@router.get("/manual-review")
def get_manual_review_checklist() -> dict[str, Any]:
    """Return the strictly separated manual accessibility review checklist."""
    return get_ux_benchmark_service().get_manual_checklist().model_dump(mode="json")


@router.post("/manual-review")
def record_manual_review(payload: ManualAccessibilityUpdateRequest) -> dict[str, Any]:
    """Record a human reviewer's manual accessibility sign-off decision."""
    try:
        item = get_ux_benchmark_service().record_manual_review(payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return item.model_dump(mode="json")


@router.post("/error-comprehension")
def evaluate_error_comprehension(payload: ErrorComprehensionScenario) -> dict[str, Any]:
    """Evaluate an error message/surface for Section 3.15 comprehension & recovery clarity."""
    return evaluate_error_comprehension_scenario(payload).model_dump(mode="json")


@router.get("/ui", response_class=HTMLResponse)
def get_ux_benchmark_ui() -> HTMLResponse:
    """Serve the WCAG 2.1 AA accessible UX Benchmark dashboard HTML."""
    report = get_ux_benchmark_service().run_benchmark()
    return HTMLResponse(content=render_ux_benchmark_html(report))
