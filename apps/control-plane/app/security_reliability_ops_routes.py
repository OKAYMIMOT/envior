"""Control-plane API routes for PR 1.2 — Phase 2 Security, Reliability, and Operations."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from packages.common_models.security_reliability_ops import (
    AuditReplicationCheckpoint,
    AuditReplicationRequest,
    AuditReplicationResult,
    BackupVerificationRequest,
    BackupVerificationResult,
    IncidentAlert,
    IncidentAlertCreate,
    OpsHealthSnapshot,
    PartnerTokenIssueRequest,
    PartnerTokenIssueResponse,
    PartnerTokenVerifyRequest,
    PartnerTokenVerifyResponse,
    TenantSecurityAuditRequest,
    TenantSecurityAuditResult,
)
from workers.intelligence.security_reliability_ops import (
    get_security_reliability_ops_service,
)

router = APIRouter(prefix="/api/v1/security-ops", tags=["security-reliability-ops"])


@router.post("/tenant-audit", response_model=TenantSecurityAuditResult)
def run_tenant_security_audit(
    payload: TenantSecurityAuditRequest,
) -> TenantSecurityAuditResult:
    """Audit multi-tenant isolation, forced RLS, and membership revocation."""
    return get_security_reliability_ops_service().audit_tenant_security(payload)


@router.post(
    "/partner-tokens",
    response_model=PartnerTokenIssueResponse,
    status_code=status.HTTP_201_CREATED,
)
def issue_partner_token(
    payload: PartnerTokenIssueRequest,
) -> PartnerTokenIssueResponse:
    """Issue a high-entropy, expiring, revocable, single-use partner token."""
    return get_security_reliability_ops_service().issue_partner_token(payload)


@router.post("/partner-tokens/verify", response_model=PartnerTokenVerifyResponse)
def verify_partner_token(
    payload: PartnerTokenVerifyRequest,
) -> PartnerTokenVerifyResponse:
    """Verify and consume a single-use partner token with replay and rate-limit protection."""
    return get_security_reliability_ops_service().verify_and_consume_partner_token(payload)


@router.post("/partner-tokens/{token_id}/revoke")
def revoke_partner_token(token_id: str) -> dict[str, object]:
    """Revoke a partner token by ID."""
    revoked = get_security_reliability_ops_service().revoke_partner_token(token_id)
    if not revoked:
        raise HTTPException(status_code=404, detail="Partner token not found.")
    return {"token_id": token_id, "revoked": True}


@router.post("/audit-replication", response_model=AuditReplicationResult)
def replicate_audit_events(
    payload: AuditReplicationRequest,
) -> AuditReplicationResult:
    """Replicate ordered audit events idempotently with SHA-256 chain integrity."""
    return get_security_reliability_ops_service().replicate_audit_events(payload)


@router.get(
    "/audit-replication/checkpoints",
    response_model=list[AuditReplicationCheckpoint],
)
def list_audit_replication_checkpoints() -> list[AuditReplicationCheckpoint]:
    """List current off-host audit replication checkpoints."""
    return get_security_reliability_ops_service().list_replication_checkpoints()


@router.post("/backup-verify", response_model=BackupVerificationResult)
def verify_backup_and_restore(
    payload: BackupVerificationRequest,
) -> BackupVerificationResult:
    """Verify backup checksum, encryption posture, and isolated restore readiness."""
    return get_security_reliability_ops_service().verify_backup_and_restore(payload)


@router.get("/health", response_model=OpsHealthSnapshot)
def get_security_ops_health() -> OpsHealthSnapshot:
    """Return structured operational health and security posture snapshot."""
    return get_security_reliability_ops_service().get_ops_health_snapshot()


@router.post(
    "/incidents",
    response_model=IncidentAlert,
    status_code=status.HTTP_201_CREATED,
)
def record_incident_alert(payload: IncidentAlertCreate) -> IncidentAlert:
    """Record an operational monitoring or security incident alert."""
    return get_security_reliability_ops_service().record_incident_alert(payload)


@router.get("/incidents", response_model=list[IncidentAlert])
def list_incident_alerts() -> list[IncidentAlert]:
    """List recorded operational incident alerts."""
    return get_security_reliability_ops_service().list_incident_alerts()
