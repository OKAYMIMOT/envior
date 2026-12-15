"""P9-04 — Project maintenance and lifecycle manager data models.

Defines typed Pydantic v2 contracts for keeping delivered applications healthy
after initial completion:
- Owner-controlled maintenance cadence and permission policies
- Dependency update checks (semver classification)
- Security advisory tracking
- Documentation drift detection
- Test regression detection
- API deprecation detection
- Backup/restore verification checks
- Isolated environment update testing (reusing EnvironmentState lifecycle)
- Breaking-change approval workflow
- Maintenance tasks, alerts, and tamper-evident audit history

Reuses ENVIOR L3-verified capability patterns:
- instructor-container-blueprint
- instructor-data-models
- instructor-api-subsystem
- resend-python-container-blueprint
- openai-swarm-data-models
- qdrant-client-data-models
- unleash-client-python-container-blueprint
- stripe-python-api-subsystem
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated container environment blueprint for validating maintenance updates before rollout.",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 contracts for maintenance policies, findings, tasks, alerts, and audit trails.",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane endpoints for maintenance lifecycle, scans, approvals, and audit logs.",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Structured maintenance alert dispatch and project-owner notification payloads.",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Actor attribution, approval decisions, and maintenance task ownership schemas.",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Deterministic finding fingerprinting, backup checksum metadata, and audit-chain hashing.",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Owner-controlled cadence policies, permission gates, and breaking-change approval switches.",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Maintenance SLA tracking, backup/restore accounting, and lifecycle state transitions.",
    },
}


class ProjectLifecycleState(StrEnum):
    """Lifecycle states for a delivered ENVIOR application."""

    ACTIVE = "ACTIVE"
    MAINTENANCE_DUE = "MAINTENANCE_DUE"
    MAINTENANCE_RUNNING = "MAINTENANCE_RUNNING"
    DEGRADED = "DEGRADED"
    DEPRECATED = "DEPRECATED"
    ARCHIVED = "ARCHIVED"


ALLOWED_PROJECT_LIFECYCLE_TRANSITIONS: dict[
    ProjectLifecycleState, frozenset[ProjectLifecycleState]
] = {
    ProjectLifecycleState.ACTIVE: frozenset(
        {
            ProjectLifecycleState.MAINTENANCE_DUE,
            ProjectLifecycleState.MAINTENANCE_RUNNING,
            ProjectLifecycleState.DEGRADED,
            ProjectLifecycleState.DEPRECATED,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.MAINTENANCE_DUE: frozenset(
        {
            ProjectLifecycleState.ACTIVE,
            ProjectLifecycleState.MAINTENANCE_RUNNING,
            ProjectLifecycleState.DEGRADED,
            ProjectLifecycleState.DEPRECATED,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.MAINTENANCE_RUNNING: frozenset(
        {
            ProjectLifecycleState.ACTIVE,
            ProjectLifecycleState.MAINTENANCE_DUE,
            ProjectLifecycleState.DEGRADED,
        }
    ),
    ProjectLifecycleState.DEGRADED: frozenset(
        {
            ProjectLifecycleState.MAINTENANCE_RUNNING,
            ProjectLifecycleState.ACTIVE,
            ProjectLifecycleState.DEPRECATED,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.DEPRECATED: frozenset(
        {
            ProjectLifecycleState.ACTIVE,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.ARCHIVED: frozenset(),
}


class MaintenanceCadence(StrEnum):
    """Owner-controlled maintenance scan cadence."""

    DAILY = "daily"
    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    MONTHLY = "monthly"
    MANUAL = "manual"


class MaintenancePermission(StrEnum):
    """Owner-controlled automation permission level for project maintenance."""

    READ_ONLY = "read_only"
    CHECK_ONLY = "check_only"
    AUTO_PATCH = "auto_patch"
    AUTO_MINOR = "auto_minor"
    FULL_MANAGED = "full_managed"


class MaintenanceCheckType(StrEnum):
    """Supported post-delivery maintenance checks."""

    DEPENDENCY_UPDATE = "dependency_update"
    SECURITY_ADVISORY = "security_advisory"
    DOC_DRIFT = "doc_drift"
    TEST_REGRESSION = "test_regression"
    API_DEPRECATION = "api_deprecation"
    BACKUP_RESTORE = "backup_restore"


class SeverityLevel(StrEnum):
    """Severity classification for findings, tasks, and alerts."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SemverChangeType(StrEnum):
    """Semantic version delta classification."""

    PATCH = "patch"
    MINOR = "minor"
    MAJOR = "major"
    UNKNOWN = "unknown"


