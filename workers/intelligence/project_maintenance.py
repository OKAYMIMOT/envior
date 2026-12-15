"""P9-04 — Project maintenance and lifecycle manager engine.

Keeps delivered applications healthy after initial completion by orchestrating:
- Owner-controlled maintenance cadence and permission policies
- Dependency update checks (semver delta classification)
- Security advisory triage
- Documentation drift detection
- Test regression detection
- API deprecation tracking
- Backup freshness and restore verification checks
- Isolated environment update verification (reusing EnvironmentState transitions)
- Mandatory owner approval for breaking changes
- Maintenance tasks, alerts, and SHA-256 hash-chained audit history
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from packages.common_models.lifecycle import EnvironmentState, validate_transition
from packages.common_models.project_maintenance import (
    ALLOWED_PROJECT_LIFECYCLE_TRANSITIONS,
    AlertAcknowledgeRequest,
    AlertStatus,
    ApiDeprecationInput,
    ApplyTaskRequest,
    BackupRestoreSnapshot,
    DependencySpec,
    DocDriftInput,
    IsolatedTestResult,
    IsolatedTestRunRequest,
    LifecycleTransitionRequest,
    MaintenanceAlert,
    MaintenanceAuditEntry,
    MaintenanceCadence,
    MaintenanceCheckType,
    MaintenanceFinding,
    MaintenancePermission,
    MaintenancePolicy,
    MaintenanceTask,
    MaintenanceTaskStatus,
    PolicyUpdateRequest,
    ProjectLifecycleState,
    ProjectMaintenanceScanReport,
    ProjectMaintenanceScanRequest,
    ProjectMaintenanceState,
    RegisterProjectRequest,
    SecurityAdvisoryInput,
    SemverChangeType,
    SeverityLevel,
    TaskApprovalRequest,
    TestSuiteSnapshot,
)

_SEMVER_RE = re.compile(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?")

_CADENCE_DELTAS: dict[MaintenanceCadence, timedelta | None] = {
    MaintenanceCadence.DAILY: timedelta(days=1),
    MaintenanceCadence.WEEKLY: timedelta(days=7),
    MaintenanceCadence.BIWEEKLY: timedelta(days=14),
    MaintenanceCadence.MONTHLY: timedelta(days=30),
    MaintenanceCadence.MANUAL: None,
}

_SEVERITY_PENALTY: dict[SeverityLevel, float] = {
    SeverityLevel.LOW: 3.0,
    SeverityLevel.MEDIUM: 8.0,
    SeverityLevel.HIGH: 18.0,
    SeverityLevel.CRITICAL: 30.0,
}

_ISOLATED_ENV_BOOT_SEQUENCE: tuple[EnvironmentState, ...] = (
    EnvironmentState.REQUESTED,
    EnvironmentState.VALIDATING,
    EnvironmentState.QUEUED,
    EnvironmentState.PROVISIONING,
    EnvironmentState.CONFIGURING,
    EnvironmentState.DEPLOYING,
    EnvironmentState.HEALTH_CHECK,
    EnvironmentState.READY,
    EnvironmentState.TESTING,
)


class MaintenanceError(RuntimeError):
    """Base error for project maintenance and lifecycle violations."""


class MaintenanceNotFoundError(KeyError):
    """Raised when a managed project, task, or alert cannot be found."""


class MaintenancePermissionError(MaintenanceError):
    """Raised when an actor lacks permission for a maintenance action."""


class MaintenancePolicyError(MaintenanceError):
    """Raised when an operation violates project maintenance policy."""


class ApprovalRequiredError(MaintenanceError):
    """Raised when applying a breaking or approval-gated task without owner approval."""


class IsolatedTestRequiredError(MaintenanceError):
    """Raised when attempting to apply an update without passing isolated environment tests."""


class InvalidLifecycleTransitionError(ValueError):
    """Raised when a delivered project attempts an invalid lifecycle state transition."""


def parse_semver(version: str) -> tuple[int, int, int] | None:
    """Extract (major, minor, patch) tuple from a semver-like version string."""
    match = _SEMVER_RE.search(version.strip())
    if not match:
        return None
    major = int(match.group(1))
    minor = int(match.group(2) or 0)
    patch = int(match.group(3) or 0)
    return (major, minor, patch)


def classify_semver_change(current_version: str, target_version: str) -> SemverChangeType:
    """Classify version delta between current and target versions."""
    cur = parse_semver(current_version)
    tgt = parse_semver(target_version)
    if cur is None or tgt is None:
        return SemverChangeType.UNKNOWN
    if tgt <= cur:
        return SemverChangeType.UNKNOWN
    if tgt[0] > cur[0]:
        return SemverChangeType.MAJOR
    if tgt[1] > cur[1]:
        return SemverChangeType.MINOR
    return SemverChangeType.PATCH


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _compute_fingerprint(project_id: str, check_type: MaintenanceCheckType, key: str) -> str:
    payload = f"{project_id}:{check_type.value}:{key}".encode()
    return hashlib.sha256(payload).hexdigest()[:16]


def _compute_audit_hash(
    *,
    previous_hash: str,
    audit_id: str,
    project_id: str,
    actor_id: str,
    action: str,
    target_type: str,
    target_id: str,
    details: dict[str, Any],
    timestamp_iso: str,
) -> str:
    canonical = json.dumps(
        {
            "previous_hash": previous_hash,
            "audit_id": audit_id,
            "project_id": project_id,
            "actor_id": actor_id,
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "details": details,
            "timestamp": timestamp_iso,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(canonical).hexdigest()


def _next_scan_time(cadence: MaintenanceCadence, reference: datetime) -> datetime | None:
    delta = _CADENCE_DELTAS[cadence]
    if delta is None:
        return None
    return reference + delta


class _ManagedProjectRecord:
    """In-memory aggregate for a managed project's maintenance state."""

    def __init__(self, policy: MaintenancePolicy) -> None:
        self.policy = policy
        self.lifecycle_state = ProjectLifecycleState.ACTIVE
        self.last_scan_at: datetime | None = None
        self.next_scheduled_scan_at: datetime | None = _next_scan_time(
            policy.cadence, policy.updated_at
        )
        self.findings: dict[str, MaintenanceFinding] = {}
        self.tasks: dict[str, MaintenanceTask] = {}
        self.alerts: dict[str, MaintenanceAlert] = {}
        self.audit_log: list[MaintenanceAuditEntry] = []


