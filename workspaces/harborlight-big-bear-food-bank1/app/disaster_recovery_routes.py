"""FastAPI routes for PR QA-37 — Disaster Recovery and Operational Continuity."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Query

from app.disaster_recovery_models import (
    BackupCreateRequest,
    BackupIntegrityResult,
    BackupRecord,
    DRAuditEntry,
    EmergencyAccessRequest,
    EmergencyAccessSession,
    EscalationStep,
    FallbackProcedure,
    RecoveryDrillReport,
    RecoveryTargets,
    RecoveryTargetsUpdate,
    RestoreTestRequest,
    RestoreTestResult,
    RetentionCheckResult,
    TargetApprovalRequest,
)
from app.disaster_recovery_service import get_dr_service

router = APIRouter(prefix="/api/v1/disaster-recovery", tags=["disaster-recovery"])

ADMIN_ROLES = {"admin", "dr_lead", "executive_director"}
READ_ROLES = {"admin", "dr_lead", "executive_director", "staff", "readonly"}


def _require_role(x_user_role: str | None, allowed: set[str]) -> str:
    role = (x_user_role or "admin").strip().lower()
    if role not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role}' is not authorized for this disaster recovery operation.",
        )
    return role


@router.get("/targets", response_model=RecoveryTargets)
def get_recovery_targets(x_user_role: str | None = Header(default="admin")) -> RecoveryTargets:
    _require_role(x_user_role, READ_ROLES)
    return get_dr_service().get_targets()


@router.put("/targets", response_model=RecoveryTargets)
def update_recovery_targets(
    payload: RecoveryTargetsUpdate,
    x_user_role: str | None = Header(default="admin"),
) -> RecoveryTargets:
    role = _require_role(x_user_role, ADMIN_ROLES)
    return get_dr_service().update_targets(payload, actor=role)


@router.post("/targets/approval", response_model=RecoveryTargets)
def approve_recovery_targets(
    payload: TargetApprovalRequest,
    x_user_role: str | None = Header(default="admin"),
) -> RecoveryTargets:
    role = _require_role(x_user_role, ADMIN_ROLES)
    return get_dr_service().record_target_approval(payload, actor=role)


@router.get("/backups", response_model=list[BackupRecord])
def list_backups(x_user_role: str | None = Header(default="admin")) -> list[BackupRecord]:
    _require_role(x_user_role, READ_ROLES)
    return get_dr_service().list_backups()


@router.post("/backups", response_model=BackupRecord, status_code=201)
def create_backup(
    payload: BackupCreateRequest,
    x_user_role: str | None = Header(default="admin"),
) -> BackupRecord:
    _require_role(x_user_role, ADMIN_ROLES)
    return get_dr_service().create_encrypted_backup(payload)


@router.post("/backups/{backup_id}/verify", response_model=BackupIntegrityResult)
def verify_backup(
    backup_id: str,
    x_user_role: str | None = Header(default="admin"),
) -> BackupIntegrityResult:
    role = _require_role(x_user_role, ADMIN_ROLES)
    try:
        return get_dr_service().verify_backup_integrity(backup_id, actor=role)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/retention/verify", response_model=RetentionCheckResult)
def verify_retention(
    prune_expired: bool = Query(default=False),
    x_user_role: str | None = Header(default="admin"),
) -> RetentionCheckResult:
    role = _require_role(x_user_role, ADMIN_ROLES)
    return get_dr_service().verify_retention(prune_expired=prune_expired, actor=role)


@router.post("/restore-test", response_model=RestoreTestResult)
def run_restore_test(
    payload: RestoreTestRequest,
    x_user_role: str | None = Header(default="admin"),
) -> RestoreTestResult:
    _require_role(x_user_role, ADMIN_ROLES)
    try:
        return get_dr_service().test_isolated_restore(payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/restore-tests", response_model=list[RestoreTestResult])
def list_restore_tests(x_user_role: str | None = Header(default="admin")) -> list[RestoreTestResult]:
    _require_role(x_user_role, READ_ROLES)
    return get_dr_service().restore_history


@router.post("/emergency-access", status_code=201)
def issue_emergency_access(
    payload: EmergencyAccessRequest,
    x_user_role: str | None = Header(default="admin"),
) -> dict[str, object]:
    _require_role(x_user_role, ADMIN_ROLES)
    session, raw_token = get_dr_service().issue_emergency_access(payload)
    return {"session": session.model_dump(mode="json"), "one_time_token": raw_token}


@router.post("/emergency-access/{session_id}/revoke", response_model=EmergencyAccessSession)
def revoke_emergency_access(
    session_id: str,
    x_user_role: str | None = Header(default="admin"),
) -> EmergencyAccessSession:
    role = _require_role(x_user_role, ADMIN_ROLES)
    try:
        return get_dr_service().revoke_emergency_access(session_id, revoked_by=role)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/emergency-access", response_model=list[EmergencyAccessSession])
def list_emergency_access(x_user_role: str | None = Header(default="admin")) -> list[EmergencyAccessSession]:
    _require_role(x_user_role, READ_ROLES)
    return list(get_dr_service().emergency_sessions.values())


@router.get("/escalation", response_model=list[EscalationStep])
def get_escalation_matrix(x_user_role: str | None = Header(default="admin")) -> list[EscalationStep]:
    _require_role(x_user_role, READ_ROLES)
    return get_dr_service().escalation_steps


@router.get("/fallback-procedures", response_model=list[FallbackProcedure])
def get_fallback_procedures(x_user_role: str | None = Header(default="admin")) -> list[FallbackProcedure]:
    _require_role(x_user_role, READ_ROLES)
    return get_dr_service().fallback_procedures


@router.post("/drills", response_model=RecoveryDrillReport, status_code=201)
def execute_recovery_drill(
    executed_by: str = Query(default="dr-lead", min_length=2),
    x_user_role: str | None = Header(default="admin"),
) -> RecoveryDrillReport:
    _require_role(x_user_role, ADMIN_ROLES)
    return get_dr_service().run_recovery_drill(executed_by=executed_by)


@router.get("/drills", response_model=list[RecoveryDrillReport])
def list_recovery_drills(x_user_role: str | None = Header(default="admin")) -> list[RecoveryDrillReport]:
    _require_role(x_user_role, READ_ROLES)
    return get_dr_service().drills


@router.get("/audit", response_model=list[DRAuditEntry])
def list_dr_audit(x_user_role: str | None = Header(default="admin")) -> list[DRAuditEntry]:
    _require_role(x_user_role, READ_ROLES)
    return get_dr_service().audit_log