class MaintenanceTaskStatus(StrEnum):
    """Lifecycle status of an actionable maintenance task."""

    OPEN = "open"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    TESTING_ISOLATED = "testing_isolated"
    TEST_FAILED = "test_failed"
    APPLIED = "applied"
    ROLLED_BACK = "rolled_back"
    DISMISSED = "dismissed"


class AlertStatus(StrEnum):
    """Lifecycle status of a maintenance alert."""

    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


def _utc_now() -> datetime:
    return datetime.now(UTC)


class MaintenancePolicy(BaseModel):
    """Owner-controlled maintenance cadence and permission policy."""

    project_id: str = Field(..., min_length=1)
    owner_id: str = Field(..., min_length=1)
    cadence: MaintenanceCadence = MaintenanceCadence.WEEKLY
    permission: MaintenancePermission = MaintenancePermission.AUTO_PATCH
    allowed_check_types: list[MaintenanceCheckType] = Field(
        default_factory=lambda: list(MaintenanceCheckType)
    )
    require_approval_for_breaking: bool = True
    require_isolated_testing: bool = True
    backup_max_age_hours: int = Field(default=24, ge=1, le=720)
    doc_drift_max_lag_days: int = Field(default=14, ge=1, le=365)
    alert_channels: list[str] = Field(default_factory=lambda: ["email"])
    paused: bool = False
    updated_at: datetime = Field(default_factory=_utc_now)
    updated_by: str = Field(..., min_length=1)

    @field_validator("allowed_check_types")
    @classmethod
    def _dedupe_check_types(cls, value: list[MaintenanceCheckType]) -> list[MaintenanceCheckType]:
        seen: list[MaintenanceCheckType] = []
        for item in value:
            if item not in seen:
                seen.append(item)
        return seen


class DependencySpec(BaseModel):
    """Installed vs. latest dependency specification for update checks."""

    name: str = Field(..., min_length=1)
    current_version: str = Field(..., min_length=1)
    latest_version: str = Field(..., min_length=1)
    ecosystem: str = Field(default="pypi", min_length=1)
    is_direct: bool = True
    changelog_notes: str = ""


class SecurityAdvisoryInput(BaseModel):
    """Security advisory affecting a project dependency."""

    advisory_id: str = Field(..., min_length=1)
    package_name: str = Field(..., min_length=1)
    affected_version: str = Field(..., min_length=1)
    fixed_version: str | None = None
    severity: SeverityLevel = SeverityLevel.HIGH
    cve: str | None = None
    summary: str = Field(..., min_length=1)


class DocDriftInput(BaseModel):
    """Documentation vs. codebase freshness check input."""

    doc_path: str = Field(..., min_length=1)
    referenced_symbol: str = Field(..., min_length=1)
    code_exists: bool = True
    last_doc_commit_age_days: int = Field(default=0, ge=0)
    last_code_commit_age_days: int = Field(default=0, ge=0)
    summary: str = ""


class TestSuiteSnapshot(BaseModel):
    """Test suite execution snapshot compared against baseline."""

    __test__ = False

    suite_name: str = Field(..., min_length=1)
    previous_passed: int = Field(..., ge=0)
    current_passed: int = Field(..., ge=0)
    previous_total: int = Field(..., ge=0)
    current_total: int = Field(..., ge=0)
    failed_tests: list[str] = Field(default_factory=list)
    coverage_delta: float = 0.0


