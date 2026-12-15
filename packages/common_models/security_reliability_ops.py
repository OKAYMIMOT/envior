"""Common models for PR 1.2 — Phase 2 Security, Reliability, and Operations."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class TenantAccessCheck(BaseModel):
    """Single tenant-scoped resource access check for multi-tenant security auditing."""

    actor_tenant_id: str = Field(..., min_length=1)
    resource_tenant_id: str = Field(..., min_length=1)
    resource_type: str = Field(..., min_length=1)
    resource_id: str = Field(..., min_length=1)
    action: Literal["read", "write", "export", "delete"] = "read"
    rls_enforced: bool = True
    membership_active: bool = True


class TenantSecurityAuditRequest(BaseModel):
    """Batch request to audit tenant isolation, RLS enforcement, and membership state."""

    checks: list[TenantAccessCheck] = Field(..., min_length=1)


class TenantAuditFinding(BaseModel):
    """Audit finding for a single tenant access check."""

    resource_type: str
    resource_id: str
    action: str
    allowed: bool
    violation_code: str | None = None
    reason: str


class TenantSecurityAuditResult(BaseModel):
    """Result of a multi-tenant security audit."""

    passed: bool
    total_checks: int
    denied_cross_tenant: int
    rls_violations: int
    revoked_membership_denials: int
    findings: list[TenantAuditFinding]
    audited_at: datetime


class PartnerTokenIssueRequest(BaseModel):
    """Request to issue a high-entropy, expiring, revocable, single-use partner token."""

    partner_id: str = Field(..., min_length=1)
    organization_id: str = Field(..., min_length=1)
    scope: str = Field(default="handoff:confirm", min_length=1)
    ttl_seconds: int = Field(default=900, ge=30, le=86400)


class PartnerTokenIssueResponse(BaseModel):
    """Issued partner token response (raw token returned only once at issuance)."""

    token_id: str
    raw_token: str
    partner_id: str
    organization_id: str
    scope: str
    expires_at: datetime


class PartnerTokenVerifyRequest(BaseModel):
    """Request to verify and consume a single-use partner token."""

    raw_token: str = Field(..., min_length=16)
    partner_id: str = Field(..., min_length=1)
    required_scope: str = Field(default="handoff:confirm", min_length=1)


class PartnerTokenVerifyResponse(BaseModel):
    """Verification outcome for a partner token."""

    valid: bool
    token_id: str | None = None
    organization_id: str | None = None
    reason: str
    replay_detected: bool = False
    rate_limited: bool = False


class AuditEventRecord(BaseModel):
    """Ordered audit event for off-host replication."""

    sequence: int = Field(..., ge=1)
    event_id: str = Field(..., min_length=1)
    organization_id: str = Field(..., min_length=1)
    action: str = Field(..., min_length=1)
    actor: str = Field(..., min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)


class AuditReplicationRequest(BaseModel):
    """Idempotent batch of ordered audit events to replicate off-host."""

    batch_id: str = Field(..., min_length=1)
    destination: str = Field(default="s3-immutable-audit", min_length=1)
    events: list[AuditEventRecord] = Field(..., min_length=1)


class AuditReplicationCheckpoint(BaseModel):
    """Durable checkpoint for off-host audit replication."""

    destination: str
    last_sequence: int
    chain_hash: str
    replicated_count: int
    updated_at: datetime


class AuditReplicationResult(BaseModel):
    """Result of an audit replication batch."""

    batch_id: str
    idempotent_replay: bool
    accepted_events: int
    checkpoint: AuditReplicationCheckpoint


class BackupVerificationRequest(BaseModel):
    """Request to verify a backup artifact's checksum, encryption, and restore readiness."""

    backup_id: str = Field(..., min_length=1)
    organization_id: str = Field(..., min_length=1)
    payload_sample: str = Field(..., min_length=1)
    expected_sha256: str = Field(..., min_length=64, max_length=64)
    encrypted: bool = True
    kms_key_id: str | None = None
    rpo_seconds: int = Field(default=300, ge=0)
    rto_seconds: int = Field(default=900, ge=0)


class BackupVerificationResult(BaseModel):
    """Verification result for backup integrity and disposable restore exercise."""

    backup_id: str
    organization_id: str
    checksum_valid: bool
    encryption_valid: bool
    restore_verified: bool
    measured_rpo_seconds: int
    measured_rto_seconds: int
    verified_at: datetime
    notes: str


class IncidentAlertCreate(BaseModel):
    """Create an operational monitoring or security incident alert."""

    category: Literal["security", "database", "integration", "backup", "availability"]
    severity: Literal["low", "medium", "high", "critical"]
    title: str = Field(..., min_length=1)
    detail: str = Field(..., min_length=1)
    organization_id: str | None = None


class IncidentAlert(BaseModel):
    """Recorded operational incident alert."""

    alert_id: str
    category: str
    severity: str
    title: str
    detail: str
    organization_id: str | None = None
    escalated: bool
    created_at: datetime


class OpsHealthSnapshot(BaseModel):
    """Structured operational health and security posture snapshot."""

    status: Literal["healthy", "degraded", "critical"]
    active_partner_tokens: int
    revoked_partner_tokens: int
    replicated_audit_events: int
    verified_backups: int
    open_incidents: int
    critical_incidents: int
    checked_at: datetime
