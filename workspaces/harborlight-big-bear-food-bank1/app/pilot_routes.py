"""FastAPI routes for PR QA-44 — Controlled Production Pilot."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException

from app.pilot_models import (
    PilotAdminAccount,
    PilotAdminAccountCreate,
    PilotAuditEntry,
    PilotAuthorization,
    PilotAuthorizationRequest,
    PilotIssue,
    PilotIssueCreate,
    PilotIssueResolveRequest,
    PilotManagementDecision,
    PilotManagementDecisionRequest,
    PilotPerformanceMetric,
    PilotPerformanceMetricCreate,
    PilotPrerequisite,
    PilotReadinessSummary,
    PilotRecordComparison,
    PilotRecordComparisonCreate,
    PrerequisiteVerifyRequest,
)
from app.pilot_service import get_pilot_service

router = APIRouter(prefix="/api/v1/pilot", tags=["pilot"])

ADMIN_ROLES = {"admin", "executive_director", "operations_director", "pilot_lead"}
STAFF_ROLES = ADMIN_ROLES | {"staff", "case_manager", "intake_worker"}
READ_ROLES = STAFF_ROLES | {"readonly", "auditor"}


def _require_role(x_user_role: str | None, allowed: set[str]) -> str:
    role = (x_user_role or "admin").strip().lower()
    if role not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role}' is not authorized for this pilot operation.",
        )
    return role


@router.get("/summary", response_model=PilotReadinessSummary)
def get_pilot_summary(
    x_user_role: str | None = Header(default="admin"),
) -> PilotReadinessSummary:
    _require_role(x_user_role, READ_ROLES)
    return get_pilot_service().get_summary()


@router.get("/prerequisites", response_model=list[PilotPrerequisite])
def list_prerequisites(
    x_user_role: str | None = Header(default="admin"),
) -> list[PilotPrerequisite]:
    _require_role(x_user_role, READ_ROLES)
    return get_pilot_service().list_prerequisites()


@router.post("/prerequisites/{prereq_id}/verify", response_model=PilotPrerequisite)
def verify_prerequisite(
    prereq_id: str,
    payload: PrerequisiteVerifyRequest,
    x_user_role: str | None = Header(default="admin"),
) -> PilotPrerequisite:
    role = _require_role(x_user_role, ADMIN_ROLES)
    try:
        return get_pilot_service().verify_prerequisite(prereq_id, payload, actor=role)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/admins", response_model=list[PilotAdminAccount])
def list_admin_accounts(
    x_user_role: str | None = Header(default="admin"),
) -> list[PilotAdminAccount]:
    _require_role(x_user_role, READ_ROLES)
    return get_pilot_service().list_admin_accounts()


@router.post("/admins", response_model=PilotAdminAccount, status_code=201)
def create_admin_account(
    payload: PilotAdminAccountCreate,
    x_user_role: str | None = Header(default="admin"),
) -> PilotAdminAccount:
    role = _require_role(x_user_role, ADMIN_ROLES)
    try:
        return get_pilot_service().create_admin_account(payload, actor=role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/authorize", response_model=PilotAuthorization)
def authorize_pilot(
    payload: PilotAuthorizationRequest,
    x_user_role: str | None = Header(default="executive_director"),
) -> PilotAuthorization:
    role = _require_role(x_user_role, ADMIN_ROLES)
    try:
        return get_pilot_service().authorize_pilot(payload, actor=role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/start", response_model=PilotReadinessSummary)
def start_pilot(
    x_user_role: str | None = Header(default="admin"),
) -> PilotReadinessSummary:
    role = _require_role(x_user_role, ADMIN_ROLES)
    try:
        return get_pilot_service().start_pilot(actor=role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/comparisons", response_model=list[PilotRecordComparison])
def list_comparisons(
    x_user_role: str | None = Header(default="admin"),
) -> list[PilotRecordComparison]:
    _require_role(x_user_role, READ_ROLES)
    return get_pilot_service().list_comparisons()


@router.post("/comparisons", response_model=PilotRecordComparison, status_code=201)
def record_comparison(
    payload: PilotRecordComparisonCreate,
    x_user_role: str | None = Header(default="staff"),
) -> PilotRecordComparison:
    role = _require_role(x_user_role, STAFF_ROLES)
    try:
        return get_pilot_service().record_comparison(payload, actor=role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/issues", response_model=list[PilotIssue])
def list_issues(
    x_user_role: str | None = Header(default="admin"),
) -> list[PilotIssue]:
    _require_role(x_user_role, READ_ROLES)
    return get_pilot_service().list_issues()


@router.post("/issues", response_model=PilotIssue, status_code=201)
def log_issue(
    payload: PilotIssueCreate,
    x_user_role: str | None = Header(default="staff"),
) -> PilotIssue:
    role = _require_role(x_user_role, STAFF_ROLES)
    return get_pilot_service().log_issue(payload, actor=role)


@router.post("/issues/{issue_id}/resolve", response_model=PilotIssue)
def resolve_issue(
    issue_id: str,
    payload: PilotIssueResolveRequest,
    x_user_role: str | None = Header(default="admin"),
) -> PilotIssue:
    role = _require_role(x_user_role, ADMIN_ROLES)
    try:
        return get_pilot_service().resolve_issue(issue_id, payload, actor=role)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/metrics", response_model=list[PilotPerformanceMetric])
def list_metrics(
    x_user_role: str | None = Header(default="admin"),
) -> list[PilotPerformanceMetric]:
    _require_role(x_user_role, READ_ROLES)
    return get_pilot_service().list_metrics()


@router.post("/metrics", response_model=PilotPerformanceMetric, status_code=201)
def record_metric(
    payload: PilotPerformanceMetricCreate,
    x_user_role: str | None = Header(default="staff"),
) -> PilotPerformanceMetric:
    role = _require_role(x_user_role, STAFF_ROLES)
    return get_pilot_service().record_metric(payload, actor=role)


@router.post("/decision", response_model=PilotManagementDecision)
def record_management_decision(
    payload: PilotManagementDecisionRequest,
    x_user_role: str | None = Header(default="executive_director"),
) -> PilotManagementDecision:
    role = _require_role(x_user_role, ADMIN_ROLES)
    try:
        return get_pilot_service().record_management_decision(payload, actor=role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/audit", response_model=list[PilotAuditEntry])
def list_audit_log(
    x_user_role: str | None = Header(default="admin"),
) -> list[PilotAuditEntry]:
    _require_role(x_user_role, READ_ROLES)
    return get_pilot_service().list_audit_log()