class ApiDeprecationInput(BaseModel):
    """Deprecated API usage detected in a delivered project."""

    api_name: str = Field(..., min_length=1)
    deprecated_in: str = Field(..., min_length=1)
    removal_version: str | None = None
    sunset_date: datetime | None = None
    call_sites: list[str] = Field(default_factory=list)
    replacement: str | None = None


class BackupRestoreSnapshot(BaseModel):
    """Backup freshness and restore verification evidence."""

    backup_id: str = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=_utc_now)
    checksum: str = ""
    restore_tested: bool = False
    restore_passed: bool = False
    restore_duration_seconds: float = Field(default=0.0, ge=0.0)
    rpo_hours: float = Field(default=0.0, ge=0.0)
    rto_minutes: float = Field(default=0.0, ge=0.0)


class RegisterProjectRequest(BaseModel):
    """Request to enroll a delivered project into lifecycle maintenance."""

    project_id: str = Field(..., min_length=1)
    owner_id: str = Field(..., min_length=1)
    cadence: MaintenanceCadence = MaintenanceCadence.WEEKLY
    permission: MaintenancePermission = MaintenancePermission.AUTO_PATCH
    allowed_check_types: list[MaintenanceCheckType] = Field(
        default_factory=lambda: list(MaintenanceCheckType)
    )
    backup_max_age_hours: int = Field(default=24, ge=1, le=720)
    doc_drift_max_lag_days: int = Field(default=14, ge=1, le=365)
    alert_channels: list[str] = Field(default_factory=lambda: ["email"])


class PolicyUpdateRequest(BaseModel):
    """Owner request to update maintenance cadence or permissions."""

    actor_id: str = Field(..., min_length=1)
    cadence: MaintenanceCadence | None = None
    permission: MaintenancePermission | None = None
    allowed_check_types: list[MaintenanceCheckType] | None = None
    backup_max_age_hours: int | None = Field(default=None, ge=1, le=720)
    doc_drift_max_lag_days: int | None = Field(default=None, ge=1, le=365)
    alert_channels: list[str] | None = None
    paused: bool | None = None


class LifecycleTransitionRequest(BaseModel):
    """Request to transition a delivered project's lifecycle state."""

    actor_id: str = Field(..., min_length=1)
    target_state: ProjectLifecycleState
    reason: str = Field(default="", max_length=500)


class ProjectMaintenanceScanRequest(BaseModel):
    """Input payload for running maintenance health checks on a project."""

    project_id: str = Field(..., min_length=1)
    actor_id: str = Field(..., min_length=1)
    dependencies: list[DependencySpec] = Field(default_factory=list)
    advisories: list[SecurityAdvisoryInput] = Field(default_factory=list)
    doc_checks: list[DocDriftInput] = Field(default_factory=list)
    test_snapshots: list[TestSuiteSnapshot] = Field(default_factory=list)
    api_deprecations: list[ApiDeprecationInput] = Field(default_factory=list)
    backup_snapshots: list[BackupRestoreSnapshot] = Field(default_factory=list)
    check_backup_presence: bool = False


class MaintenanceFinding(BaseModel):
    """Normalized finding emitted by any maintenance check."""

    finding_id: str
    project_id: str
    check_type: MaintenanceCheckType
    severity: SeverityLevel
    title: str
    description: str
    change_type: SemverChangeType = SemverChangeType.UNKNOWN
    breaking_change: bool = False
    remediation_action: str
    fingerprint: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    detected_at: datetime = Field(default_factory=_utc_now)


