"""API routes for PR QA-40 — Big Bear Staff Experience and Accessibility."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.staff_ux_models import (
    AccessibilityAuditReport,
    ConfirmationRequest,
    ErrorTranslationRequest,
    FormSmartDefaults,
    FriendlyFeedbackMessage,
    NavItem,
    StaffDashboardSummary,
    StaffRole,
    StaffWorkflow,
    UsabilityBlocker,
    UsabilityBlockerCreate,
    UsabilityBlockerResolve,
)
from app.staff_ux_service import (
    build_confirmation,
    get_form_defaults,
    get_simplified_navigation,
    get_staff_dashboard,
    list_staff_workflows,
    list_usability_blockers,
    report_usability_blocker,
    resolve_usability_blocker,
    run_accessibility_audit,
    translate_error,
)
from app.staff_ux_ui import STAFF_HUB_HTML

router = APIRouter(prefix="/api/v1/staff-ux", tags=["staff-ux"])


@router.get("/dashboard", response_model=StaffDashboardSummary)
def staff_dashboard(
    role: StaffRole = Query(default="pantry_staff"),
    staff_name: str = Query(default="Pantry Staff"),
) -> StaffDashboardSummary:
    """Return a clear, role-filtered staff dashboard payload."""
    return get_staff_dashboard(role=role, staff_name=staff_name, html_content=STAFF_HUB_HTML)


@router.get("/navigation", response_model=list[NavItem])
def staff_navigation(role: StaffRole = Query(default="pantry_staff")) -> list[NavItem]:
    """Return simplified role-based navigation links."""
    return get_simplified_navigation(role=role)


@router.get("/workflows", response_model=list[StaffWorkflow])
def staff_workflows(role: StaffRole | None = Query(default=None)) -> list[StaffWorkflow]:
    """Return guided pantry staff workflows."""
    return list_staff_workflows(role=role)


@router.get("/forms/{form_id}/defaults", response_model=FormSmartDefaults)
def form_defaults(
    form_id: str,
    staff_name: str = Query(default="Pantry Staff"),
) -> FormSmartDefaults:
    """Return smart defaults to minimize repetitive data entry."""
    try:
        return get_form_defaults(form_id=form_id, staff_name=staff_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/feedback/error", response_model=FriendlyFeedbackMessage)
def friendly_error(payload: ErrorTranslationRequest) -> FriendlyFeedbackMessage:
    """Translate a technical error code into plain, actionable staff language."""
    return translate_error(
        error_code=payload.error_code,
        field=payload.field,
        context=payload.context,
    )


@router.post("/feedback/confirm", response_model=FriendlyFeedbackMessage)
def friendly_confirmation(payload: ConfirmationRequest) -> FriendlyFeedbackMessage:
    """Build a clear, reassuring confirmation message for a completed staff action."""
    return build_confirmation(
        action=payload.action,
        subject=payload.subject,
        next_step=payload.next_step,
    )


@router.get("/blockers", response_model=list[UsabilityBlocker])
def get_blockers() -> list[UsabilityBlocker]:
    """List tracked usability blockers and their resolution status."""
    return list_usability_blockers()


@router.post("/blockers", response_model=UsabilityBlocker, status_code=201)
def create_blocker(payload: UsabilityBlockerCreate) -> UsabilityBlocker:
    """Report a new usability blocker found during staff testing."""
    return report_usability_blocker(payload)


@router.post("/blockers/{blocker_id}/resolve", response_model=UsabilityBlocker)
def resolve_blocker(
    blocker_id: str,
    payload: UsabilityBlockerResolve,
) -> UsabilityBlocker:
    """Resolve a tracked usability blocker."""
    try:
        return resolve_usability_blocker(blocker_id=blocker_id, resolution=payload.resolution)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/accessibility/audit", response_model=AccessibilityAuditReport)
def accessibility_audit() -> AccessibilityAuditReport:
    """Run automated WCAG 2.1 AA and staff-usability checks on the Staff Hub UI."""
    return run_accessibility_audit(STAFF_HUB_HTML)
