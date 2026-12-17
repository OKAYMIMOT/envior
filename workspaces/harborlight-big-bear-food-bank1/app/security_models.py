"""Pydantic models for PR QA-38 — Production Security and Privacy Governance."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class SecurityControlDomain(str, Enum):
    AUTHENTICATION = "authentication"
    AUTHORIZATION = "authorization"
    DATABASE_ACCESS = "database_access"
    ENCRYPTION = "encryption"
    SECRETS_MANAGEMENT = "secrets_management"
    SESSION_SECURITY = "session_security"
    AUDIT_INTEGRITY = "audit_integrity"
    DATA_RETENTION = "data_retention"
    DATA_DELETION = "data_deletion"
    DATA_EXPORT = "data_export"
    SENSITIVE_DATA_REDACTION = "sensitive_data_redaction"
    THIRD_PARTY_INTEGRATIONS = "third_party_integrations"
    AI_DATA_HANDLING = "ai_data_handling"
    INCIDENT_RESPONSE = "incident_response"


class FindingSeverity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class FindingStatus(str, Enum):
    OPEN = "open"
    MITIGATED = "mitigated"
    RESOLVED = "resolved"
    ACCEPTED_RISK = "accepted_risk"


class SecurityFindingCreate(BaseModel):
    domain: SecurityControlDomain
    severity: FindingSeverity
    title: str = Field(..., min_length=3, max_length=200)
    description: str = Field(..., min_length=5, max_length=2000)
    remediation_plan: str = Field(default="", max_length=1000)
    component: str = Field(default="platform", max_length=120)


class SecurityFindingResolve(BaseModel):
    status: FindingStatus = FindingStatus.RESOLVED
    resolution_notes: str = Field(..., min_length=3, max_length=1000)


class SecurityFinding(BaseModel):
    finding_id: str
    domain: SecurityControlDomain
    severity: FindingSeverity
    status: FindingStatus = FindingStatus.OPEN
    title: str
    description: str
    remediation_plan: str = ""
    component: str = "platform"
    reported_by: str
    reported_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    resolution_notes: str | None = None


class DataRetentionPolicyRecord(BaseModel):
    policy_id: str
    data_category: str
    retention_days: int = Field(..., ge=1)
    deletion_method: str
    legal_hold_supported: bool = True
    contains_pii: bool = True
    notes: str = ""


class DeletionStatus(str, Enum):
    PENDING = "pending"
    APPROVED_AND_EXECUTED = "approved_and_executed"
    REJECTED = "rejected"


class DataDeletionRequestCreate(BaseModel):
    subject_type: str = Field(..., min_length=2, max_length=60)
    subject_id: str = Field(..., min_length=2, max_length=120)
    reason: str = Field(..., min_length=5, max_length=500)
    deletion_mode: str = Field(default="anonymize", pattern="^(anonymize|hard_delete)$")


class DataDeletionRequest(BaseModel):
    request_id: str
    subject_type: str
    subject_id: str
    reason: str
    deletion_mode: str = "anonymize"
    status: DeletionStatus = DeletionStatus.PENDING
    requested_by: str
    requested_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    approved_by: str | None = None
    completed_at: datetime | None = None


class SensitiveDataRedactionRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=10000)


class SensitiveDataRedactionResult(BaseModel):
    redacted_text: str
    total_redactions: int
    redactions_by_type: dict[str, int]


class SecurityScanCreate(BaseModel):
    scan_type: str = Field(..., pattern="^(dependency_scan|static_analysis|secret_scan)$")
    tool_name: str = Field(..., min_length=2, max_length=100)
    critical_count: int = Field(default=0, ge=0)
    high_count: int = Field(default=0, ge=0)
    medium_count: int = Field(default=0, ge=0)
    low_count: int = Field(default=0, ge=0)
    notes: str = Field(default="", max_length=1000)


class SecurityScanRecord(BaseModel):
    scan_id: str
    scan_type: str
    tool_name: str
    critical_count: int
    high_count: int
    medium_count: int
    low_count: int
    passed: bool
    executed_by: str
    executed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    notes: str = ""


class IndependentReviewCreate(BaseModel):
    reviewer_name: str = Field(..., min_length=2, max_length=150)
    reviewer_organization: str = Field(..., min_length=2, max_length=150)
    scope: str = Field(..., min_length=3, max_length=500)
    status: str = Field(default="approved", pattern="^(approved|approved_with_conditions|rejected)$")
    summary: str = Field(..., min_length=5, max_length=2000)


class IndependentReviewSignoff(BaseModel):
    review_id: str
    reviewer_name: str
    reviewer_organization: str
    scope: str
    status: str
    summary: str
    recorded_by: str
    signed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SecurityAuditEntry(BaseModel):
    entry_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    actor: str
    role: str
    action: str
    details: dict[str, Any] = Field(default_factory=dict)
    previous_hash: str
    entry_hash: str


class SecurityGovernanceSummary(BaseModel):
    release_ready: bool
    release_blocked: bool
    blocking_reasons: list[str]
    open_critical_findings: int
    open_high_findings: int
    total_findings: int
    audit_chain_valid: bool
    audit_entry_count: int
    independent_reviews_approved: int
    latest_scans_passed: bool
    domains_covered: int