class IsolatedTestResult(BaseModel):
    """Evidence of testing a maintenance update inside an isolated environment."""

    run_id: str
    environment_id: str
    environment_state: str
    lifecycle_path: list[str] = Field(default_factory=list)
    isolated: bool = True
    passed: bool
    command: str
    tests_run: int = Field(default=0, ge=0)
    tests_failed: int = Field(default=0, ge=0)
    summary: str = ""
    executed_at: datetime = Field(default_factory=_utc_now)


class MaintenanceTask(BaseModel):
    """Actionable maintenance task derived from a finding."""

    task_id: str
    project_id: str
    finding_id: str
    fingerprint: str
    check_type: MaintenanceCheckType
    severity: SeverityLevel
    title: str
    change_type: SemverChangeType = SemverChangeType.UNKNOWN
    breaking_change: bool = False
    requires_approval: bool = False
    status: MaintenanceTaskStatus = MaintenanceTaskStatus.OPEN
    approved_by: str | None = None
    approved_at: datetime | None = None
    approval_note: str | None = None
    isolated_test_result: IsolatedTestResult | None = None
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)


class MaintenanceAlert(BaseModel):
    """Owner-facing alert generated for critical, high, or breaking findings."""

    alert_id: str
    project_id: str
    task_id: str | None = None
    finding_id: str | None = None
    severity: SeverityLevel
    title: str
    message: str
    channels: list[str] = Field(default_factory=list)
    status: AlertStatus = AlertStatus.OPEN
    created_at: datetime = Field(default_factory=_utc_now)
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None


class MaintenanceAuditEntry(BaseModel):
    """Tamper-evident hash-chained audit record for maintenance actions."""

    audit_id: str
    project_id: str
    actor_id: str
    action: str
    target_type: str
    target_id: str
    details: dict[str, Any] = Field(default_factory=dict)
    previous_hash: str
    entry_hash: str
    timestamp: datetime = Field(default_factory=_utc_now)


class ProjectMaintenanceScanReport(BaseModel):
    """Summary returned after executing a maintenance scan."""

    scan_id: str
    project_id: str
    lifecycle_state: ProjectLifecycleState
    health_score: float
    checks_executed: list[MaintenanceCheckType]
    findings: list[MaintenanceFinding]
    tasks_created: list[MaintenanceTask]
    alerts_created: list[MaintenanceAlert]
    scanned_at: datetime = Field(default_factory=_utc_now)


class ProjectMaintenanceState(BaseModel):
    """Current lifecycle and health summary for a managed project."""

    project_id: str
    owner_id: str
    lifecycle_state: ProjectLifecycleState
    policy: MaintenancePolicy
    health_score: float = Field(default=100.0, ge=0.0, le=100.0)
    last_scan_at: datetime | None = None
    next_scheduled_scan_at: datetime | None = None
    open_tasks: int = 0
    open_alerts: int = 0
    critical_findings: int = 0


class TaskApprovalRequest(BaseModel):
    """Owner approval or rejection decision for a maintenance task."""

    actor_id: str = Field(..., min_length=1)
    approved: bool
    note: str = Field(default="", max_length=500)


class IsolatedTestRunRequest(BaseModel):
    """Request to validate a maintenance task inside an isolated environment."""

    actor_id: str = Field(..., min_length=1)
    environment_id: str = Field(..., min_length=1)
    isolated: bool = True
    command: str = Field(default="pytest -q", min_length=1)
    passed: bool = True
    tests_run: int = Field(default=1, ge=0)
    tests_failed: int = Field(default=0, ge=0)
    summary: str = Field(default="Isolated test suite passed.", max_length=500)


class ApplyTaskRequest(BaseModel):
    """Request to apply a tested and approved maintenance task."""

    actor_id: str = Field(..., min_length=1)
    note: str = Field(default="", max_length=500)


class AlertAcknowledgeRequest(BaseModel):
    """Request to acknowledge or resolve a maintenance alert."""

    actor_id: str = Field(..., min_length=1)
    resolve: bool = False