class ProjectMaintenanceManager:
    """Orchestrates post-delivery maintenance checks, approvals, isolated testing, and audits."""

    def __init__(self) -> None:
        self._projects: dict[str, _ManagedProjectRecord] = {}

    # ------------------------------------------------------------------
    # Project registration, policy, and lifecycle management
    # ------------------------------------------------------------------

    def register_project(self, request: RegisterProjectRequest) -> ProjectMaintenanceState:
        """Enroll a delivered project with owner-controlled maintenance settings."""
        if request.project_id in self._projects:
            raise MaintenancePolicyError(
                f"Project '{request.project_id}' is already enrolled in maintenance."
            )
        now = _utc_now()
        policy = MaintenancePolicy(
            project_id=request.project_id,
            owner_id=request.owner_id,
            cadence=request.cadence,
            permission=request.permission,
            allowed_check_types=request.allowed_check_types,
            require_approval_for_breaking=True,
            require_isolated_testing=True,
            backup_max_age_hours=request.backup_max_age_hours,
            doc_drift_max_lag_days=request.doc_drift_max_lag_days,
            alert_channels=request.alert_channels,
            paused=False,
            updated_at=now,
            updated_by=request.owner_id,
        )
        record = _ManagedProjectRecord(policy)
        self._projects[request.project_id] = record
        self._append_audit(
            record,
            actor_id=request.owner_id,
            action="project.registered",
            target_type="project",
            target_id=request.project_id,
            details={
                "cadence": policy.cadence.value,
                "permission": policy.permission.value,
                "allowed_check_types": [c.value for c in policy.allowed_check_types],
            },
        )
        return self._build_state(record)

    def get_project(self, project_id: str) -> ProjectMaintenanceState:
        """Return the current lifecycle and health state of a managed project."""
        return self._build_state(self._require_project(project_id))

    def list_projects(self) -> list[ProjectMaintenanceState]:
        """List all managed projects."""
        return [self._build_state(record) for record in self._projects.values()]

    def update_policy(
        self, project_id: str, request: PolicyUpdateRequest
    ) -> MaintenancePolicy:
        """Update maintenance cadence or permissions (project owner only)."""
        record = self._require_project(project_id)
        self._require_owner(record, request.actor_id, action="update maintenance policy")

        policy = record.policy
        changes: dict[str, Any] = {}
        if request.cadence is not None:
            policy.cadence = request.cadence
            changes["cadence"] = request.cadence.value
        if request.permission is not None:
            policy.permission = request.permission
            changes["permission"] = request.permission.value
        if request.allowed_check_types is not None:
            policy.allowed_check_types = list(dict.fromkeys(request.allowed_check_types))
            changes["allowed_check_types"] = [c.value for c in policy.allowed_check_types]
        if request.backup_max_age_hours is not None:
            policy.backup_max_age_hours = request.backup_max_age_hours
            changes["backup_max_age_hours"] = request.backup_max_age_hours
        if request.doc_drift_max_lag_days is not None:
            policy.doc_drift_max_lag_days = request.doc_drift_max_lag_days
            changes["doc_drift_max_lag_days"] = request.doc_drift_max_lag_days
        if request.alert_channels is not None:
            policy.alert_channels = list(request.alert_channels)
            changes["alert_channels"] = policy.alert_channels
        if request.paused is not None:
            policy.paused = request.paused
            changes["paused"] = request.paused

        now = _utc_now()
        policy.updated_at = now
        policy.updated_by = request.actor_id
        anchor = record.last_scan_at or now
        record.next_scheduled_scan_at = _next_scan_time(policy.cadence, anchor)

        self._append_audit(
            record,
            actor_id=request.actor_id,
            action="policy.updated",
            target_type="policy",
            target_id=project_id,
            details=changes,
        )
        return policy.model_copy(deep=True)

    def transition_lifecycle(
        self, project_id: str, request: LifecycleTransitionRequest
    ) -> ProjectMaintenanceState:
        """Transition a delivered project between valid lifecycle states (owner only)."""
        record = self._require_project(project_id)
        self._require_owner(record, request.actor_id, action="transition project lifecycle")

        current = record.lifecycle_state
        target = request.target_state
        if target not in ALLOWED_PROJECT_LIFECYCLE_TRANSITIONS[current]:
            raise InvalidLifecycleTransitionError(
                f"Lifecycle transition from {current.value} to {target.value} is not allowed."
            )
        record.lifecycle_state = target
        self._append_audit(
            record,
            actor_id=request.actor_id,
            action="lifecycle.transitioned",
            target_type="project",
            target_id=project_id,
            details={
                "from_state": current.value,
                "to_state": target.value,
                "reason": request.reason,
            },
        )
        return self._build_state(record)

    # ------------------------------------------------------------------
    # Maintenance checks & scanning
    # ------------------------------------------------------------------

    def run_maintenance_scan(
        self, request: ProjectMaintenanceScanRequest
    ) -> ProjectMaintenanceScanReport:
        """Execute enabled maintenance checks and emit findings, tasks, and alerts."""
        record = self._require_project(request.project_id)
        policy = record.policy

        if record.lifecycle_state == ProjectLifecycleState.ARCHIVED:
            raise MaintenancePolicyError(
                f"Project '{request.project_id}' is ARCHIVED and cannot run maintenance scans."
            )
        if policy.paused:
            raise MaintenancePolicyError(
                f"Maintenance is paused for project '{request.project_id}'."
            )

        now = _utc_now()
        allowed = set(policy.allowed_check_types)
        checks_executed: list[MaintenanceCheckType] = []
        new_findings: list[MaintenanceFinding] = []

        if MaintenanceCheckType.DEPENDENCY_UPDATE in allowed and request.dependencies:
            checks_executed.append(MaintenanceCheckType.DEPENDENCY_UPDATE)
            new_findings.extend(self._check_dependencies(record, request.dependencies))

        if MaintenanceCheckType.SECURITY_ADVISORY in allowed and request.advisories:
            checks_executed.append(MaintenanceCheckType.SECURITY_ADVISORY)
            new_findings.extend(self._check_security_advisories(record, request.advisories))

        if MaintenanceCheckType.DOC_DRIFT in allowed and request.doc_checks:
            checks_executed.append(MaintenanceCheckType.DOC_DRIFT)
            new_findings.extend(self._check_doc_drift(record, request.doc_checks))

        if MaintenanceCheckType.TEST_REGRESSION in allowed and request.test_snapshots:
            checks_executed.append(MaintenanceCheckType.TEST_REGRESSION)
            new_findings.extend(self._check_test_regressions(record, request.test_snapshots))

        if MaintenanceCheckType.API_DEPRECATION in allowed and request.api_deprecations:
            checks_executed.append(MaintenanceCheckType.API_DEPRECATION)
            new_findings.extend(self._check_api_deprecations(record, request.api_deprecations, now))

        if MaintenanceCheckType.BACKUP_RESTORE in allowed and (
            request.backup_snapshots or request.check_backup_presence
        ):
            checks_executed.append(MaintenanceCheckType.BACKUP_RESTORE)
            new_findings.extend(
                self._check_backup_restore(record, request.backup_snapshots, now)
            )

        tasks_created: list[MaintenanceTask] = []
        alerts_created: list[MaintenanceAlert] = []

        for finding in new_findings:
            record.findings[finding.finding_id] = finding
            task = self._ensure_task_for_finding(record, finding)
            if task is not None:
                tasks_created.append(task)
            if finding.severity in {SeverityLevel.HIGH, SeverityLevel.CRITICAL} or (
                finding.breaking_change
            ):
                alert = self._create_alert(record, finding, task.task_id if task else None)
                alerts_created.append(alert)

        record.last_scan_at = now
        record.next_scheduled_scan_at = _next_scan_time(policy.cadence, now)

        if (
            any(f.severity == SeverityLevel.CRITICAL for f in new_findings)
            and record.lifecycle_state != ProjectLifecycleState.DEGRADED
        ):
            record.lifecycle_state = ProjectLifecycleState.DEGRADED

        scan_id = f"scan-{uuid4().hex[:12]}"
        health_score = self._compute_health_score(record)

        self._append_audit(
            record,
            actor_id=request.actor_id,
            action="scan.completed",
            target_type="scan",
            target_id=scan_id,
            details={
                "checks_executed": [c.value for c in checks_executed],
                "findings_count": len(new_findings),
                "tasks_created": [t.task_id for t in tasks_created],
                "alerts_created": [a.alert_id for a in alerts_created],
                "health_score": health_score,
            },
        )

        return ProjectMaintenanceScanReport(
            scan_id=scan_id,
            project_id=request.project_id,
            lifecycle_state=record.lifecycle_state,
            health_score=health_score,
            checks_executed=checks_executed,
            findings=new_findings,
            tasks_created=tasks_created,
            alerts_created=alerts_created,
            scanned_at=now,
        )

    # ------------------------------------------------------------------
    # Task approval, isolated testing, and controlled application
    # ------------------------------------------------------------------

    def list_tasks(
        self, project_id: str, status: MaintenanceTaskStatus | None = None
    ) -> list[MaintenanceTask]:
        """List maintenance tasks for a project, optionally filtered by status."""
        record = self._require_project(project_id)
        tasks = list(record.tasks.values())
        if status is not None:
            tasks = [t for t in tasks if t.status == status]
        return [t.model_copy(deep=True) for t in tasks]

    def get_task(self, project_id: str, task_id: str) -> MaintenanceTask:
        """Fetch a specific maintenance task."""
        record = self._require_project(project_id)
        task = self._require_task(record, task_id)
        return task.model_copy(deep=True)

    def approve_task(
        self, project_id: str, task_id: str, request: TaskApprovalRequest
    ) -> MaintenanceTask:
        """Approve or reject a maintenance task (project owner only)."""
        record = self._require_project(project_id)
        self._require_owner(record, request.actor_id, action="approve or reject maintenance task")
        task = self._require_task(record, task_id)

        if task.status in {MaintenanceTaskStatus.APPLIED, MaintenanceTaskStatus.DISMISSED}:
            raise MaintenancePolicyError(
                f"Task '{task_id}' is already in terminal state '{task.status.value}'."
            )

        now = _utc_now()
        task.approved_by = request.actor_id
        task.approved_at = now
        task.approval_note = request.note
        task.status = (
            MaintenanceTaskStatus.APPROVED
            if request.approved
            else MaintenanceTaskStatus.REJECTED
        )
        task.updated_at = now

        self._append_audit(
            record,
            actor_id=request.actor_id,
            action="task.approved" if request.approved else "task.rejected",
            target_type="task",
            target_id=task_id,
            details={
                "breaking_change": task.breaking_change,
                "note": request.note,
                "status": task.status.value,
            },
        )
        return task.model_copy(deep=True)

    def run_isolated_test(
        self, project_id: str, task_id: str, request: IsolatedTestRunRequest
    ) -> IsolatedTestResult:
        """Validate a maintenance update inside an isolated test environment."""
        record = self._require_project(project_id)
        task = self._require_task(record, task_id)

        if not request.isolated:
            raise IsolatedTestRequiredError(
                "Maintenance updates must be tested in an isolated environment."
            )
        if task.status == MaintenanceTaskStatus.REJECTED:
            raise MaintenancePolicyError(
                f"Cannot run tests for rejected maintenance task '{task_id}'."
            )

        # Validate isolated sandbox lifecycle transitions using common_models.lifecycle
        lifecycle_path: list[str] = [EnvironmentState.REQUESTED.value]
        current_env_state = EnvironmentState.REQUESTED
        for next_state in _ISOLATED_ENV_BOOT_SEQUENCE[1:]:
            validate_transition(current_env_state, next_state)
            current_env_state = next_state
            lifecycle_path.append(current_env_state.value)

        final_env_state = EnvironmentState.READY if request.passed else EnvironmentState.FAILED
        validate_transition(current_env_state, final_env_state)
        lifecycle_path.append(final_env_state.value)

        now = _utc_now()
        result = IsolatedTestResult(
            run_id=f"iso-{uuid4().hex[:12]}",
            environment_id=request.environment_id,
            environment_state=final_env_state.value,
            lifecycle_path=lifecycle_path,
            isolated=True,
            passed=request.passed and request.tests_failed == 0,
            command=request.command,
            tests_run=request.tests_run,
            tests_failed=request.tests_failed,
            summary=request.summary,
            executed_at=now,
        )

        task.isolated_test_result = result
        if not result.passed:
            task.status = MaintenanceTaskStatus.TEST_FAILED
            self._create_raw_alert(
                record,
                severity=SeverityLevel.HIGH,
                title=f"Isolated test failed for {task.title}",
                message=(
                    f"Isolated test run {result.run_id} failed in environment "
                    f"'{request.environment_id}': {request.summary}"
                ),
                task_id=task.task_id,
                finding_id=task.finding_id,
            )
        elif task.status not in {
            MaintenanceTaskStatus.APPROVED,
            MaintenanceTaskStatus.PENDING_APPROVAL,
        }:
            task.status = MaintenanceTaskStatus.TESTING_ISOLATED
        task.updated_at = now

        self._append_audit(
            record,
            actor_id=request.actor_id,
            action="task.isolated_test_executed",
            target_type="task",
            target_id=task_id,
            details={
                "run_id": result.run_id,
                "environment_id": result.environment_id,
                "environment_state": result.environment_state,
                "passed": result.passed,
                "tests_run": result.tests_run,
                "tests_failed": result.tests_failed,
            },
        )
        return result.model_copy(deep=True)

    def apply_task(
        self, project_id: str, task_id: str, request: ApplyTaskRequest
    ) -> MaintenanceTask:
        """Apply a maintenance task after enforcing permissions, approval, and isolated tests."""
        record = self._require_project(project_id)
        task = self._require_task(record, task_id)
        policy = record.policy

        if policy.permission in {
            MaintenancePermission.READ_ONLY,
            MaintenancePermission.CHECK_ONLY,
        }:
            raise MaintenancePermissionError(
                f"Project policy permission '{policy.permission.value}' does not permit applying updates."
            )

        if task.status == MaintenanceTaskStatus.REJECTED:
            raise MaintenancePolicyError(f"Task '{task_id}' was rejected and cannot be applied.")

        if (task.breaking_change or task.requires_approval) and (
            task.approved_by is None or task.status == MaintenanceTaskStatus.PENDING_APPROVAL
        ):
            raise ApprovalRequiredError(
                f"Task '{task_id}' requires explicit project owner approval before applying."
            )

        if (
            task.isolated_test_result is None
            or not task.isolated_test_result.isolated
            or not task.isolated_test_result.passed
        ):
            raise IsolatedTestRequiredError(
                f"Task '{task_id}' must pass isolated environment tests before applying."
            )

        now = _utc_now()
        task.status = MaintenanceTaskStatus.APPLIED
        task.updated_at = now

        # Resolve alerts linked to this task
        for alert in record.alerts.values():
            if alert.task_id == task_id and alert.status != AlertStatus.RESOLVED:
                alert.status = AlertStatus.RESOLVED
                alert.acknowledged_by = request.actor_id
                alert.acknowledged_at = now

        # Recover DEGRADED project back to ACTIVE if no critical open tasks remain
        if record.lifecycle_state == ProjectLifecycleState.DEGRADED and not any(
            t.severity == SeverityLevel.CRITICAL and self._is_task_open(t)
            for t in record.tasks.values()
        ):
            record.lifecycle_state = ProjectLifecycleState.ACTIVE

        self._append_audit(
            record,
            actor_id=request.actor_id,
            action="task.applied",
            target_type="task",
            target_id=task_id,
            details={
                "note": request.note,
                "isolated_run_id": task.isolated_test_result.run_id,
                "approved_by": task.approved_by,
            },
        )
        return task.model_copy(deep=True)

    # ------------------------------------------------------------------
    # Alerts & auditable maintenance history
    # ------------------------------------------------------------------

    def list_alerts(
        self, project_id: str, status: AlertStatus | None = None
    ) -> list[MaintenanceAlert]:
        """List maintenance alerts for a project."""
        record = self._require_project(project_id)
        alerts = list(record.alerts.values())
        if status is not None:
            alerts = [a for a in alerts if a.status == status]
        return [a.model_copy(deep=True) for a in alerts]

    def acknowledge_alert(
        self, project_id: str, alert_id: str, request: AlertAcknowledgeRequest
    ) -> MaintenanceAlert:
        """Acknowledge or resolve a maintenance alert."""
        record = self._require_project(project_id)
        alert = record.alerts.get(alert_id)
        if alert is None:
            raise MaintenanceNotFoundError(
                f"Alert '{alert_id}' not found for project '{project_id}'."
            )
        now = _utc_now()
        alert.status = AlertStatus.RESOLVED if request.resolve else AlertStatus.ACKNOWLEDGED
        alert.acknowledged_by = request.actor_id
        alert.acknowledged_at = now

        self._append_audit(
            record,
            actor_id=request.actor_id,
            action="alert.resolved" if request.resolve else "alert.acknowledged",
            target_type="alert",
            target_id=alert_id,
            details={"status": alert.status.value},
        )
        return alert.model_copy(deep=True)

    def get_audit_history(self, project_id: str) -> list[MaintenanceAuditEntry]:
        """Return the complete tamper-evident maintenance audit history."""
        record = self._require_project(project_id)
        return [entry.model_copy(deep=True) for entry in record.audit_log]

    def verify_audit_chain(self, project_id: str) -> bool:
        """Verify SHA-256 hash chain integrity across all audit entries for a project."""
        record = self._require_project(project_id)
        expected_prev = "genesis"
        for entry in record.audit_log:
            if entry.previous_hash != expected_prev:
                return False
            recomputed = _compute_audit_hash(
                previous_hash=entry.previous_hash,
                audit_id=entry.audit_id,
                project_id=entry.project_id,
                actor_id=entry.actor_id,
                action=entry.action,
                target_type=entry.target_type,
                target_id=entry.target_id,
                details=entry.details,
                timestamp_iso=entry.timestamp.isoformat(),
            )
            if recomputed != entry.entry_hash:
                return False
            expected_prev = entry.entry_hash
        return True

    # ------------------------------------------------------------------
    # Individual check implementations
    # ------------------------------------------------------------------

    def _check_dependencies(
        self, record: _ManagedProjectRecord, deps: list[DependencySpec]
    ) -> list[MaintenanceFinding]:
        findings: list[MaintenanceFinding] = []
        for dep in deps:
            change_type = classify_semver_change(dep.current_version, dep.latest_version)
            if change_type == SemverChangeType.UNKNOWN:
                continue
            breaking = change_type == SemverChangeType.MAJOR
            severity = (
                SeverityLevel.HIGH
                if breaking
                else (
                    SeverityLevel.MEDIUM
                    if change_type == SemverChangeType.MINOR
                    else SeverityLevel.LOW
                )
            )
            fp = _compute_fingerprint(
                record.policy.project_id,
                MaintenanceCheckType.DEPENDENCY_UPDATE,
                f"{dep.ecosystem}:{dep.name}:{dep.latest_version}",
            )
            findings.append(
                MaintenanceFinding(
                    finding_id=f"fnd-{uuid4().hex[:12]}",
                    project_id=record.policy.project_id,
                    check_type=MaintenanceCheckType.DEPENDENCY_UPDATE,
                    severity=severity,
                    title=f"Update {dep.name} from {dep.current_version} to {dep.latest_version}",
                    description=(
                        f"{dep.ecosystem} dependency '{dep.name}' has a {change_type.value} "
                        f"update available ({dep.current_version} -> {dep.latest_version})."
                    ),
                    change_type=change_type,
                    breaking_change=breaking,
                    remediation_action=(
                        f"Upgrade {dep.name} to {dep.latest_version} in an isolated environment "
                        "and run the full regression suite."
                    ),
                    fingerprint=fp,
                    metadata={
                        "package": dep.name,
                        "ecosystem": dep.ecosystem,
                        "current_version": dep.current_version,
                        "latest_version": dep.latest_version,
                        "is_direct": dep.is_direct,
                    },
                )
            )
        return findings

    def _check_security_advisories(
        self, record: _ManagedProjectRecord, advisories: list[SecurityAdvisoryInput]
    ) -> list[MaintenanceFinding]:
        findings: list[MaintenanceFinding] = []
        for adv in advisories:
            change_type = (
                classify_semver_change(adv.affected_version, adv.fixed_version)
                if adv.fixed_version
                else SemverChangeType.UNKNOWN
            )
            breaking = change_type == SemverChangeType.MAJOR
            fp = _compute_fingerprint(
                record.policy.project_id,
                MaintenanceCheckType.SECURITY_ADVISORY,
                f"{adv.advisory_id}:{adv.package_name}",
            )
            remediation = (
                f"Upgrade {adv.package_name} to {adv.fixed_version} to remediate {adv.advisory_id}."
                if adv.fixed_version
                else f"Mitigate or replace {adv.package_name} for {adv.advisory_id} (no fixed version yet)."
            )
            findings.append(
                MaintenanceFinding(
                    finding_id=f"fnd-{uuid4().hex[:12]}",
                    project_id=record.policy.project_id,
                    check_type=MaintenanceCheckType.SECURITY_ADVISORY,
                    severity=adv.severity,
                    title=f"Security advisory {adv.advisory_id} in {adv.package_name}",
                    description=adv.summary,
                    change_type=change_type,
                    breaking_change=breaking,
                    remediation_action=remediation,
                    fingerprint=fp,
                    metadata={
                        "advisory_id": adv.advisory_id,
                        "cve": adv.cve,
                        "package": adv.package_name,
                        "affected_version": adv.affected_version,
                        "fixed_version": adv.fixed_version,
                    },
                )
            )
        return findings

    def _check_doc_drift(
        self, record: _ManagedProjectRecord, doc_checks: list[DocDriftInput]
    ) -> list[MaintenanceFinding]:
        findings: list[MaintenanceFinding] = []
        max_lag = record.policy.doc_drift_max_lag_days
        for item in doc_checks:
            lag_days = item.last_doc_commit_age_days - item.last_code_commit_age_days
            if item.code_exists and lag_days < max_lag:
                continue
            severity = SeverityLevel.HIGH if not item.code_exists else SeverityLevel.MEDIUM
            reason = (
                f"Documented symbol '{item.referenced_symbol}' no longer exists in code."
                if not item.code_exists
                else f"Documentation '{item.doc_path}' lags code changes by {lag_days} days (threshold: {max_lag}d)."
            )
            fp = _compute_fingerprint(
                record.policy.project_id,
                MaintenanceCheckType.DOC_DRIFT,
                f"{item.doc_path}:{item.referenced_symbol}",
            )
            findings.append(
                MaintenanceFinding(
                    finding_id=f"fnd-{uuid4().hex[:12]}",
                    project_id=record.policy.project_id,
                    check_type=MaintenanceCheckType.DOC_DRIFT,
                    severity=severity,
                    title=f"Documentation drift in {item.doc_path}",
                    description=item.summary or reason,
                    change_type=SemverChangeType.PATCH,
                    breaking_change=False,
                    remediation_action=f"Update {item.doc_path} to match current '{item.referenced_symbol}' behavior.",
                    fingerprint=fp,
                    metadata={
                        "doc_path": item.doc_path,
                        "referenced_symbol": item.referenced_symbol,
                        "code_exists": item.code_exists,
                        "lag_days": lag_days,
                    },
                )
            )
        return findings

    def _check_test_regressions(
        self, record: _ManagedProjectRecord, snapshots: list[TestSuiteSnapshot]
    ) -> list[MaintenanceFinding]:
        findings: list[MaintenanceFinding] = []
        for snap in snapshots:
            passed_drop = snap.previous_passed - snap.current_passed
            has_failures = len(snap.failed_tests) > 0
            coverage_drop = snap.coverage_delta < -2.0
            if passed_drop <= 0 and not has_failures and not coverage_drop:
                continue
            severity = (
                SeverityLevel.CRITICAL
                if (passed_drop > 0 or has_failures)
                else SeverityLevel.MEDIUM
            )
            fp = _compute_fingerprint(
                record.policy.project_id,
                MaintenanceCheckType.TEST_REGRESSION,
                f"{snap.suite_name}:{','.join(sorted(snap.failed_tests))}",
            )
            findings.append(
                MaintenanceFinding(
                    finding_id=f"fnd-{uuid4().hex[:12]}",
                    project_id=record.policy.project_id,
                    check_type=MaintenanceCheckType.TEST_REGRESSION,
                    severity=severity,
                    title=f"Test regression detected in {snap.suite_name}",
                    description=(
                        f"Suite '{snap.suite_name}': passed {snap.current_passed}/{snap.current_total} "
                        f"(previously {snap.previous_passed}/{snap.previous_total}), "
                        f"failed={len(snap.failed_tests)}, coverage_delta={snap.coverage_delta:+.2f}%."
                    ),
                    change_type=SemverChangeType.PATCH,
                    breaking_change=False,
                    remediation_action=(
                        f"Investigate failing tests in '{snap.suite_name}' and restore baseline pass rate."
                    ),
                    fingerprint=fp,
                    metadata={
                        "suite_name": snap.suite_name,
                        "passed_drop": passed_drop,
                        "failed_tests": snap.failed_tests,
                        "coverage_delta": snap.coverage_delta,
                    },
                )
            )
        return findings

    def _check_api_deprecations(
        self,
        record: _ManagedProjectRecord,
        deprecations: list[ApiDeprecationInput],
        now: datetime,
    ) -> list[MaintenanceFinding]:
        findings: list[MaintenanceFinding] = []
        for dep in deprecations:
            if not dep.call_sites:
                continue
            imminent = False
            if dep.sunset_date is not None:
                sunset = (
                    dep.sunset_date
                    if dep.sunset_date.tzinfo is not None
                    else dep.sunset_date.replace(tzinfo=UTC)
                )
                imminent = (sunset - now) <= timedelta(days=30)
            severity = SeverityLevel.HIGH if imminent or dep.removal_version else SeverityLevel.MEDIUM
            fp = _compute_fingerprint(
                record.policy.project_id,
                MaintenanceCheckType.API_DEPRECATION,
                f"{dep.api_name}:{dep.deprecated_in}",
            )
            replacement_hint = (
                f" Migrate call sites to '{dep.replacement}'." if dep.replacement else ""
            )
            findings.append(
                MaintenanceFinding(
                    finding_id=f"fnd-{uuid4().hex[:12]}",
                    project_id=record.policy.project_id,
                    check_type=MaintenanceCheckType.API_DEPRECATION,
                    severity=severity,
                    title=f"Deprecated API usage: {dep.api_name}",
                    description=(
                        f"API '{dep.api_name}' deprecated in {dep.deprecated_in} "
                        f"(removal: {dep.removal_version or 'scheduled'}) is referenced in "
                        f"{len(dep.call_sites)} call site(s)."
                    ),
                    change_type=SemverChangeType.MAJOR,
                    breaking_change=True,
                    remediation_action=f"Replace '{dep.api_name}' across {len(dep.call_sites)} call site(s).{replacement_hint}",
                    fingerprint=fp,
                    metadata={
                        "api_name": dep.api_name,
                        "deprecated_in": dep.deprecated_in,
                        "removal_version": dep.removal_version,
                        "call_sites": dep.call_sites,
                        "replacement": dep.replacement,
                    },
                )
            )
        return findings

    def _check_backup_restore(
        self,
        record: _ManagedProjectRecord,
        backups: list[BackupRestoreSnapshot],
        now: datetime,
    ) -> list[MaintenanceFinding]:
        findings: list[MaintenanceFinding] = []
        max_age = timedelta(hours=record.policy.backup_max_age_hours)

        if not backups:
            fp = _compute_fingerprint(
                record.policy.project_id,
                MaintenanceCheckType.BACKUP_RESTORE,
                "missing-backup",
            )
            findings.append(
                MaintenanceFinding(
                    finding_id=f"fnd-{uuid4().hex[:12]}",
                    project_id=record.policy.project_id,
                    check_type=MaintenanceCheckType.BACKUP_RESTORE,
                    severity=SeverityLevel.CRITICAL,
                    title="No backup snapshot available",
                    description="No backup snapshots were found for this delivered project.",
                    change_type=SemverChangeType.UNKNOWN,
                    breaking_change=False,
                    remediation_action="Create an immediate verified backup and execute a restore drill.",
                    fingerprint=fp,
                    metadata={"reason": "no_backups"},
                )
            )
            return findings

        for backup in backups:
            created = (
                backup.created_at
                if backup.created_at.tzinfo is not None
                else backup.created_at.replace(tzinfo=UTC)
            )
            age = now - created
            issues: list[str] = []
            severity = SeverityLevel.MEDIUM

            if age > max_age:
                issues.append(
                    f"backup age {age.total_seconds() / 3600:.1f}h exceeds {record.policy.backup_max_age_hours}h policy"
                )
                severity = SeverityLevel.HIGH
            if not backup.checksum.strip():
                issues.append("missing integrity checksum")
                severity = SeverityLevel.HIGH
            if not backup.restore_tested:
                issues.append("restore drill has not been executed")
                severity = max(severity, SeverityLevel.HIGH, key=self._severity_rank)
            elif not backup.restore_passed:
                issues.append("restore verification failed")
                severity = SeverityLevel.CRITICAL

            if not issues:
                continue

            fp = _compute_fingerprint(
                record.policy.project_id,
                MaintenanceCheckType.BACKUP_RESTORE,
                f"{backup.backup_id}:{','.join(issues)}",
            )
            findings.append(
                MaintenanceFinding(
                    finding_id=f"fnd-{uuid4().hex[:12]}",
                    project_id=record.policy.project_id,
                    check_type=MaintenanceCheckType.BACKUP_RESTORE,
                    severity=severity,
                    title=f"Backup/restore check failed for {backup.backup_id}",
                    description="; ".join(issues) + ".",
                    change_type=SemverChangeType.UNKNOWN,
                    breaking_change=False,
                    remediation_action=(
                        f"Re-run backup and isolated restore verification for '{backup.backup_id}'."
                    ),
                    fingerprint=fp,
                    metadata={
                        "backup_id": backup.backup_id,
                        "issues": issues,
                        "rpo_hours": backup.rpo_hours,
                        "rto_minutes": backup.rto_minutes,
                    },
                )
            )
        return findings

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _ensure_task_for_finding(
        self, record: _ManagedProjectRecord, finding: MaintenanceFinding
    ) -> MaintenanceTask | None:
        # Deduplicate against already-open tasks with the same fingerprint
        for existing in record.tasks.values():
            if existing.fingerprint == finding.fingerprint and self._is_task_open(existing):
                return None

        requires_approval = self._requires_approval(record.policy, finding)
        initial_status = (
            MaintenanceTaskStatus.PENDING_APPROVAL
            if requires_approval
            else MaintenanceTaskStatus.OPEN
        )
        now = _utc_now()
        task = MaintenanceTask(
            task_id=f"tsk-{uuid4().hex[:12]}",
            project_id=record.policy.project_id,
            finding_id=finding.finding_id,
            fingerprint=finding.fingerprint,
            check_type=finding.check_type,
            severity=finding.severity,
            title=finding.title,
            change_type=finding.change_type,
            breaking_change=finding.breaking_change,
            requires_approval=requires_approval,
            status=initial_status,
            created_at=now,
            updated_at=now,
        )
        record.tasks[task.task_id] = task
        return task

    @staticmethod
    def _requires_approval(policy: MaintenancePolicy, finding: MaintenanceFinding) -> bool:
        if finding.breaking_change:
            return True
        if policy.permission in {
            MaintenancePermission.READ_ONLY,
            MaintenancePermission.CHECK_ONLY,
        }:
            return True
        return (
            policy.permission == MaintenancePermission.AUTO_PATCH
            and finding.change_type == SemverChangeType.MINOR
        )

    def _create_alert(
        self,
        record: _ManagedProjectRecord,
        finding: MaintenanceFinding,
        task_id: str | None,
    ) -> MaintenanceAlert:
        return self._create_raw_alert(
            record,
            severity=finding.severity,
            title=finding.title,
            message=finding.description,
            task_id=task_id,
            finding_id=finding.finding_id,
        )

    def _create_raw_alert(
        self,
        record: _ManagedProjectRecord,
        *,
        severity: SeverityLevel,
        title: str,
        message: str,
        task_id: str | None = None,
        finding_id: str | None = None,
    ) -> MaintenanceAlert:
        alert = MaintenanceAlert(
            alert_id=f"alt-{uuid4().hex[:12]}",
            project_id=record.policy.project_id,
            task_id=task_id,
            finding_id=finding_id,
            severity=severity,
            title=title,
            message=message,
            channels=list(record.policy.alert_channels),
        )
        record.alerts[alert.alert_id] = alert
        return alert

    def _append_audit(
        self,
        record: _ManagedProjectRecord,
        *,
        actor_id: str,
        action: str,
        target_type: str,
        target_id: str,
        details: dict[str, Any],
    ) -> MaintenanceAuditEntry:
        previous_hash = record.audit_log[-1].entry_hash if record.audit_log else "genesis"
        audit_id = f"aud-{uuid4().hex[:12]}"
        timestamp = _utc_now()
        entry_hash = _compute_audit_hash(
            previous_hash=previous_hash,
            audit_id=audit_id,
            project_id=record.policy.project_id,
            actor_id=actor_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details,
            timestamp_iso=timestamp.isoformat(),
        )
        entry = MaintenanceAuditEntry(
            audit_id=audit_id,
            project_id=record.policy.project_id,
            actor_id=actor_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details,
            previous_hash=previous_hash,
            entry_hash=entry_hash,
            timestamp=timestamp,
        )
        record.audit_log.append(entry)
        return entry

    def _build_state(self, record: _ManagedProjectRecord) -> ProjectMaintenanceState:
        open_tasks = [t for t in record.tasks.values() if self._is_task_open(t)]
        open_alerts = [a for a in record.alerts.values() if a.status == AlertStatus.OPEN]
        critical_open = [t for t in open_tasks if t.severity == SeverityLevel.CRITICAL]
        return ProjectMaintenanceState(
            project_id=record.policy.project_id,
            owner_id=record.policy.owner_id,
            lifecycle_state=record.lifecycle_state,
            policy=record.policy.model_copy(deep=True),
            health_score=self._compute_health_score(record),
            last_scan_at=record.last_scan_at,
            next_scheduled_scan_at=record.next_scheduled_scan_at,
            open_tasks=len(open_tasks),
            open_alerts=len(open_alerts),
            critical_findings=len(critical_open),
        )

    def _compute_health_score(self, record: _ManagedProjectRecord) -> float:
        penalty = sum(
            _SEVERITY_PENALTY[t.severity]
            for t in record.tasks.values()
            if self._is_task_open(t)
        )
        return max(0.0, round(100.0 - penalty, 2))

    @staticmethod
    def _is_task_open(task: MaintenanceTask) -> bool:
        return task.status not in {
            MaintenanceTaskStatus.APPLIED,
            MaintenanceTaskStatus.DISMISSED,
            MaintenanceTaskStatus.REJECTED,
        }

    @staticmethod
    def _severity_rank(level: SeverityLevel) -> int:
        return {
            SeverityLevel.LOW: 1,
            SeverityLevel.MEDIUM: 2,
            SeverityLevel.HIGH: 3,
            SeverityLevel.CRITICAL: 4,
        }[level]

    def _require_project(self, project_id: str) -> _ManagedProjectRecord:
        record = self._projects.get(project_id)
        if record is None:
            raise MaintenanceNotFoundError(f"Managed project '{project_id}' not found.")
        return record

    @staticmethod
    def _require_task(record: _ManagedProjectRecord, task_id: str) -> MaintenanceTask:
        task = record.tasks.get(task_id)
        if task is None:
            raise MaintenanceNotFoundError(
                f"Maintenance task '{task_id}' not found for project '{record.policy.project_id}'."
            )
        return task

    @staticmethod
    def _require_owner(
        record: _ManagedProjectRecord, actor_id: str, *, action: str
    ) -> None:
        if actor_id != record.policy.owner_id:
            raise MaintenancePermissionError(
                f"Actor '{actor_id}' is not the owner of project '{record.policy.project_id}' "
                f"and cannot {action}."
            )
