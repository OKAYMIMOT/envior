"""Pydantic models for PR QA-44 — Controlled Production Pilot."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class PilotStage(str, Enum):
    PREPARATION = "preparation"
    AUTHORIZED = "authorized"
    ACTIVE_PILOT = "active_pilot"
    UNDER_REVIEW = "under_review"
    PAUSED = "paused"
    COMPLETED = "completed"


class PilotDecisionType(str, Enum):
    PENDING = "pending"
    CONTINUE = "continue"
    EXPAND = "expand"
    PAUSE = "pause"


class PrerequisiteStatus(str, Enum):
    PENDING = "pending"
    VERIFIED = "verified"
    BLOCKED = "blocked"


class PilotPrerequisite(BaseModel):
    prereq_id: str
    code: str
    title: str
    status: PrerequisiteStatus = PrerequisiteStatus.PENDING
    verified_by: str | None = None
    verified_at: datetime | None = None
    notes: str = ""


class PrerequisiteVerifyRequest(BaseModel):
    verified_by: str = Field(min_length=2, max_length=100)
    notes: str = Field(default="", max_length=500)


class PilotAuthorizationRequest(BaseModel):
    authorized_by: str = Field(min_length=2, max_length=100)
    approver_title: str = Field(min_length=2, max_length=120)
    scope_summary: str = Field(min_length=5, max_length=500)
    real_data_authorized: bool = True
    notes: str = Field(default="", max_length=500)


class PilotAuthorization(BaseModel):
    authorized: bool = False
    authorized_by: str | None = None
    approver_title: str | None = None
    scope_summary: str = ""
    real_data_authorized: bool = False
    sole_system_of_record: bool = False
    authorized_at: datetime | None = None
    notes: str = ""


class PilotAdminAccountCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    role: str = Field(default="admin", min_length=2, max_length=64)
    mfa_enabled: bool = True
    permissions_verified: bool = True


class PilotAdminAccount(BaseModel):
    account_id: str
    username: str
    role: str
    mfa_enabled: bool
    permissions_verified: bool
    created_by: str
    created_at: datetime


class PilotRecordComparisonCreate(BaseModel):
    domain: str = Field(min_length=2, max_length=64)
    harborlight_record_id: str = Field(min_length=2, max_length=100)
    legacy_reference_id: str = Field(min_length=2, max_length=100)
    matched: bool = True
    discrepancy_notes: str = Field(default="", max_length=500)
    recorded_by: str = Field(default="pilot-staff", min_length=2, max_length=100)


class PilotRecordComparison(BaseModel):
    comparison_id: str
    domain: str
    harborlight_record_id: str
    legacy_reference_id: str
    matched: bool
    discrepancy_notes: str = ""
    recorded_by: str
    recorded_at: datetime


class PilotIssueSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class PilotIssueCategory(str, Enum):
    ERROR = "error"
    USABILITY = "usability"
    PERFORMANCE = "performance"
    ACCESS = "access"
    RECONCILIATION = "reconciliation"


class PilotIssueStatus(str, Enum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    RESOLVED = "resolved"


class PilotIssueCreate(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    category: PilotIssueCategory = PilotIssueCategory.USABILITY
    severity: PilotIssueSeverity = PilotIssueSeverity.MEDIUM
    description: str = Field(min_length=5, max_length=1000)
    reported_by: str = Field(default="pilot-staff", min_length=2, max_length=100)


class PilotIssueResolveRequest(BaseModel):
    resolved_by: str = Field(min_length=2, max_length=100)
    resolution_notes: str = Field(min_length=3, max_length=500)


class PilotIssue(BaseModel):
    issue_id: str
    title: str
    category: PilotIssueCategory
    severity: PilotIssueSeverity
    status: PilotIssueStatus = PilotIssueStatus.OPEN
    description: str
    reported_by: str
    reported_at: datetime
    resolved_by: str | None = None
    resolution_notes: str = ""
    resolved_at: datetime | None = None


class PilotPerformanceMetricCreate(BaseModel):
    metric_name: str = Field(min_length=2, max_length=100)
    value: float
    unit: str = Field(min_length=1, max_length=32)
    target_threshold: float
    lower_is_better: bool = True
    recorded_by: str = Field(default="pilot-staff", min_length=2, max_length=100)


class PilotPerformanceMetric(BaseModel):
    metric_id: str
    metric_name: str
    value: float
    unit: str
    target_threshold: float
    within_target: bool
    recorded_by: str
    recorded_at: datetime


class PilotManagementDecisionRequest(BaseModel):
    decision: PilotDecisionType
    decided_by: str = Field(min_length=2, max_length=100)
    rationale: str = Field(min_length=5, max_length=1000)
    next_review_date: str = Field(min_length=4, max_length=64)


class PilotManagementDecision(BaseModel):
    decision: PilotDecisionType = PilotDecisionType.PENDING
    decided_by: str | None = None
    rationale: str = ""
    sole_system_of_record: bool = False
    next_review_date: str | None = None
    decided_at: datetime | None = None


class PilotAuditEntry(BaseModel):
    entry_id: str
    action: str
    actor: str
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime


class PilotReadinessSummary(BaseModel):
    stage: PilotStage
    prerequisites_verified: int
    prerequisites_total: int
    all_prerequisites_met: bool
    authorization: PilotAuthorization
    admin_accounts_count: int
    comparisons_total: int
    comparisons_matched: int
    match_rate_pct: float
    open_issues_count: int
    critical_open_issues: int
    performance_metrics_count: int
    management_decision: PilotManagementDecision
    sole_system_of_record: bool = False
