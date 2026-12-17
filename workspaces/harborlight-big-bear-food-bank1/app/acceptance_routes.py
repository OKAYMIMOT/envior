"""API routes for PR QA-42 — Big Bear Operational Acceptance Testing."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.acceptance_models import (
    AcceptanceBlocker,
    AcceptanceBlockerCreate,
    AcceptanceBlockerResolve,
    AcceptanceSummary,
    LiveRouteProbeResult,
    OrganizationalSignoff,
    OrganizationalSignoffRequest,
    StaffFeedbackCreate,
    StaffFeedbackRecord,
    WorkflowDomain,
    WorkflowVerificationItem,
    WorkflowVerificationUpdate,
)
from app.acceptance_service import (
    create_acceptance_blocker,
    get_acceptance_summary,
    get_organizational_signoff,
    list_acceptance_blockers,
    list_staff_feedback,
    list_workflow_verifications,
    probe_mounted_workflow_routes,
    record_staff_feedback,
    resolve_acceptance_blocker,
    submit_organizational_signoff,
    update_workflow_verification,
)

router = APIRouter(prefix="/api/v1/acceptance", tags=["acceptance"])


@router.get("/summary", response_model=AcceptanceSummary)
def acceptance_summary() -> AcceptanceSummary:
    """Return the overall Big Bear Operational Acceptance Testing summary."""
    return get_acceptance_summary()


@router.get("/workflows", response_model=list[WorkflowVerificationItem])
def get_workflows() -> list[WorkflowVerificationItem]:
    """List all 14 operational workflow verification items."""
    return list_workflow_verifications()


@router.post("/workflows/{domain}/verify", response_model=WorkflowVerificationItem)
def verify_workflow(
    domain: WorkflowDomain,
    payload: WorkflowVerificationUpdate,
) -> WorkflowVerificationItem:
    """Record verification evidence and pass/fail status for an operational workflow."""
    try:
        return update_workflow_verification(domain, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/workflows/verify-all-mounted", response_model=list[LiveRouteProbeResult])
def verify_all_mounted_workflows(
    request: Request,
    verified_by: str | None = Query(default=None),
) -> list[LiveRouteProbeResult]:
    """Probe the live FastAPI app to verify all 14 operational domain APIs are mounted."""
    route_paths = list(request.app.openapi().get("paths", {}).keys())
    return probe_mounted_workflow_routes(route_paths, mark_verified_by=verified_by)


@router.get("/feedback", response_model=list[StaffFeedbackRecord])
def get_feedback() -> list[StaffFeedbackRecord]:
    """List staff feedback collected during operational acceptance testing."""
    return list_staff_feedback()


@router.post("/feedback", response_model=StaffFeedbackRecord, status_code=201)
def create_feedback(payload: StaffFeedbackCreate) -> StaffFeedbackRecord:
    """Record staff feedback for a tested operational workflow."""
    return record_staff_feedback(payload)


@router.get("/blockers", response_model=list[AcceptanceBlocker])
def get_blockers() -> list[AcceptanceBlocker]:
    """List tracked operational acceptance blockers."""
    return list_acceptance_blockers()


@router.post("/blockers", response_model=AcceptanceBlocker, status_code=201)
def create_blocker(payload: AcceptanceBlockerCreate) -> AcceptanceBlocker:
    """Log an operational acceptance blocker."""
    return create_acceptance_blocker(payload)


@router.post("/blockers/{blocker_id}/resolve", response_model=AcceptanceBlocker)
def resolve_blocker(
    blocker_id: str,
    payload: AcceptanceBlockerResolve,
) -> AcceptanceBlocker:
    """Resolve an operational acceptance blocker with documented evidence."""
    try:
        return resolve_acceptance_blocker(blocker_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/signoff", response_model=OrganizationalSignoff | None)
def get_signoff() -> OrganizationalSignoff | None:
    """Return the documented Big Bear Food Bank organizational sign-off, if recorded."""
    return get_organizational_signoff()


@router.post("/signoff", response_model=OrganizationalSignoff, status_code=201)
def create_signoff(payload: OrganizationalSignoffRequest) -> OrganizationalSignoff:
    """Record formal Big Bear Food Bank organizational acceptance sign-off."""
    try:
        return submit_organizational_signoff(payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
