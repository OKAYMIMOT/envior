"""Pydantic models for PR QA-37 — Disaster Recovery and Operational Continuity."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ApprovalStatus(str, Enum):
    PENDING_ORG_APPROVAL = "pending_org_approval"
    APPROVED = "approved"
    REJECTED = "rejected"


class BackupStatus(str, Enum):
    VERIFIED = "verified"
    CORRUPTED = "corrupted"
    EXPIRED = "expired"
    RESTORED = "restored"


class DrillStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"


class RecoveryTargets(BaseModel):
    rto_minutes: int = Field(default=60, ge=5, le=1440, description="Proposed Recovery Time Objective in minutes")
    rpo_minutes: int = Field(default=15, ge=1, le=1440, description="Proposed Recovery Point Objective in minutes")
    retention_days: int = Field(default=30, ge=7, le=365, description="Minimum encrypted backup retention in days")
    approval_status: ApprovalStatus = ApprovalStatus.PENDING_ORG_APPROVAL
    approved_by: str | None = None
    approved_at: datetime | None = None
    approval_notes: str = "Proposed targets awaiting formal Big Bear Food Bank organizational sign-off."


class RecoveryTargetsUpdate(BaseModel):
    rto_minutes: int = Field(ge=5, le=1440)
    rpo_minutes: int = Field(ge=1, le=1440)
    retention_days: int = Field(default=30, ge=7, le=365)
    notes: str = ""


class TargetApprovalRequest(BaseModel):
    status: ApprovalStatus
    approved_by: str = Field(min_length=2)
    notes: str = ""


class BackupCreateRequest(BaseModel):
    label: str = Field(default="scheduled-backup", min_length=2, max_length=80)
    initiated_by: str = Field(default="system-scheduler", min_length=2)
    retention_days: int | None = Field(default=None, ge=1, le=365)


class BackupRecord(BaseModel):
    backup_id: str
    label: str
    created_at: datetime
    expires_at: datetime
    initiated_by: str
    encrypted: bool = True
    encryption_algorithm: str = "HMAC-SHA256+PBKDF2-CTR"
    sha256_ciphertext: str
    sha256_plaintext: str
    size_bytes: int
    record_count: int
    status: BackupStatus = BackupStatus.VERIFIED
    last_verified_at: datetime | None = None


class BackupIntegrityResult(BaseModel):
    backup_id: str
    valid: bool
    encrypted: bool
    checksum_match: bool
    hmac_valid: bool
    decryption_ok: bool
    record_count: int
    checked_at: datetime
    detail: str


class RetentionCheckResult(BaseModel):
    checked_at: datetime
    retention_policy_days: int
    total_backups: int
    active_backups: int
    expired_backups: int
    compliant: bool
    pruned_backup_ids: list[str] = Field(default_factory=list)


class RestoreTestRequest(BaseModel):
    backup_id: str
    initiated_by: str = Field(default="dr-operator", min_length=2)
    verify_app_health: bool = True


class RestoreTestResult(BaseModel):
    restore_id: str
    backup_id: str
    isolated_environment: str
    db_recovered: bool
    app_recovered: bool
    restored_record_count: int
    expected_record_count: int
    elapsed_seconds: float
    within_rto: bool
    status: DrillStatus
    completed_at: datetime
    detail: str


class EmergencyAccessRequest(BaseModel):
    requested_by: str = Field(min_length=2)
    reason: str = Field(min_length=5, max_length=300)
    duration_minutes: int = Field(default=30, ge=5, le=120)


class EmergencyAccessSession(BaseModel):
    session_id: str
    requested_by: str
    reason: str
    issued_at: datetime
    expires_at: datetime
    active: bool = True
    revoked_at: datetime | None = None
    revoked_by: str | None = None
    token_preview: str


class EscalationStep(BaseModel):
    level: int
    role: str
    response_sla_minutes: int
    contact_channel: str
    trigger: str


class FallbackProcedure(BaseModel):
    procedure_id: str
    workflow: str
    manual_fallback: str
    reconciliation_steps: str
    max_offline_hours: int


class RecoveryDrillStep(BaseModel):
    step: str
    passed: bool
    elapsed_ms: float
    detail: str


class RecoveryDrillReport(BaseModel):
    drill_id: str
    executed_at: datetime
    executed_by: str
    isolated_environment: str
    rto_target_minutes: int
    rpo_target_minutes: int
    actual_rto_seconds: float
    rto_met: bool
    backup_id: str
    overall_status: DrillStatus
    steps: list[RecoveryDrillStep]
    audit_events_recorded: int


class DRAuditEntry(BaseModel):
    event_id: str
    timestamp: datetime
    actor: str
    action: str
    outcome: str
    details: dict[str, Any] = Field(default_factory=dict)
