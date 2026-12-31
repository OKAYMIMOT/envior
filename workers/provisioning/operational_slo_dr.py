"""P9-07 Operational SLOs, Backup, Restore Drills, Incident/Postmortem, and Capacity Planning.

Reuses ``workers.provisioning.ops_readiness`` (``backup_sqlite_db`` and
``restore_and_verify_sqlite_db``) for hash-verified SQLite backup and integrity-checked
restore operations rather than duplicating persistence primitives.
"""

from __future__ import annotations

import math
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from packages.common_models.operational_slo_dr import (
    L3_VERIFIED_CAPABILITIES,
    AlertSeverity,
    AlertState,
    BackupRecord,
    BackupSchedule,
    CapacityObservationCreate,
    CapacityPlanProjection,
    DisasterRecoveryRunbook,
    IncidentCreateRequest,
    IncidentPostmortem,
    IncidentRecord,
    IncidentSeverity,
    IncidentStatus,
    IncidentTimelineEvent,
    IncidentTimelineEventCreate,
    OperationalAlert,
    OperationalDashboardSnapshot,
    PostmortemCreateRequest,
    RestoreDrillRecord,
    RestoreDrillRequest,
    RetentionEnforcementResult,
    RunbookScenario,
    RunbookStep,
    SloDefinition,
    SloEvaluation,
    SloSampleCreate,
    SloStatus,
)
from workers.provisioning.ops_readiness import (
    backup_sqlite_db,
    restore_and_verify_sqlite_db,
)


class OperationalSloDrError(Exception):
    """Base error for P9-07 operational SLO / DR operations."""


class ResourceNotFoundError(OperationalSloDrError):
    """Raised when an SLO, schedule, backup, alert, incident, or scenario is not found."""


