"""FastAPI Control Plane API routes for P4-02 Browser-Based UI Verification."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.common_models.browser_verification import (
    BrowserVerificationPlan,
    ManualAccessibilityUpdateRequest,
)
from workers.testing.browser_ui_verifier import (
    L3_VERIFIED_CAPABILITIES,
    BrowserVerificationRegistry,
    PlanValidationError,
    to_independent_gate_evidence,
)

router = APIRouter(
    prefix="/api/v1/testing/browser-ui",
    tags=["browser-ui-verification"],
)

_REGISTRY = BrowserVerificationRegistry()


def get_browser_verification_registry() -> BrowserVerificationRegistry:
    """Return the active in-process BrowserVerificationRegistry."""
    return _REGISTRY


def reset_browser_verification_registry(artifact_dir: Path | None = None) -> None:
    """Reset the in-process BrowserVerificationRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = BrowserVerificationRegistry(artifact_dir=artifact_dir)


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P4-02 browser UI verification."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/validate-plan", status_code=status.HTTP_200_OK)
def validate_browser_plan(plan: BrowserVerificationPlan) -> dict[str, Any]:
    """Validate a browser verification plan without launching browsers."""
    result = get_browser_verification_registry().validate(plan)
    return result.model_dump(mode="json")


@router.post("/run", status_code=status.HTTP_201_CREATED)
def run_browser_verification(plan: BrowserVerificationPlan) -> dict[str, Any]:
    """Execute real Playwright browser UI verification and record the report."""
    try:
        report = get_browser_verification_registry().run_and_record(plan)
    except PlanValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error": "browser_verification_plan_invalid",
                "message": str(exc),
                "validation": exc.validation.model_dump(mode="json"),
            },
        ) from exc
    return report.model_dump(mode="json")


@router.get("/reports")
def list_browser_verification_reports() -> list[dict[str, Any]]:
    """List summary records of all recorded browser UI verification runs."""
    reports = get_browser_verification_registry().list_all()
    return [
        {
            "report_id": r.report_id,
            "project_slug": r.project_slug,
            "build_id": r.build_id,
            "overall_status": r.overall_status.value,
            "automated_a11y_status": r.automated_a11y.status.value,
            "manual_a11y_pending": r.manual_a11y_checklist.pending_count,
            "artifact_count": len(r.artifacts),
            "requirement_ids": r.requirement_ids,
        }
        for r in reports
    ]


@router.get("/reports/{report_id}")
def get_browser_verification_report(report_id: str) -> dict[str, Any]:
    """Retrieve a full browser UI verification report by ID."""
    report = get_browser_verification_registry().get(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Browser verification report '{report_id}' not found.",
        )
    return report.model_dump(mode="json")


@router.get("/reports/{report_id}/gate-evidence")
def get_browser_verification_gate_evidence(report_id: str) -> dict[str, Any]:
    """Export P4-02 report as IndependentProductVerifier gate evidence."""
    report = get_browser_verification_registry().get(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Browser verification report '{report_id}' not found.",
        )
    gates = to_independent_gate_evidence(report)
    return {k: v.model_dump(mode="json") for k, v in gates.items()}


@router.post("/reports/{report_id}/manual-a11y", status_code=status.HTTP_200_OK)
def update_manual_a11y_checklist(
    report_id: str,
    update: ManualAccessibilityUpdateRequest,
) -> dict[str, Any]:
    """Record a human reviewer's decision on a manual accessibility checklist item."""
    try:
        updated = get_browser_verification_registry().update_manual_a11y_item(report_id, update)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Browser verification report '{report_id}' not found.",
        )
    return updated.model_dump(mode="json")
