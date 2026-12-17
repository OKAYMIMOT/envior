"""Operational Monitoring and Alerting Service (PR QA-36).

Monitors application health, database health, API errors, background tasks,
authentication failures, backups, resource utilization, external integrations,
and application latency. Enforces strict PII sanitization so administrative
alerts never expose sensitive beneficiary information.
"""

from __future__ import annotations

import os
import re
import sqlite3
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.monitoring_models import (
    AlertCreate,
    AlertSeverity,
    AlertStatus,
    ApiErrorCreate,
    ApiErrorRecord,
    AuthFailureCreate,
    AuthFailureRecord,
    BackgroundTaskRecord,
    BackgroundTaskUpdate,
    BackupStatusCreate,
    BackupStatusRecord,
    ComponentHealth,
    HealthStatus,
    IntegrationCheckCreate,
    IntegrationCheckRecord,
    LatencySample,
    LatencySampleCreate,
    LatencySummary,
    MonitorDomain,
    OperationalAlert,
    ResourceMetricsCreate,
    ResourceMetricsRecord,
    SystemHealthReport,
)

# Regex patterns for redacting sensitive beneficiary PII from alert text.
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]?\d{3}[-.\s]?\d{4}(?!\d)"
)
_INLINE_PII_RE = re.compile(
    r"(?i)\b(client_name|beneficiary_name|beneficiary|household_name|full_name|ssn|dob|date_of_birth|address|street)\s*[:=]\s*[^,;\n]+"
)

_SENSITIVE_KEYS = frozenset(
    {
        "client_name",
        "beneficiary_name",
        "beneficiary",
        "household_name",
        "first_name",
        "last_name",
        "full_name",
        "ssn",
        "social_security",
        "dob",
        "date_of_birth",
        "email",
        "phone",
        "phone_number",
        "address",
        "street",
        "street_address",
        "household_members",
        "income",
        "medical_notes",
        "dietary_medical",
        "password",
        "token",
        "secret",
        "authorization",
    }
)


def sanitize_text(value: str) -> str:
    """Redact emails, phone numbers, SSNs, and inline beneficiary PII fields."""
    if not value:
        return value
    cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", value)
    cleaned = _SSN_RE.sub("[REDACTED_SSN]", cleaned)
    cleaned = _PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
    cleaned = _INLINE_PII_RE.sub(lambda m: f"{m.group(1)}=[REDACTED_PII]", cleaned)
    return cleaned