def _percentile(sorted_values: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile on a non-empty sorted list."""
    if not sorted_values:
        raise ValueError("Cannot compute percentile of empty sequence")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return float(sorted_values[low])
    weight = rank - low
    return float(sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight)


def _default_slos() -> list[SloDefinition]:
    """Default SLO definitions for ENVIOR's critical platform workflows."""
    return [
        SloDefinition(
            workflow_id="control_plane_api",
            name="Control Plane API Availability & Latency",
            availability_target_pct=99.5,
            latency_p95_target_ms=250.0,
            latency_p99_target_ms=600.0,
            window_minutes=60,
            critical=True,
        ),
        SloDefinition(
            workflow_id="job_execution",
            name="Async Job Execution Pipeline",
            availability_target_pct=99.0,
            latency_p95_target_ms=5000.0,
            latency_p99_target_ms=15000.0,
            window_minutes=60,
            critical=True,
        ),
        SloDefinition(
            workflow_id="repository_ingestion",
            name="Repository Ingestion & Software DNA Extraction",
            availability_target_pct=99.0,
            latency_p95_target_ms=8000.0,
            latency_p99_target_ms=20000.0,
            window_minutes=60,
            critical=True,
        ),
        SloDefinition(
            workflow_id="composition_pipeline",
            name="Foundry Composition & Verification Pipeline",
            availability_target_pct=98.5,
            latency_p95_target_ms=12000.0,
            latency_p99_target_ms=30000.0,
            window_minutes=60,
            critical=True,
        ),
        SloDefinition(
            workflow_id="backup_restore",
            name="Backup & Restore Verification Workflow",
            availability_target_pct=99.9,
            latency_p95_target_ms=3000.0,
            latency_p99_target_ms=10000.0,
            window_minutes=1440,
            critical=True,
        ),
    ]


def _default_runbook() -> DisasterRecoveryRunbook:
    """Canonical structured disaster recovery runbook for ENVIOR."""
    return DisasterRecoveryRunbook(
        version="1.0.0",
        doc_path="docs/operations/DISASTER_RECOVERY_RUNBOOK.md",
        scenarios=[
            RunbookScenario(
                scenario_id="database_corruption",
                title="Primary SQLite / PostgreSQL Catalog or Memory Database Corruption",
                severity=IncidentSeverity.SEV1,
                rto_target_seconds=300.0,
                rpo_target_seconds=3600.0,
                trigger_signals=[
                    "PRAGMA integrity_check failure",
                    "Restore drill checksum mismatch",
                    "Control plane DB read/write 5xx spike",
                ],
                steps=[
                    RunbookStep(
                        order=1,
                        action="Freeze write traffic and place control-plane workers in maintenance mode.",
                        verification="Confirm zero active write jobs via GET /api/v1/jobs?status=RUNNING.",
                        owner_role="platform-ops",
                    ),
                    RunbookStep(
                        order=2,
                        action="Identify latest hash-verified backup via GET /api/v1/ops/slo-dr/backups.",
                        verification="Verify backup SHA-256 checksum and timestamp meet RPO target.",
                        owner_role="platform-ops",
                    ),
                    RunbookStep(
                        order=3,
                        action="Execute restore_and_verify_sqlite_db into staging target and run restore drill.",
                        verification="Confirm integrity_ok=true, checksum_verified=true, and required tables present.",
                        owner_role="platform-ops",
                    ),
                    RunbookStep(
                        order=4,
                        action="Swap verified restored database into active path and resume traffic.",
                        verification="Confirm /health returns 200 OK and SLO samples return to healthy.",
                        owner_role="platform-ops",
                    ),
                ],
                escalation_contacts=["oncall-platform-ops", "security-lead"],
            ),
            RunbookScenario(
                scenario_id="control_plane_outage",
                title="Control Plane API Service Unavailability",
                severity=IncidentSeverity.SEV1,
                rto_target_seconds=300.0,
                rpo_target_seconds=300.0,
                trigger_signals=[
                    "control_plane_api SLO availability breach",
                    "/health probe consecutive failures",
                    "ECS task circuit breaker rollback",
                ],
                steps=[
                    RunbookStep(
                        order=1,
                        action="Inspect ECS service events, ALB target health, and recent deployment digests.",
                        verification="Identify failing task definition revision and error logs.",
                        owner_role="platform-ops",
                    ),
                    RunbookStep(
                        order=2,
                        action="Roll back ECS service to last known healthy immutable image digest.",
                        verification="Confirm ALB healthy target count meets desired count.",
                        owner_role="platform-ops",
                    ),
                    RunbookStep(
                        order=3,
                        action="Verify /health and /api/v1/telemetry/dashboard respond within latency SLO.",
                        verification="p95 latency < 250ms and 0% 5xx error rate over 5-minute window.",
                        owner_role="platform-ops",
                    ),
                ],
                escalation_contacts=["oncall-platform-ops", "release-manager"],
            ),
            RunbookScenario(
                scenario_id="worker_queue_stall",
                title="Worker Execution Queue Stall or Sandbox Exhaustion",
                severity=IncidentSeverity.SEV2,
                rto_target_seconds=600.0,
                rpo_target_seconds=900.0,
                trigger_signals=[
                    "job_execution SLO latency p99 breach",
                    "SQS visible message age above threshold",
                    "Disposable workspace disk saturation",
                ],
                steps=[
                    RunbookStep(
                        order=1,
                        action="Run cleanup_expired_workspaces to reclaim stale sandbox directories.",
                        verification="Confirm disk utilization drops below 75%.",
                        owner_role="platform-ops",
                    ),
                    RunbookStep(
                        order=2,
                        action="Recycle unhealthy worker tasks and verify container runtime availability.",
                        verification="Confirm queued jobs transition from QUEUED to RUNNING/SUCCEEDED.",
                        owner_role="platform-ops",
                    ),
                ],
                escalation_contacts=["oncall-platform-ops"],
            ),
            RunbookScenario(
                scenario_id="credential_compromise",
                title="API Token, Signing Secret, or Provider Credential Compromise",
                severity=IncidentSeverity.SEV1,
                rto_target_seconds=600.0,
                rpo_target_seconds=0.0,
                trigger_signals=[
                    "Unauthorized API access audit alert",
                    "Secret scanner detection in logs or artifacts",
                ],
                steps=[
                    RunbookStep(
                        order=1,
                        action="Revoke compromised credentials in AWS Secrets Manager and rotate ENVIOR_API_TOKEN / ENVIOR_JWT_SECRET.",
                        verification="Confirm old tokens return HTTP 401 Unauthorized.",
                        owner_role="security-lead",
                    ),
                    RunbookStep(
                        order=2,
                        action="Audit access logs and open a SEV1 incident timeline.",
                        verification="All affected resources enumerated and incident postmortem scheduled.",
                        owner_role="security-lead",
                    ),
                ],
                escalation_contacts=["security-lead", "oncall-platform-ops"],
            ),
            RunbookScenario(
                scenario_id="region_failover",
                title="Primary Cloud Region Outage & Cross-Region Recovery",
                severity=IncidentSeverity.SEV1,
                rto_target_seconds=1800.0,
                rpo_target_seconds=3600.0,
                trigger_signals=[
                    "Multi-AZ AWS regional outage affecting ALB/ECS/RDS",
                ],
                steps=[
                    RunbookStep(
                        order=1,
                        action="Provision standby Terraform stack in secondary region using S3 remote state and latest verified DB backup.",
                        verification="Standby control plane /health returns 200 OK.",
                        owner_role="platform-ops",
                    ),
                    RunbookStep(
                        order=2,
                        action="Run restore drill against replicated backup and validate schema/data integrity.",
                        verification="RestoreDrillRecord reports passed=true and integrity_ok=true.",
                        owner_role="platform-ops",
                    ),
                    RunbookStep(
                        order=3,
                        action="Cut over DNS and monitor availability/latency SLOs.",
                        verification="All critical workflow SLOs report healthy.",
                        owner_role="platform-ops",
                    ),
                ],
                escalation_contacts=[
                    "oncall-platform-ops",
                    "security-lead",
                    "engineering-director",
                ],
            ),
        ],
    )


class OperationalSloDrManager:
    """Authoritative manager for P9-07 Operational SLOs, Backups, Restore Drills, Incidents, and Capacity."""

    def __init__(self, *, load_defaults: bool = True) -> None:
        self._slos: dict[str, SloDefinition] = {}
        self._samples: dict[str, list[SloSampleCreate]] = {}
        self._alerts: dict[str, OperationalAlert] = {}
        self._schedules: dict[str, BackupSchedule] = {}
        self._backups: dict[str, BackupRecord] = {}
        self._drills: list[RestoreDrillRecord] = []
        self._incidents: dict[str, IncidentRecord] = {}
        self._capacity_observations: dict[str, list[CapacityObservationCreate]] = {}
        self._runbook: DisasterRecoveryRunbook = _default_runbook()

        if load_defaults:
            for slo in _default_slos():
                self.register_slo(slo)

    # ------------------------------------------------------------------
    # 1. Availability & Latency SLOs + Alerting
    # ------------------------------------------------------------------

    def register_slo(self, slo: SloDefinition) -> SloDefinition:
        """Register or update an SLO definition for a platform workflow."""
        self._slos[slo.workflow_id] = slo
        self._samples.setdefault(slo.workflow_id, [])
        return slo

    def list_slos(self) -> list[SloDefinition]:
        """Return all registered SLO definitions."""
        return list(self._slos.values())

    def record_slo_sample(self, sample: SloSampleCreate) -> SloEvaluation:
        """Record a real workflow execution sample and re-evaluate SLO + alerts."""
        if sample.workflow_id not in self._slos:
            raise ResourceNotFoundError(f"Unknown SLO workflow_id: {sample.workflow_id}")
        self._samples.setdefault(sample.workflow_id, []).append(sample)
        evaluation = self.evaluate_slo(sample.workflow_id)
        self._evaluate_slo_alert(evaluation)
        return evaluation

    def evaluate_slo(self, workflow_id: str, *, now: datetime | None = None) -> SloEvaluation:
        """Evaluate an SLO strictly from recorded samples within its sliding window."""
        slo = self._slos.get(workflow_id)
        if slo is None:
            raise ResourceNotFoundError(f"Unknown SLO workflow_id: {workflow_id}")

        ref_now = now or datetime.now(UTC)
        cutoff = ref_now - timedelta(minutes=slo.window_minutes)
        window_samples = [s for s in self._samples.get(workflow_id, []) if s.recorded_at >= cutoff]
        total = len(window_samples)
        if total == 0:
            return SloEvaluation(
                workflow_id=slo.workflow_id,
                name=slo.name,
                critical=slo.critical,
                status=SloStatus.INSUFFICIENT_DATA,
                sample_count=0,
                success_count=0,
                error_count=0,
                availability_target_pct=slo.availability_target_pct,
                latency_p95_target_ms=slo.latency_p95_target_ms,
                latency_p99_target_ms=slo.latency_p99_target_ms,
                evaluated_at=ref_now,
            )

        successes = sum(1 for s in window_samples if s.success)
        errors = total - successes
        availability_pct = round((successes / total) * 100.0, 4)

        latencies = sorted(s.latency_ms for s in window_samples)
        p50 = round(_percentile(latencies, 50.0), 3)
        p95 = round(_percentile(latencies, 95.0), 3)
        p99 = round(_percentile(latencies, 99.0), 3)

        allowed_error_rate = max(1e-9, (100.0 - slo.availability_target_pct) / 100.0)
        actual_error_rate = errors / total
        burn_rate = round(actual_error_rate / allowed_error_rate, 3)
        budget_remaining_pct = round(max(0.0, (1.0 - burn_rate) * 100.0), 2)

        breach_reasons: list[str] = []
        if availability_pct < slo.availability_target_pct:
            breach_reasons.append(
                f"availability {availability_pct:.2f}% < target {slo.availability_target_pct:.2f}%"
            )
        if p95 > slo.latency_p95_target_ms:
            breach_reasons.append(
                f"p95 latency {p95:.1f}ms > target {slo.latency_p95_target_ms:.1f}ms"
            )
        if p99 > slo.latency_p99_target_ms:
            breach_reasons.append(
                f"p99 latency {p99:.1f}ms > target {slo.latency_p99_target_ms:.1f}ms"
            )

        if breach_reasons:
            status = SloStatus.BREACHED
        elif budget_remaining_pct <= 25.0 or p95 >= slo.latency_p95_target_ms * 0.9:
            status = SloStatus.AT_RISK
        else:
            status = SloStatus.HEALTHY

        return SloEvaluation(
            workflow_id=slo.workflow_id,
            name=slo.name,
            critical=slo.critical,
            status=status,
            sample_count=total,
            success_count=successes,
            error_count=errors,
            availability_target_pct=slo.availability_target_pct,
            measured_availability_pct=availability_pct,
            latency_p95_target_ms=slo.latency_p95_target_ms,
            latency_p99_target_ms=slo.latency_p99_target_ms,
            measured_p50_ms=p50,
            measured_p95_ms=p95,
            measured_p99_ms=p99,
            error_budget_remaining_pct=budget_remaining_pct,
            burn_rate=burn_rate,
            breach_reasons=breach_reasons,
            evaluated_at=ref_now,
        )

    def evaluate_all_slos(self, *, now: datetime | None = None) -> list[SloEvaluation]:
        """Evaluate every registered SLO."""
        return [self.evaluate_slo(wf_id, now=now) for wf_id in self._slos]

    def _emit_alert(
        self,
        *,
        source: str,
        workflow_id: str | None,
        severity: AlertSeverity,
        title: str,
        detail: str,
    ) -> OperationalAlert:
        # Deduplicate active alert for same source + workflow_id + title
        for existing in self._alerts.values():
            if (
                existing.state != AlertState.RESOLVED
                and existing.source == source
                and existing.workflow_id == workflow_id
                and existing.title == title
            ):
                existing.detail = detail
                existing.severity = severity
                return existing

        alert = OperationalAlert(
            alert_id=f"alrt-{uuid.uuid4().hex[:10]}",
            source=source,
            workflow_id=workflow_id,
            severity=severity,
            state=AlertState.FIRING,
            title=title,
            detail=detail,
        )
        self._alerts[alert.alert_id] = alert
        return alert

    def _evaluate_slo_alert(self, evaluation: SloEvaluation) -> OperationalAlert | None:
        if evaluation.status == SloStatus.BREACHED:
            severity = AlertSeverity.CRITICAL if evaluation.critical else AlertSeverity.WARNING
            return self._emit_alert(
                source="slo_monitor",
                workflow_id=evaluation.workflow_id,
                severity=severity,
                title=f"SLO breached: {evaluation.workflow_id}",
                detail="; ".join(evaluation.breach_reasons),
            )
        if evaluation.status == SloStatus.AT_RISK:
            return self._emit_alert(
                source="slo_monitor",
                workflow_id=evaluation.workflow_id,
                severity=AlertSeverity.WARNING,
                title=f"SLO at risk: {evaluation.workflow_id}",
                detail=(
                    f"Error budget remaining {evaluation.error_budget_remaining_pct}% "
                    f"(burn_rate={evaluation.burn_rate})"
                ),
            )
        return None

    def list_alerts(self, *, active_only: bool = False) -> list[OperationalAlert]:
        """List operational alerts, optionally filtered to unresolved alerts."""
        alerts = list(self._alerts.values())
        if active_only:
            return [a for a in alerts if a.state != AlertState.RESOLVED]
        return alerts

    def acknowledge_alert(self, alert_id: str, actor_id: str) -> OperationalAlert:
        """Mark an active alert as acknowledged by an operator."""
        alert = self._alerts.get(alert_id)
        if alert is None:
            raise ResourceNotFoundError(f"Alert not found: {alert_id}")
        alert.state = AlertState.ACKNOWLEDGED
        alert.acknowledged_by = actor_id
        alert.acknowledged_at = datetime.now(UTC)
        return alert

    def resolve_alert(self, alert_id: str) -> OperationalAlert:
        """Mark an alert as resolved."""
        alert = self._alerts.get(alert_id)
        if alert is None:
            raise ResourceNotFoundError(f"Alert not found: {alert_id}")
        alert.state = AlertState.RESOLVED
        alert.resolved_at = datetime.now(UTC)
        return alert

    # ------------------------------------------------------------------
    # 2. Backup Schedule, Execution & Retention (Reusing ops_readiness)
    # ------------------------------------------------------------------

    def register_backup_schedule(self, schedule: BackupSchedule) -> BackupSchedule:
        """Register or update a backup schedule with retention and RPO/RTO targets."""
        self._schedules[schedule.schedule_id] = schedule
        return schedule

    def list_backup_schedules(self) -> list[BackupSchedule]:
        """Return all registered backup schedules."""
        return list(self._schedules.values())

    def execute_backup(
        self, schedule_id: str, *, created_at: datetime | None = None
    ) -> BackupRecord:
        """Execute a real hash-verified SQLite backup reusing ops_readiness.backup_sqlite_db."""
        schedule = self._schedules.get(schedule_id)
        if schedule is None:
            raise ResourceNotFoundError(f"Backup schedule not found: {schedule_id}")

        ts = created_at or datetime.now(UTC)
        backup_id = f"bkp-{uuid.uuid4().hex[:10]}"
        filename = f"{schedule.target_name}_{ts.strftime('%Y%m%dT%H%M%SZ')}_{backup_id}.sqlite3"
        dest_path = Path(schedule.backup_dir) / filename

        start = time.perf_counter()
        try:
            result = backup_sqlite_db(Path(schedule.source_db_path), dest_path)
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            if "backup_restore" in self._slos:
                self.record_slo_sample(
                    SloSampleCreate(
                        workflow_id="backup_restore",
                        success=False,
                        latency_ms=elapsed_ms,
                        error_code=type(exc).__name__,
                    )
                )
            self._emit_alert(
                source="backup_scheduler",
                workflow_id="backup_restore",
                severity=AlertSeverity.CRITICAL,
                title=f"Backup failed: {schedule.schedule_id}",
                detail=str(exc),
            )
            raise

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        if "backup_restore" in self._slos:
            self.record_slo_sample(
                SloSampleCreate(
                    workflow_id="backup_restore",
                    success=True,
                    latency_ms=elapsed_ms,
                )
            )

        record = BackupRecord(
            backup_id=backup_id,
            schedule_id=schedule.schedule_id,
            target_name=schedule.target_name,
            source_path=result["source"],
            backup_path=result["backup"],
            sha256=result["sha256"],
            size_bytes=result["size_bytes"],
            created_at=ts,
        )
        self._backups[record.backup_id] = record
        return record

    def list_backups(
        self, *, schedule_id: str | None = None, include_pruned: bool = False
    ) -> list[BackupRecord]:
        """List recorded backups sorted newest first."""
        items = list(self._backups.values())
        if schedule_id is not None:
            items = [b for b in items if b.schedule_id == schedule_id]
        if not include_pruned:
            items = [b for b in items if not b.pruned]
        return sorted(items, key=lambda b: b.created_at, reverse=True)

    def enforce_retention(
        self, schedule_id: str, *, now: datetime | None = None
    ) -> RetentionEnforcementResult:
        """Prune backups exceeding retention_count or retention_days (keeping at least 1 newest)."""
        schedule = self._schedules.get(schedule_id)
        if schedule is None:
            raise ResourceNotFoundError(f"Backup schedule not found: {schedule_id}")

        ref_now = now or datetime.now(UTC)
        max_age_cutoff = ref_now - timedelta(days=schedule.retention_days)
        active = self.list_backups(schedule_id=schedule_id, include_pruned=False)

        retained: list[str] = []
        pruned: list[str] = []

        for idx, backup in enumerate(active):
            within_count = idx < schedule.retention_count
            within_age = backup.created_at >= max_age_cutoff
            # Always keep the single most recent backup even if aged, to avoid total loss
            if idx == 0 or (within_count and within_age):
                retained.append(backup.backup_id)
            else:
                path = Path(backup.backup_path)
                if path.is_file():
                    path.unlink()
                backup.pruned = True
                pruned.append(backup.backup_id)

        return RetentionEnforcementResult(
            schedule_id=schedule_id,
            retained_backup_ids=retained,
            pruned_backup_ids=pruned,
            enforced_at=ref_now,
        )

    def check_backup_freshness(self, *, now: datetime | None = None) -> list[OperationalAlert]:
        """Emit alerts for any enabled backup schedule whose latest backup violates RPO."""
        ref_now = now or datetime.now(UTC)
        emitted: list[OperationalAlert] = []
        for schedule in self._schedules.values():
            if not schedule.enabled:
                continue
            backups = self.list_backups(schedule_id=schedule.schedule_id, include_pruned=False)
            if not backups:
                emitted.append(
                    self._emit_alert(
                        source="backup_freshness",
                        workflow_id="backup_restore",
                        severity=AlertSeverity.CRITICAL,
                        title=f"No backup available: {schedule.schedule_id}",
                        detail=f"Schedule '{schedule.schedule_id}' has zero active backups.",
                    )
                )
                continue
            age_seconds = max(0.0, (ref_now - backups[0].created_at).total_seconds())
            if age_seconds > schedule.rpo_target_seconds:
                emitted.append(
                    self._emit_alert(
                        source="backup_freshness",
                        workflow_id="backup_restore",
                        severity=AlertSeverity.CRITICAL,
                        title=f"Backup RPO exceeded: {schedule.schedule_id}",
                        detail=(
                            f"Latest backup age {age_seconds:.1f}s exceeds RPO target "
                            f"{schedule.rpo_target_seconds:.1f}s."
                        ),
                    )
                )
        return emitted

    # ------------------------------------------------------------------
    # 3. Restore Drills (Reusing ops_readiness.restore_and_verify_sqlite_db)
    # ------------------------------------------------------------------

    def run_restore_drill(
        self, request: RestoreDrillRequest, *, now: datetime | None = None
    ) -> RestoreDrillRecord:
        """Execute a measurable restore drill verifying checksum, integrity, tables, RTO, and RPO."""
        backup = self._backups.get(request.backup_id)
        if backup is None:
            raise ResourceNotFoundError(f"Backup not found: {request.backup_id}")
        schedule = self._schedules.get(backup.schedule_id)
        target_rto = schedule.rto_target_seconds if schedule else 300.0
        target_rpo = schedule.rpo_target_seconds if schedule else 3600.0

        ref_now = now or datetime.now(UTC)
        measured_rpo = round(max(0.0, (ref_now - backup.created_at).total_seconds()), 4)
        drill_id = f"drl-{uuid.uuid4().hex[:10]}"

        start = time.perf_counter()
        checksum_verified = False
        integrity_ok = False
        missing_tables: list[str] = []
        failure_reason: str | None = None

        try:
            restore_result = restore_and_verify_sqlite_db(
                Path(backup.backup_path),
                Path(request.target_restore_path),
                expected_sha256=backup.sha256,
            )
            checksum_verified = True
            integrity_ok = bool(restore_result.get("integrity_ok", False))

            if request.expected_tables:
                with closing(sqlite3.connect(str(request.target_restore_path))) as conn:
                    rows = conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                    present = {row[0] for row in rows}
                missing_tables = [t for t in request.expected_tables if t not in present]
                if missing_tables:
                    failure_reason = f"Missing expected tables: {', '.join(missing_tables)}"
        except Exception as exc:
            failure_reason = str(exc)

        measured_rto = round(time.perf_counter() - start, 6)
        rto_met = measured_rto <= target_rto
        rpo_met = measured_rpo <= target_rpo

        passed = (
            checksum_verified
            and integrity_ok
            and not missing_tables
            and failure_reason is None
            and rto_met
            and rpo_met
        )
        if not passed and failure_reason is None:
            reasons: list[str] = []
            if not rto_met:
                reasons.append(f"RTO {measured_rto:.3f}s > target {target_rto:.1f}s")
            if not rpo_met:
                reasons.append(f"RPO {measured_rpo:.1f}s > target {target_rpo:.1f}s")
            failure_reason = "; ".join(reasons) or "Restore drill verification failed"

        record = RestoreDrillRecord(
            drill_id=drill_id,
            backup_id=backup.backup_id,
            schedule_id=backup.schedule_id,
            operator_id=request.operator_id,
            restored_path=request.target_restore_path,
            passed=passed,
            integrity_ok=integrity_ok,
            checksum_verified=checksum_verified,
            missing_tables=missing_tables,
            measured_rto_seconds=measured_rto,
            target_rto_seconds=target_rto,
            rto_met=rto_met,
            measured_rpo_seconds=measured_rpo,
            target_rpo_seconds=target_rpo,
            rpo_met=rpo_met,
            failure_reason=failure_reason,
            executed_at=ref_now,
        )
        self._drills.append(record)

        if "backup_restore" in self._slos:
            self.record_slo_sample(
                SloSampleCreate(
                    workflow_id="backup_restore",
                    success=passed,
                    latency_ms=measured_rto * 1000.0,
                    error_code=None if passed else "RESTORE_DRILL_FAILED",
                )
            )
        if not passed:
            self._emit_alert(
                source="restore_drill",
                workflow_id="backup_restore",
                severity=AlertSeverity.CRITICAL,
                title=f"Restore drill failed: {backup.schedule_id}",
                detail=failure_reason or "Unknown restore drill failure",
            )
        return record

    def list_restore_drills(self) -> list[RestoreDrillRecord]:
        """List all executed restore drills newest first."""
        return sorted(self._drills, key=lambda d: d.executed_at, reverse=True)

    # ------------------------------------------------------------------
    # 4. Disaster Recovery Runbook
    # ------------------------------------------------------------------

    def get_runbook(self) -> DisasterRecoveryRunbook:
        """Return the structured disaster recovery runbook."""
        return self._runbook

    def get_runbook_scenario(self, scenario_id: str) -> RunbookScenario:
        """Return a specific DR scenario by ID."""
        for scenario in self._runbook.scenarios:
            if scenario.scenario_id == scenario_id:
                return scenario
        raise ResourceNotFoundError(f"DR runbook scenario not found: {scenario_id}")

    # ------------------------------------------------------------------
    # 5. Incident Timeline & Postmortem
    # ------------------------------------------------------------------

    def create_incident(self, request: IncidentCreateRequest) -> IncidentRecord:
        """Open a new incident with an initial detection timeline entry."""
        incident_id = f"inc-{uuid.uuid4().hex[:10]}"
        initial_event = IncidentTimelineEvent(
            event_id=f"evt-{uuid.uuid4().hex[:8]}",
            event_type="detected",
            actor_id=request.detected_by,
            message=request.summary,
            occurred_at=request.detected_at,
        )
        incident = IncidentRecord(
            incident_id=incident_id,
            title=request.title,
            severity=request.severity,
            status=IncidentStatus.OPEN,
            affected_workflows=list(request.affected_workflows),
            detected_by=request.detected_by,
            summary=request.summary,
            detected_at=request.detected_at,
            timeline=[initial_event],
        )
        self._incidents[incident_id] = incident
        return incident

    def append_incident_event(
        self, incident_id: str, request: IncidentTimelineEventCreate
    ) -> IncidentRecord:
        """Append a timestamped event to an incident timeline and update status/MTTR."""
        incident = self._incidents.get(incident_id)
        if incident is None:
            raise ResourceNotFoundError(f"Incident not found: {incident_id}")

        event = IncidentTimelineEvent(
            event_id=f"evt-{uuid.uuid4().hex[:8]}",
            event_type=request.event_type,
            actor_id=request.actor_id,
            message=request.message,
            occurred_at=request.occurred_at,
        )
        incident.timeline.append(event)
        incident.timeline.sort(key=lambda e: e.occurred_at)

        if request.new_status is not None:
            incident.status = request.new_status
            if request.new_status == IncidentStatus.MITIGATED and incident.mitigated_at is None:
                incident.mitigated_at = request.occurred_at
            elif request.new_status == IncidentStatus.RESOLVED:
                incident.resolved_at = request.occurred_at
                incident.mttr_seconds = round(
                    max(0.0, (request.occurred_at - incident.detected_at).total_seconds()), 3
                )
        return incident

    def create_postmortem(
        self, incident_id: str, request: PostmortemCreateRequest
    ) -> IncidentPostmortem:
        """Attach a blameless postmortem with root cause and action items to an incident."""
        incident = self._incidents.get(incident_id)
        if incident is None:
            raise ResourceNotFoundError(f"Incident not found: {incident_id}")

        postmortem = IncidentPostmortem(
            postmortem_id=f"pm-{uuid.uuid4().hex[:10]}",
            incident_id=incident_id,
            author_id=request.author_id,
            root_cause=request.root_cause,
            customer_impact=request.customer_impact,
            contributing_factors=list(request.contributing_factors),
            what_went_well=list(request.what_went_well),
            action_items=list(request.action_items),
            mttr_seconds=incident.mttr_seconds,
        )
        incident.postmortem = postmortem
        return postmortem

    def get_incident(self, incident_id: str) -> IncidentRecord:
        """Retrieve a single incident with its full timeline and postmortem."""
        incident = self._incidents.get(incident_id)
        if incident is None:
            raise ResourceNotFoundError(f"Incident not found: {incident_id}")
        return incident

    def list_incidents(self, *, open_only: bool = False) -> list[IncidentRecord]:
        """List incidents newest first."""
        items = list(self._incidents.values())
        if open_only:
            items = [i for i in items if i.status != IncidentStatus.RESOLVED]
        return sorted(items, key=lambda i: i.detected_at, reverse=True)

    # ------------------------------------------------------------------
    # 6. Capacity & Cost Planning
    # ------------------------------------------------------------------

    def record_capacity_observation(
        self, observation: CapacityObservationCreate, *, horizon_months: int = 6
    ) -> CapacityPlanProjection:
        """Record resource utilization/cost telemetry and compute deterministic forecast."""
        self._capacity_observations.setdefault(observation.service_name, []).append(observation)
        projection = self.project_capacity(observation.service_name, horizon_months=horizon_months)
        if projection.headroom_status == "critical":
            self._emit_alert(
                source="capacity_planner",
                workflow_id=None,
                severity=AlertSeverity.CRITICAL,
                title=f"Capacity critical: {observation.service_name}",
                detail="; ".join(projection.recommendations),
            )
        elif projection.headroom_status == "warning":
            self._emit_alert(
                source="capacity_planner",
                workflow_id=None,
                severity=AlertSeverity.WARNING,
                title=f"Capacity warning: {observation.service_name}",
                detail="; ".join(projection.recommendations),
            )
        return projection

    def project_capacity(
        self, service_name: str, *, horizon_months: int = 6
    ) -> CapacityPlanProjection:
        """Project storage saturation and monthly cost over a planning horizon."""
        history = self._capacity_observations.get(service_name)
        if not history:
            raise ResourceNotFoundError(f"No capacity observations for service: {service_name}")

        latest = history[-1]
        growth = latest.monthly_growth_rate_pct / 100.0
        total_storage_used = latest.storage_used_gb + latest.backup_storage_gb
        current_storage_pct = round((total_storage_used / latest.storage_capacity_gb) * 100.0, 2)
        budget_util_pct = round((latest.monthly_cost_usd / latest.monthly_budget_usd) * 100.0, 2)

        multiplier = (1.0 + growth) ** horizon_months
        projected_storage_gb = round(total_storage_used * multiplier, 3)
        projected_storage_pct = round(
            (projected_storage_gb / latest.storage_capacity_gb) * 100.0, 2
        )
        projected_cost = round(latest.monthly_cost_usd * multiplier, 2)

        months_to_storage_sat: float | None = None
        if total_storage_used >= latest.storage_capacity_gb:
            months_to_storage_sat = 0.0
        elif growth > 0.0 and total_storage_used > 0.0:
            months_to_storage_sat = round(
                math.log(latest.storage_capacity_gb / total_storage_used) / math.log(1.0 + growth),
                2,
            )

        months_to_budget: float | None = None
        if latest.monthly_cost_usd >= latest.monthly_budget_usd:
            months_to_budget = 0.0
        elif growth > 0.0 and latest.monthly_cost_usd > 0.0:
            months_to_budget = round(
                math.log(latest.monthly_budget_usd / latest.monthly_cost_usd)
                / math.log(1.0 + growth),
                2,
            )

        recommendations: list[str] = []
        if latest.cpu_utilization_pct >= 85.0 or latest.memory_utilization_pct >= 85.0:
            recommendations.append("Scale compute capacity (CPU/memory utilization >= 85%).")
        if current_storage_pct >= 85.0 or projected_storage_pct >= 90.0:
            recommendations.append(
                f"Expand storage or tighten backup retention (projected {projected_storage_pct}% in {horizon_months}m)."
            )
        if budget_util_pct >= 90.0 or projected_cost > latest.monthly_budget_usd:
            recommendations.append(
                f"Review cost controls (projected ${projected_cost:.2f}/mo vs ${latest.monthly_budget_usd:.2f} budget)."
            )

        if (
            latest.cpu_utilization_pct >= 90.0
            or latest.memory_utilization_pct >= 90.0
            or current_storage_pct >= 90.0
            or budget_util_pct >= 100.0
        ):
            headroom = "critical"
        elif recommendations:
            headroom = "warning"
        else:
            headroom = "healthy"

        return CapacityPlanProjection(
            service_name=service_name,
            horizon_months=horizon_months,
            current_cpu_pct=latest.cpu_utilization_pct,
            current_memory_pct=latest.memory_utilization_pct,
            current_storage_pct=current_storage_pct,
            current_monthly_cost_usd=latest.monthly_cost_usd,
            monthly_budget_usd=latest.monthly_budget_usd,
            budget_utilization_pct=budget_util_pct,
            projected_storage_gb=projected_storage_gb,
            projected_storage_pct=projected_storage_pct,
            projected_monthly_cost_usd=projected_cost,
            months_until_storage_saturation=months_to_storage_sat,
            months_until_budget_exceeded=months_to_budget,
            headroom_status=headroom,
            recommendations=recommendations,
        )

    # ------------------------------------------------------------------
    # 7. Truthful Operational Dashboard Snapshot
    # ------------------------------------------------------------------

    def get_operational_dashboard(
        self, *, horizon_months: int = 6, now: datetime | None = None
    ) -> OperationalDashboardSnapshot:
        """Assemble a truthful live operational dashboard with zero fabricated data."""
        ref_now = now or datetime.now(UTC)
        slo_evals = self.evaluate_all_slos(now=ref_now)
        active_alerts = self.list_alerts(active_only=True)

        latest_backups: dict[str, BackupRecord] = {}
        for schedule_id in self._schedules:
            schedule_backups = self.list_backups(schedule_id=schedule_id, include_pruned=False)
            if schedule_backups:
                latest_backups[schedule_id] = schedule_backups[0]

        drills = self.list_restore_drills()
        incidents = self.list_incidents(open_only=False)
        open_incidents_count = sum(1 for i in incidents if i.status != IncidentStatus.RESOLVED)

        projections = [
            self.project_capacity(svc, horizon_months=horizon_months)
            for svc in sorted(self._capacity_observations)
        ]

        has_critical = any(a.severity == AlertSeverity.CRITICAL for a in active_alerts) or any(
            e.status == SloStatus.BREACHED and e.critical for e in slo_evals
        )
        has_warning = any(a.severity == AlertSeverity.WARNING for a in active_alerts) or any(
            e.status in {SloStatus.AT_RISK, SloStatus.BREACHED} for e in slo_evals
        )
        has_any_samples = any(e.sample_count > 0 for e in slo_evals)

        if has_critical or open_incidents_count > 0:
            overall_status = "degraded"
        elif has_warning:
            overall_status = "warning"
        elif has_any_samples or latest_backups or drills:
            overall_status = "healthy"
        else:
            overall_status = "observing"

        return OperationalDashboardSnapshot(
            generated_at=ref_now,
            fabricated_data=False,
            overall_status=overall_status,
            slo_evaluations=slo_evals,
            active_alerts=active_alerts,
            backup_schedules_count=len(self._schedules),
            total_backups_count=len(self.list_backups(include_pruned=False)),
            latest_backups=latest_backups,
            restore_drills_count=len(drills),
            latest_restore_drill=drills[0] if drills else None,
            open_incidents_count=open_incidents_count,
            incidents=incidents,
            capacity_projections=projections,
            l3_capabilities_reused=sorted(L3_VERIFIED_CAPABILITIES.keys()),
            metadata={
                "runbook_version": self._runbook.version,
                "runbook_scenarios_count": len(self._runbook.scenarios),
            },
        )

    def snapshot_summary(self) -> dict[str, Any]:
        """Return a JSON-serializable summary of the operational dashboard."""
        return self.get_operational_dashboard().model_dump(mode="json")