def sanitize_metadata(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively redact sensitive beneficiary keys and PII patterns in dicts."""
    sanitized: dict[str, Any] = {}
    for key, val in data.items():
        lower_key = str(key).lower().strip()
        if lower_key in _SENSITIVE_KEYS or any(
            token in lower_key for token in ("beneficiary", "client_name", "ssn", "password", "secret")
        ):
            sanitized[key] = "[REDACTED_PII]"
        elif isinstance(val, dict):
            sanitized[key] = sanitize_metadata(val)
        elif isinstance(val, list):
            sanitized[key] = [
                sanitize_metadata(item)
                if isinstance(item, dict)
                else (sanitize_text(item) if isinstance(item, str) else item)
                for item in val
            ]
        elif isinstance(val, str):
            sanitized[key] = sanitize_text(val)
        else:
            sanitized[key] = val
    return sanitized


def mask_ip(ip_address: str) -> str:
    """Mask the last octet of an IPv4 address (or suffix of IPv6) for privacy."""
    if "." in ip_address:
        parts = ip_address.split(".")
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.{parts[2]}.xxx"
    if ":" in ip_address:
        parts = ip_address.split(":")
        return ":".join(parts[:3]) + ":xxxx"
    return "masked"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MonitoringService:
    """Central operational monitoring and alerting engine for Harborlight."""

    AUTH_FAILURE_BURST_THRESHOLD = 5
    RESOURCE_WARNING_PCT = 85.0
    RESOURCE_CRITICAL_PCT = 95.0
    LATENCY_WARNING_MS = 1000.0
    LATENCY_CRITICAL_MS = 3000.0

    def __init__(self) -> None:
        self._started_at = time.monotonic()
        self._db_override_status: HealthStatus | None = None
        self._db_override_message: str | None = None
        self._api_errors: list[ApiErrorRecord] = []
        self._background_tasks: dict[str, BackgroundTaskRecord] = {}
        self._auth_failures: list[AuthFailureRecord] = []
        self._backups: list[BackupStatusRecord] = []
        self._resources: list[ResourceMetricsRecord] = []
        self._integrations: dict[str, IntegrationCheckRecord] = {}
        self._latency_samples: list[LatencySample] = []
        self._alerts: dict[str, OperationalAlert] = {}

    def reset(self) -> None:
        """Reset all in-memory monitoring state (used by test fixtures)."""
        self._started_at = time.monotonic()
        self._db_override_status = None
        self._db_override_message = None
        self._api_errors.clear()
        self._background_tasks.clear()
        self._auth_failures.clear()
        self._backups.clear()
        self._resources.clear()
        self._integrations.clear()
        self._latency_samples.clear()
        self._alerts.clear()

    # ------------------------------------------------------------------
    # Administrative Alerts (PII-Sanitized)
    # ------------------------------------------------------------------

    def create_alert(self, payload: AlertCreate) -> OperationalAlert:
        alert_id = f"ALT-{uuid.uuid4().hex[:8].upper()}"
        alert = OperationalAlert(
            alert_id=alert_id,
            domain=payload.domain,
            severity=payload.severity,
            status=AlertStatus.OPEN,
            title=sanitize_text(payload.title),
            message=sanitize_text(payload.message),
            metadata=sanitize_metadata(payload.metadata),
            created_at=_utc_now(),
        )
        self._alerts[alert_id] = alert
        return alert

    def list_alerts(
        self,
        status: AlertStatus | None = None,
        severity: AlertSeverity | None = None,
        domain: MonitorDomain | None = None,
    ) -> list[OperationalAlert]:
        results = list(self._alerts.values())
        if status is not None:
            results = [a for a in results if a.status == status]
        if severity is not None:
            results = [a for a in results if a.severity == severity]
        if domain is not None:
            results = [a for a in results if a.domain == domain]
        results.sort(key=lambda a: a.created_at, reverse=True)
        return results

    def acknowledge_alert(self, alert_id: str, actor: str) -> OperationalAlert:
        if alert_id not in self._alerts:
            raise KeyError(f"Alert not found: {alert_id}")
        alert = self._alerts[alert_id]
        if alert.status == AlertStatus.RESOLVED:
            return alert
        alert.status = AlertStatus.ACKNOWLEDGED
        alert.acknowledged_by = sanitize_text(actor)
        alert.acknowledged_at = _utc_now()
        return alert

    def resolve_alert(
        self, alert_id: str, actor: str, resolution_note: str
    ) -> OperationalAlert:
        if alert_id not in self._alerts:
            raise KeyError(f"Alert not found: {alert_id}")
        alert = self._alerts[alert_id]
        alert.status = AlertStatus.RESOLVED
        alert.resolved_by = sanitize_text(actor)
        alert.resolved_at = _utc_now()
        alert.resolution_note = sanitize_text(resolution_note)
        return alert

    # ------------------------------------------------------------------
    # 1 & 2. Application & Database Health Monitoring
    # ------------------------------------------------------------------

    def set_database_health_override(
        self, status: HealthStatus | None, message: str | None = None
    ) -> None:
        """Allow health probes or tests to report/simulate database degradation."""
        self._db_override_status = status
        self._db_override_message = sanitize_text(message) if message else None
        if status == HealthStatus.CRITICAL:
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.DATABASE,
                    severity=AlertSeverity.CRITICAL,
                    title="Database health check failed",
                    message=self._db_override_message
                    or "Primary database is unreachable.",
                    metadata={"status": status.value},
                )
            )
        elif status == HealthStatus.DEGRADED:
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.DATABASE,
                    severity=AlertSeverity.WARNING,
                    title="Database health degraded",
                    message=self._db_override_message
                    or "Database experiencing elevated latency or lock contention.",
                    metadata={"status": status.value},
                )
            )

    def check_database_health(self) -> ComponentHealth:
        now = _utc_now()
        if self._db_override_status is not None:
            return ComponentHealth(
                domain=MonitorDomain.DATABASE,
                status=self._db_override_status,
                message=self._db_override_message or f"Database status: {self._db_override_status.value}",
                checked_at=now,
                metrics={"probe": "override"},
            )

        # Perform a real lightweight SQLite + storage probe.
        start = time.perf_counter()
        try:
            conn = sqlite3.connect(":memory:", timeout=2.0)
            try:
                cur = conn.execute("SELECT 1")
                val = cur.fetchone()
                assert val == (1,)
            finally:
                conn.close()
            probe_ms = round((time.perf_counter() - start) * 1000.0, 2)
            writable = os.access(tempfile.gettempdir(), os.W_OK)
            if not writable:
                return ComponentHealth(
                    domain=MonitorDomain.DATABASE,
                    status=HealthStatus.DEGRADED,
                    message="SQLite engine healthy, but temporary storage is not writable.",
                    checked_at=now,
                    metrics={"probe_ms": probe_ms, "storage_writable": False},
                )
            return ComponentHealth(
                domain=MonitorDomain.DATABASE,
                status=HealthStatus.HEALTHY,
                message="Database engine and local storage probe succeeded.",
                checked_at=now,
                metrics={"probe_ms": probe_ms, "storage_writable": True},
            )
        except Exception as exc:
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.DATABASE,
                    severity=AlertSeverity.CRITICAL,
                    title="Database probe error",
                    message=f"Database health probe failed: {exc}",
                    metadata={"error_type": type(exc).__name__},
                )
            )
            return ComponentHealth(
                domain=MonitorDomain.DATABASE,
                status=HealthStatus.CRITICAL,
                message=f"Database probe failed: {type(exc).__name__}",
                checked_at=now,
                metrics={"storage_writable": False},
            )

    # ------------------------------------------------------------------
    # 3. API Error Monitoring
    # ------------------------------------------------------------------

    def record_api_error(self, payload: ApiErrorCreate) -> ApiErrorRecord:
        record = ApiErrorRecord(
            error_id=f"ERR-{uuid.uuid4().hex[:8].upper()}",
            endpoint=sanitize_text(payload.endpoint),
            method=payload.method.upper(),
            status_code=payload.status_code,
            error_type=sanitize_text(payload.error_type),
            message=sanitize_text(payload.message),
            occurred_at=_utc_now(),
        )
        self._api_errors.append(record)

        if record.status_code >= 500:
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.API_ERRORS,
                    severity=AlertSeverity.CRITICAL,
                    title=f"API {record.status_code} server error on {record.method} {record.endpoint}",
                    message=record.message or f"Unhandled {record.error_type}",
                    metadata={
                        "error_id": record.error_id,
                        "endpoint": record.endpoint,
                        "status_code": record.status_code,
                        "error_type": record.error_type,
                    },
                )
            )
        return record

    def list_api_errors(self) -> list[ApiErrorRecord]:
        return list(reversed(self._api_errors))

    # ------------------------------------------------------------------
    # 4. Background Task Monitoring
    # ------------------------------------------------------------------

    def record_background_task(
        self, payload: BackgroundTaskUpdate
    ) -> BackgroundTaskRecord:
        record = BackgroundTaskRecord(
            task_id=f"TSK-{uuid.uuid4().hex[:8].upper()}",
            task_name=sanitize_text(payload.task_name),
            status=payload.status,
            duration_ms=payload.duration_ms,
            error_summary=sanitize_text(payload.error_summary)
            if payload.error_summary
            else None,
            recorded_at=_utc_now(),
        )
        self._background_tasks[record.task_name] = record

        if record.status in ("failed", "stalled"):
            severity = (
                AlertSeverity.CRITICAL
                if record.status == "failed"
                else AlertSeverity.WARNING
            )
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.BACKGROUND_TASKS,
                    severity=severity,
                    title=f"Background task {record.status}: {record.task_name}",
                    message=record.error_summary
                    or f"Background task '{record.task_name}' reported status '{record.status}'.",
                    metadata={
                        "task_name": record.task_name,
                        "status": record.status,
                        "duration_ms": record.duration_ms,
                    },
                )
            )
        return record

    def list_background_tasks(self) -> list[BackgroundTaskRecord]:
        return sorted(
            self._background_tasks.values(),
            key=lambda t: t.recorded_at,
            reverse=True,
        )

    # ------------------------------------------------------------------
    # 5. Authentication Failure Monitoring
    # ------------------------------------------------------------------

    def record_auth_failure(self, payload: AuthFailureCreate) -> AuthFailureRecord:
        record = AuthFailureRecord(
            event_id=f"AUTH-{uuid.uuid4().hex[:8].upper()}",
            actor_hint=sanitize_text(payload.actor_hint),
            source_ip_masked=mask_ip(payload.source_ip),
            endpoint=sanitize_text(payload.endpoint),
            reason=sanitize_text(payload.reason),
            occurred_at=_utc_now(),
        )
        self._auth_failures.append(record)

        if len(self._auth_failures) >= self.AUTH_FAILURE_BURST_THRESHOLD and (
            len(self._auth_failures) % self.AUTH_FAILURE_BURST_THRESHOLD == 0
        ):
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.AUTH_FAILURES,
                    severity=AlertSeverity.WARNING,
                    title="Elevated authentication failure rate detected",
                    message=(
                        f"{len(self._auth_failures)} authentication failures recorded; "
                        f"latest reason: {record.reason}"
                    ),
                    metadata={
                        "total_failures": len(self._auth_failures),
                        "endpoint": record.endpoint,
                        "source_ip_masked": record.source_ip_masked,
                    },
                )
            )
        return record

    def list_auth_failures(self) -> list[AuthFailureRecord]:
        return list(reversed(self._auth_failures))

    # ------------------------------------------------------------------
    # 6. Backup Monitoring
    # ------------------------------------------------------------------

    def record_backup_status(self, payload: BackupStatusCreate) -> BackupStatusRecord:
        record = BackupStatusRecord(
            backup_id=sanitize_text(payload.backup_id),
            target=sanitize_text(payload.target),
            status=payload.status,
            size_bytes=payload.size_bytes,
            verified=payload.verified,
            details=sanitize_text(payload.details),
            recorded_at=_utc_now(),
        )
        self._backups.append(record)

        if record.status in ("failed", "overdue"):
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.BACKUPS,
                    severity=AlertSeverity.CRITICAL,
                    title=f"Backup {record.status} for {record.target}",
                    message=record.details
                    or f"Backup {record.backup_id} reported status '{record.status}'.",
                    metadata={
                        "backup_id": record.backup_id,
                        "target": record.target,
                        "status": record.status,
                        "verified": record.verified,
                    },
                )
            )
        elif record.status == "succeeded" and not record.verified:
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.BACKUPS,
                    severity=AlertSeverity.WARNING,
                    title=f"Backup unverified for {record.target}",
                    message=f"Backup {record.backup_id} completed but integrity verification has not passed.",
                    metadata={
                        "backup_id": record.backup_id,
                        "target": record.target,
                        "verified": False,
                    },
                )
            )
        return record

    def list_backups(self) -> list[BackupStatusRecord]:
        return list(reversed(self._backups))

    # ------------------------------------------------------------------
    # 7. Resource Utilization Monitoring
    # ------------------------------------------------------------------

    def record_resource_metrics(
        self, payload: ResourceMetricsCreate
    ) -> ResourceMetricsRecord:
        record = ResourceMetricsRecord(
            cpu_percent=payload.cpu_percent,
            memory_percent=payload.memory_percent,
            disk_percent=payload.disk_percent,
            active_connections=payload.active_connections,
            recorded_at=_utc_now(),
        )
        self._resources.append(record)

        max_pct = max(record.cpu_percent, record.memory_percent, record.disk_percent)
        if max_pct >= self.RESOURCE_CRITICAL_PCT:
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.RESOURCES,
                    severity=AlertSeverity.CRITICAL,
                    title="Critical resource utilization threshold exceeded",
                    message=(
                        f"CPU={record.cpu_percent}%, Memory={record.memory_percent}%, "
                        f"Disk={record.disk_percent}%"
                    ),
                    metadata={
                        "cpu_percent": record.cpu_percent,
                        "memory_percent": record.memory_percent,
                        "disk_percent": record.disk_percent,
                        "active_connections": record.active_connections,
                    },
                )
            )
        elif max_pct >= self.RESOURCE_WARNING_PCT:
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.RESOURCES,
                    severity=AlertSeverity.WARNING,
                    title="Elevated resource utilization warning",
                    message=(
                        f"CPU={record.cpu_percent}%, Memory={record.memory_percent}%, "
                        f"Disk={record.disk_percent}%"
                    ),
                    metadata={
                        "cpu_percent": record.cpu_percent,
                        "memory_percent": record.memory_percent,
                        "disk_percent": record.disk_percent,
                        "active_connections": record.active_connections,
                    },
                )
            )
        return record

    def list_resource_metrics(self) -> list[ResourceMetricsRecord]:
        return list(reversed(self._resources))

    # ------------------------------------------------------------------
    # 8. Integration Failure Monitoring
    # ------------------------------------------------------------------

    def record_integration_check(
        self, payload: IntegrationCheckCreate
    ) -> IntegrationCheckRecord:
        record = IntegrationCheckRecord(
            integration_name=sanitize_text(payload.integration_name),
            status=payload.status,
            latency_ms=payload.latency_ms,
            error_code=sanitize_text(payload.error_code)
            if payload.error_code
            else None,
            details=sanitize_text(payload.details),
            checked_at=_utc_now(),
        )
        self._integrations[record.integration_name] = record

        if record.status in ("degraded", "failed"):
            severity = (
                AlertSeverity.CRITICAL
                if record.status == "failed"
                else AlertSeverity.WARNING
            )
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.INTEGRATIONS,
                    severity=severity,
                    title=f"Integration {record.status}: {record.integration_name}",
                    message=record.details
                    or f"External integration '{record.integration_name}' is {record.status}.",
                    metadata={
                        "integration_name": record.integration_name,
                        "status": record.status,
                        "latency_ms": record.latency_ms,
                        "error_code": record.error_code,
                    },
                )
            )
        return record

    def list_integrations(self) -> list[IntegrationCheckRecord]:
        return sorted(
            self._integrations.values(),
            key=lambda i: i.checked_at,
            reverse=True,
        )

    # ------------------------------------------------------------------
    # 9. Application Latency Monitoring
    # ------------------------------------------------------------------

    def record_latency_sample(self, payload: LatencySampleCreate) -> LatencySample:
        sample = LatencySample(
            endpoint=sanitize_text(payload.endpoint),
            method=payload.method.upper(),
            duration_ms=payload.duration_ms,
            status_code=payload.status_code,
            recorded_at=_utc_now(),
        )
        self._latency_samples.append(sample)

        if sample.duration_ms >= self.LATENCY_CRITICAL_MS:
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.LATENCY,
                    severity=AlertSeverity.CRITICAL,
                    title=f"Critical API latency on {sample.method} {sample.endpoint}",
                    message=f"Request took {sample.duration_ms:.1f} ms (threshold {self.LATENCY_CRITICAL_MS:.0f} ms).",
                    metadata={
                        "endpoint": sample.endpoint,
                        "method": sample.method,
                        "duration_ms": sample.duration_ms,
                    },
                )
            )
        elif sample.duration_ms >= self.LATENCY_WARNING_MS:
            self.create_alert(
                AlertCreate(
                    domain=MonitorDomain.LATENCY,
                    severity=AlertSeverity.WARNING,
                    title=f"Elevated API latency on {sample.method} {sample.endpoint}",
                    message=f"Request took {sample.duration_ms:.1f} ms (threshold {self.LATENCY_WARNING_MS:.0f} ms).",
                    metadata={
                        "endpoint": sample.endpoint,
                        "method": sample.method,
                        "duration_ms": sample.duration_ms,
                    },
                )
            )
        return sample

    def get_latency_summary(self) -> LatencySummary:
        if not self._latency_samples:
            return LatencySummary(
                sample_count=0,
                avg_ms=0.0,
                p95_ms=0.0,
                max_ms=0.0,
                slow_request_count=0,
                warning_threshold_ms=self.LATENCY_WARNING_MS,
                critical_threshold_ms=self.LATENCY_CRITICAL_MS,
            )
        durations = sorted(s.duration_ms for s in self._latency_samples)
        count = len(durations)
        avg_ms = round(sum(durations) / count, 2)
        p95_idx = min(count - 1, max(0, int(round(0.95 * (count - 1)))))
        p95_ms = round(durations[p95_idx], 2)
        max_ms = round(durations[-1], 2)
        slow_count = sum(1 for d in durations if d >= self.LATENCY_WARNING_MS)
        return LatencySummary(
            sample_count=count,
            avg_ms=avg_ms,
            p95_ms=p95_ms,
            max_ms=max_ms,
            slow_request_count=slow_count,
            warning_threshold_ms=self.LATENCY_WARNING_MS,
            critical_threshold_ms=self.LATENCY_CRITICAL_MS,
        )

    # ------------------------------------------------------------------
    # Aggregated System Health Report
    # ------------------------------------------------------------------

    def get_system_health(self) -> SystemHealthReport:
        now = _utc_now()
        uptime = round(time.monotonic() - self._started_at, 2)
        components: list[ComponentHealth] = []

        # 1. Application
        components.append(
            ComponentHealth(
                domain=MonitorDomain.APPLICATION,
                status=HealthStatus.HEALTHY,
                message="FastAPI application process is responsive.",
                checked_at=now,
                metrics={"uptime_seconds": uptime},
            )
        )

        # 2. Database
        components.append(self.check_database_health())

        # 3. API Errors
        server_errors = [e for e in self._api_errors if e.status_code >= 500]
        api_status = (
            HealthStatus.CRITICAL
            if len(server_errors) >= 3
            else (HealthStatus.DEGRADED if server_errors else HealthStatus.HEALTHY)
        )
        components.append(
            ComponentHealth(
                domain=MonitorDomain.API_ERRORS,
                status=api_status,
                message=f"{len(self._api_errors)} total API errors ({len(server_errors)} 5xx).",
                checked_at=now,
                metrics={
                    "total_errors": len(self._api_errors),
                    "server_5xx_errors": len(server_errors),
                },
            )
        )

        # 4. Background Tasks
        failed_tasks = [t for t in self._background_tasks.values() if t.status == "failed"]
        stalled_tasks = [t for t in self._background_tasks.values() if t.status == "stalled"]
        task_status = (
            HealthStatus.CRITICAL
            if failed_tasks
            else (HealthStatus.DEGRADED if stalled_tasks else HealthStatus.HEALTHY)
        )
        components.append(
            ComponentHealth(
                domain=MonitorDomain.BACKGROUND_TASKS,
                status=task_status,
                message=f"{len(self._background_tasks)} tracked tasks ({len(failed_tasks)} failed, {len(stalled_tasks)} stalled).",
                checked_at=now,
                metrics={
                    "tracked_tasks": len(self._background_tasks),
                    "failed": len(failed_tasks),
                    "stalled": len(stalled_tasks),
                },
            )
        )

        # 5. Auth Failures
        auth_status = (
            HealthStatus.DEGRADED
            if len(self._auth_failures) >= self.AUTH_FAILURE_BURST_THRESHOLD
            else HealthStatus.HEALTHY
        )
        components.append(
            ComponentHealth(
                domain=MonitorDomain.AUTH_FAILURES,
                status=auth_status,
                message=f"{len(self._auth_failures)} authentication failures recorded.",
                checked_at=now,
                metrics={"failure_count": len(self._auth_failures)},
            )
        )

        # 6. Backups
        latest_backup = self._backups[-1] if self._backups else None
        if latest_backup is None:
            backup_status = HealthStatus.HEALTHY
            backup_msg = "No backup runs reported yet."
        elif latest_backup.status in ("failed", "overdue"):
            backup_status = HealthStatus.CRITICAL
            backup_msg = f"Latest backup {latest_backup.backup_id} is {latest_backup.status}."
        elif not latest_backup.verified:
            backup_status = HealthStatus.DEGRADED
            backup_msg = f"Latest backup {latest_backup.backup_id} succeeded but is unverified."
        else:
            backup_status = HealthStatus.HEALTHY
            backup_msg = f"Latest backup {latest_backup.backup_id} succeeded and verified."
        components.append(
            ComponentHealth(
                domain=MonitorDomain.BACKUPS,
                status=backup_status,
                message=backup_msg,
                checked_at=now,
                metrics={"backup_records": len(self._backups)},
            )
        )

        # 7. Resources
        latest_res = self._resources[-1] if self._resources else None
        if latest_res is None:
            res_status = HealthStatus.HEALTHY
            res_msg = "No resource snapshots recorded yet."
            res_metrics: dict[str, Any] = {}
        else:
            peak = max(
                latest_res.cpu_percent,
                latest_res.memory_percent,
                latest_res.disk_percent,
            )
            if peak >= self.RESOURCE_CRITICAL_PCT:
                res_status = HealthStatus.CRITICAL
            elif peak >= self.RESOURCE_WARNING_PCT:
                res_status = HealthStatus.DEGRADED
            else:
                res_status = HealthStatus.HEALTHY
            res_msg = f"CPU {latest_res.cpu_percent}%, Mem {latest_res.memory_percent}%, Disk {latest_res.disk_percent}%."
            res_metrics = {
                "cpu_percent": latest_res.cpu_percent,
                "memory_percent": latest_res.memory_percent,
                "disk_percent": latest_res.disk_percent,
            }
        components.append(
            ComponentHealth(
                domain=MonitorDomain.RESOURCES,
                status=res_status,
                message=res_msg,
                checked_at=now,
                metrics=res_metrics,
            )
        )

        # 8. Integrations
        failed_int = [i for i in self._integrations.values() if i.status == "failed"]
        degraded_int = [i for i in self._integrations.values() if i.status == "degraded"]
        int_status = (
            HealthStatus.CRITICAL
            if failed_int
            else (HealthStatus.DEGRADED if degraded_int else HealthStatus.HEALTHY)
        )
        components.append(
            ComponentHealth(
                domain=MonitorDomain.INTEGRATIONS,
                status=int_status,
                message=f"{len(self._integrations)} integrations checked ({len(failed_int)} failed, {len(degraded_int)} degraded).",
                checked_at=now,
                metrics={
                    "total": len(self._integrations),
                    "failed": len(failed_int),
                    "degraded": len(degraded_int),
                },
            )
        )

        # 9. Latency
        lat_summary = self.get_latency_summary()
        if lat_summary.p95_ms >= self.LATENCY_CRITICAL_MS:
            lat_status = HealthStatus.CRITICAL
        elif lat_summary.p95_ms >= self.LATENCY_WARNING_MS:
            lat_status = HealthStatus.DEGRADED
        else:
            lat_status = HealthStatus.HEALTHY
        components.append(
            ComponentHealth(
                domain=MonitorDomain.LATENCY,
                status=lat_status,
                message=f"p95={lat_summary.p95_ms} ms, avg={lat_summary.avg_ms} ms across {lat_summary.sample_count} samples.",
                checked_at=now,
                metrics=lat_summary.model_dump(),
            )
        )

        # Overall status
        statuses = {c.status for c in components}
        if HealthStatus.CRITICAL in statuses:
            overall = HealthStatus.CRITICAL
        elif HealthStatus.DEGRADED in statuses:
            overall = HealthStatus.DEGRADED
        else:
            overall = HealthStatus.HEALTHY

        open_alerts = [
            a for a in self._alerts.values() if a.status != AlertStatus.RESOLVED
        ]
        critical_open = [
            a for a in open_alerts if a.severity == AlertSeverity.CRITICAL
        ]

        return SystemHealthReport(
            overall_status=overall,
            uptime_seconds=uptime,
            checked_at=now,
            open_alert_count=len(open_alerts),
            critical_alert_count=len(critical_open),
            components=components,
        )


monitoring_service = MonitoringService()
