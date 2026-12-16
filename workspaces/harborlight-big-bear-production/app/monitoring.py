"""PR 1.22 — 9.4 Monitoring, structured logging, alerts, and incident response."""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class DependencyStatus(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    DOWN = "down"


class AlertCategory(str, Enum):
    APP_FAILURE = "app_failure"
    DATABASE_EXHAUSTION = "database_exhaustion"
    BACKUP_FAILURE = "backup_failure"
    UNUSUAL_AUTH_ACTIVITY = "unusual_auth_activity"
    DELIVERY_FAILURE = "delivery_failure"


class AlertSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertState(str, Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class IncidentState(str, Enum):
    INVESTIGATING = "investigating"
    MITIGATING = "mitigating"
    RESOLVED = "resolved"


SENSITIVE_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "apikey",
        "authorization",
        "cookie",
        "set-cookie",
        "credential",
        "credentials",
        "ssn",
        "social_security",
        "phone",
        "phone_number",
        "email",
        "address",
        "street_address",
        "dob",
        "date_of_birth",
        "private_key",
        "connection_string",
        "database_url",
    }
)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)")
_BEARER_RE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*")
_KEY_VALUE_SECRET_RE = re.compile(
    r"(?i)\b(password|secret|token|api_key|apikey|database_url)\s*[:=]\s*([^\s,;]+)"
)
_SAFE_CORRELATION_RE = re.compile(r"^[A-Za-z0-9._-]{4,64}$")

REDACTED = "[REDACTED]"


def sanitize_correlation_id(candidate: str | None) -> str:
    """Return a safe correlation ID, generating a new UUID4 when absent or unsafe."""
    if candidate and _SAFE_CORRELATION_RE.match(candidate.strip()):
        return candidate.strip()
    return f"corr-{uuid.uuid4().hex[:16]}"


def redact_text(text: str) -> str:
    """Redact inline PII and secrets from free-form log or error strings."""
    cleaned = _BEARER_RE.sub(r"\1" + REDACTED, text)
    cleaned = _KEY_VALUE_SECRET_RE.sub(r"\1=" + REDACTED, cleaned)
    cleaned = _EMAIL_RE.sub(REDACTED, cleaned)
    cleaned = _PHONE_RE.sub(REDACTED, cleaned)
    return cleaned


def redact_value(value: Any, key_hint: str | None = None) -> Any:
    """Recursively redact sensitive keys and inline secrets/PII from structured data."""
    if key_hint and key_hint.strip().lower() in SENSITIVE_KEYS:
        return REDACTED
    if isinstance(value, dict):
        return {str(k): redact_value(v, key_hint=str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, tuple):
        return [redact_value(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def format_safe_error(
    error_code: str,
    public_message: str,
    correlation_id: str,
    internal_detail: str | None = None,
) -> dict[str, Any]:
    """Build a safe external error payload without leaking stack traces or secrets."""
    return {
        "error_code": error_code,
        "message": redact_text(public_message),
        "correlation_id": sanitize_correlation_id(correlation_id),
        "timestamp": _utc_now_iso(),
        "support_hint": "Share this correlation_id with the Harborlight operational owner.",
        "internal_detail_redacted": bool(internal_detail),
    }


@dataclass
class DependencyHealth:
    name: str
    critical: bool
    status: DependencyStatus = DependencyStatus.HEALTHY
    latency_ms: float = 2.0
    detail: str = "Operational"
    last_checked: str = field(default_factory=_utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "critical": self.critical,
            "status": self.status.value,
            "latency_ms": self.latency_ms,
            "detail": self.detail,
            "last_checked": self.last_checked,
        }


@dataclass
class StructuredLogEntry:
    log_id: str
    timestamp: str
    level: str
    event: str
    correlation_id: str
    message: str
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "log_id": self.log_id,
            "timestamp": self.timestamp,
            "level": self.level,
            "event": self.event,
            "correlation_id": self.correlation_id,
            "message": self.message,
            "context": self.context,
        }


@dataclass
class MonitoringAlert:
    alert_id: str
    category: AlertCategory
    severity: AlertSeverity
    title: str
    detail: str
    source: str
    correlation_id: str
    state: AlertState = AlertState.OPEN
    created_at: str = field(default_factory=_utc_now_iso)
    updated_at: str = field(default_factory=_utc_now_iso)
    acknowledged_by: str | None = None
    resolved_by: str | None = None
    resolution_note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "category": self.category.value,
            "severity": self.severity.value,
            "title": self.title,
            "detail": self.detail,
            "source": self.source,
            "correlation_id": self.correlation_id,
            "state": self.state.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "acknowledged_by": self.acknowledged_by,
            "resolved_by": self.resolved_by,
            "resolution_note": self.resolution_note,
        }


@dataclass
class IncidentRunbook:
    runbook_id: str
    title: str
    category: str
    owner_role: str
    summary: str
    steps: list[str]
    escalation_trigger: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "runbook_id": self.runbook_id,
            "title": self.title,
            "category": self.category,
            "owner_role": self.owner_role,
            "summary": self.summary,
            "steps": list(self.steps),
            "escalation_trigger": self.escalation_trigger,
        }


@dataclass
class IncidentRecord:
    incident_id: str
    title: str
    severity: AlertSeverity
    runbook_id: str
    commander: str
    summary: str
    state: IncidentState = IncidentState.INVESTIGATING
    linked_alert_ids: list[str] = field(default_factory=list)
    breach_escalated: bool = False
    credentials_rotated: bool = False
    created_at: str = field(default_factory=_utc_now_iso)
    updated_at: str = field(default_factory=_utc_now_iso)
    timeline: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "incident_id": self.incident_id,
            "title": self.title,
            "severity": self.severity.value,
            "runbook_id": self.runbook_id,
            "commander": self.commander,
            "summary": self.summary,
            "state": self.state.value,
            "linked_alert_ids": list(self.linked_alert_ids),
            "breach_escalated": self.breach_escalated,
            "credentials_rotated": self.credentials_rotated,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "timeline": list(self.timeline),
        }


@dataclass
class OperationalOwnership:
    primary_owner_name: str
    primary_owner_role: str
    backup_owner_name: str
    backup_owner_role: str
    security_escalation_contact: str
    support_channel: str
    support_hours: str
    sla_targets: dict[str, str]
    support_process_steps: list[str]
    updated_at: str = field(default_factory=_utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "primary_owner_name": self.primary_owner_name,
            "primary_owner_role": self.primary_owner_role,
            "backup_owner_name": self.backup_owner_name,
            "backup_owner_role": self.backup_owner_role,
            "security_escalation_contact": self.security_escalation_contact,
            "support_channel": self.support_channel,
            "support_hours": self.support_hours,
            "sla_targets": dict(self.sla_targets),
            "support_process_steps": list(self.support_process_steps),
            "updated_at": self.updated_at,
        }


class MonitoringService:
    """In-memory monitoring, structured logging, alerting, and incident response engine."""

    def __init__(self) -> None:
        self._started_at = time.monotonic()
        self._started_at_iso = _utc_now_iso()
        self._dependencies: dict[str, DependencyHealth] = {}
        self._logs: list[StructuredLogEntry] = []
        self._alerts: dict[str, MonitoringAlert] = {}
        self._runbooks: dict[str, IncidentRunbook] = {}
        self._incidents: dict[str, IncidentRecord] = {}
        self._ownership = self._default_ownership()
        self._seed_defaults()

    def _default_ownership(self) -> OperationalOwnership:
        return OperationalOwnership(
            primary_owner_name="Harborlight Operations Lead (Big Bear)",
            primary_owner_role="Primary Operational Owner",
            backup_owner_name="Harborlight Pantry Director",
            backup_owner_role="Backup Operational Owner & Escalation Approver",
            security_escalation_contact="security-escalation@harborlight-bigbear.local",
            support_channel="On-call Pantry Ops Desk & Incident Ticket Queue",
            support_hours="Mon-Sat 07:00-19:00 America/Los_Angeles (24/7 P1 paging)",
            sla_targets={
                "P1_critical": "Acknowledge <= 15m, mitigate <= 2h",
                "P2_high": "Acknowledge <= 1h, mitigate <= 8h",
                "P3_medium": "Acknowledge <= 1 business day",
                "P4_low": "Next scheduled maintenance window",
            },
            support_process_steps=[
                "1. Capture correlation_id, affected workflow, and impact scope without copying household PII into tickets.",
                "2. Check /api/v1/monitoring/health/ready and /ui/monitoring for active dependency or alert state.",
                "3. Assign the matching incident runbook and notify the Primary Operational Owner.",
                "4. Escalate suspected credential compromise or data exposure immediately via the Breach Escalation runbook.",
                "5. Record resolution, verify readiness, and complete post-incident follow-up.",
            ],
        )

    def _seed_defaults(self) -> None:
        self._dependencies = {
            "database": DependencyHealth(
                name="database",
                critical=True,
                status=DependencyStatus.HEALTHY,
                latency_ms=3.2,
                detail="Primary PostgreSQL/SQLite store reachable; pool utilization nominal.",
            ),
            "backup_storage": DependencyHealth(
                name="backup_storage",
                critical=True,
                status=DependencyStatus.HEALTHY,
                latency_ms=11.4,
                detail="Encrypted backup target reachable; last scheduled backup verified.",
            ),
            "auth_session_store": DependencyHealth(
                name="auth_session_store",
                critical=True,
                status=DependencyStatus.HEALTHY,
                latency_ms=1.8,
                detail="Session validation and revocation store healthy.",
            ),
            "delivery_provider": DependencyHealth(
                name="delivery_provider",
                critical=False,
                status=DependencyStatus.HEALTHY,
                latency_ms=28.5,
                detail="Email/SMS delivery gateway responding within threshold.",
            ),
        }

        runbooks = [
            IncidentRunbook(
                runbook_id="rb-incident-response",
                title="General Incident Triage & Response",
                category="incident_response",
                owner_role="Primary Operational Owner",
                summary="Standard triage, containment, status communication, and post-incident review.",
                steps=[
                    "Confirm liveness (/health/live) and readiness (/health/ready) probes.",
                    "Correlate structured logs by correlation_id without exposing PII.",
                    "Declare incident commander and link active alerts.",
                    "Contain impact (pause failing jobs or switch to paper-fallback manifests if needed).",
                    "Verify recovery and document root cause plus preventive actions.",
                ],
                escalation_trigger="Any P1 outage lasting > 15 minutes or affecting active food distribution.",
            ),
            IncidentRunbook(
                runbook_id="rb-credential-rotation",
                title="Emergency Credential & Secret Rotation",
                category="credential_rotation",
                owner_role="Primary Operational Owner",
                summary="Rotate database, session signing, backup, and external provider credentials safely.",
                steps=[
                    "Identify compromised or expiring credential scope (DB, backup, email/SMS, AI, session key).",
                    "Issue replacement least-privilege credential in secret manager.",
                    "Deploy updated secret and verify readiness probes pass.",
                    "Revoke old credential and invalidate active privileged sessions.",
                    "Audit access logs for unauthorized usage during exposure window.",
                ],
                escalation_trigger="Suspected secret leak, staff offboarding of privileged account, or unusual auth alert.",
            ),
            IncidentRunbook(
                runbook_id="rb-breach-escalation",
                title="Data Breach & Privacy Incident Escalation",
                category="breach_escalation",
                owner_role="Backup Operational Owner & Security Escalation Contact",
                summary="Containment, evidence preservation, leadership notification, and privacy escalation.",
                steps=[
                    "Immediately isolate affected accounts, tokens, or endpoints.",
                    "Preserve redacted audit logs and correlation IDs as evidence.",
                    "Notify Pantry Director and Security Escalation Contact within 1 hour.",
                    "Determine affected record scope (households, volunteers, donors) and rotate credentials.",
                    "Execute organizational privacy/legal notification process before resuming affected flows.",
                ],
                escalation_trigger="Any confirmed or suspected unauthorized access to household or staff personal data.",
            ),
            IncidentRunbook(
                runbook_id="rb-service-recovery",
                title="Service Recovery & Backup Restore Verification",
                category="recovery",
                owner_role="Primary Operational Owner",
                summary="Restore service after app failure, database exhaustion, or backup/storage disruption.",
                steps=[
                    "Verify database capacity, connection limits, and disk headroom.",
                    "If data corruption occurred, restore from latest verified encrypted backup.",
                    "Run schema/data integrity checks and confirm /api/v1/monitoring/health/ready returns 200.",
                    "Replay idempotent operations if needed and confirm zero ledger discrepancies.",
                    "Resolve linked alerts and notify pantry staff of service restoration.",
                ],
                escalation_trigger="Database exhaustion, backup failure, or unrecoverable application crash.",
            ),
        ]
        self._runbooks = {rb.runbook_id: rb for rb in runbooks}

    def reset(self) -> None:
        self._started_at = time.monotonic()
        self._started_at_iso = _utc_now_iso()
        self._logs.clear()
        self._alerts.clear()
        self._incidents.clear()
        self._ownership = self._default_ownership()
        self._seed_defaults()

    # --- Liveness, Readiness & Dependency Health ---

    def liveness(self) -> dict[str, Any]:
        return {
            "status": "alive",
            "service": "harborlight-big-bear-production",
            "started_at": self._started_at_iso,
            "uptime_seconds": round(max(0.0, time.monotonic() - self._started_at), 2),
            "timestamp": _utc_now_iso(),
        }

    def readiness(self) -> tuple[bool, dict[str, Any]]:
        deps = [d.to_dict() for d in self._dependencies.values()]
        critical_down = [
            d.name
            for d in self._dependencies.values()
            if d.critical and d.status == DependencyStatus.DOWN
        ]
        degraded = [
            d.name
            for d in self._dependencies.values()
            if d.status == DependencyStatus.DEGRADED
        ]
        is_ready = len(critical_down) == 0
        payload = {
            "status": "ready" if is_ready else "not_ready",
            "ready": is_ready,
            "critical_failures": critical_down,
            "degraded_dependencies": degraded,
            "dependencies": deps,
            "timestamp": _utc_now_iso(),
        }
        return is_ready, payload

    def list_dependencies(self) -> list[dict[str, Any]]:
        return [d.to_dict() for d in self._dependencies.values()]

    def update_dependency(
        self,
        name: str,
        status: DependencyStatus,
        latency_ms: float = 0.0,
        detail: str = "",
        critical: bool | None = None,
    ) -> dict[str, Any]:
        existing = self._dependencies.get(name)
        is_critical = existing.critical if (existing and critical is None) else bool(critical)
        dep = DependencyHealth(
            name=name,
            critical=is_critical,
            status=status,
            latency_ms=latency_ms,
            detail=redact_text(detail) if detail else f"Status updated to {status.value}",
            last_checked=_utc_now_iso(),
        )
        self._dependencies[name] = dep
        return dep.to_dict()

    # --- Structured Logging & Redaction ---

    def record_log(
        self,
        level: str,
        event: str,
        message: str,
        correlation_id: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        corr = sanitize_correlation_id(correlation_id)
        entry = StructuredLogEntry(
            log_id=f"log-{uuid.uuid4().hex[:12]}",
            timestamp=_utc_now_iso(),
            level=level.upper(),
            event=event,
            correlation_id=corr,
            message=redact_text(message),
            context=redact_value(context or {}),
        )
        self._logs.append(entry)
        if len(self._logs) > 500:
            self._logs = self._logs[-500:]
        return entry.to_dict()

    def list_logs(
        self,
        level: str | None = None,
        correlation_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        results = self._logs
        if level:
            lvl = level.upper()
            results = [e for e in results if e.level == lvl]
        if correlation_id:
            results = [e for e in results if e.correlation_id == correlation_id]
        return [e.to_dict() for e in results[-max(1, min(limit, 200)) :]]

    # --- Alerts ---

    def create_alert(
        self,
        category: AlertCategory,
        severity: AlertSeverity,
        title: str,
        detail: str,
        source: str = "monitoring",
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        corr = sanitize_correlation_id(correlation_id)
        alert = MonitoringAlert(
            alert_id=f"alt-{uuid.uuid4().hex[:10]}",
            category=category,
            severity=severity,
            title=redact_text(title),
            detail=redact_text(detail),
            source=source,
            correlation_id=corr,
        )
        self._alerts[alert.alert_id] = alert
        self.record_log(
            level="ERROR" if severity == AlertSeverity.CRITICAL else "WARNING",
            event="alert.triggered",
            message=f"[{category.value}] {title}",
            correlation_id=corr,
            context={"alert_id": alert.alert_id, "severity": severity.value, "source": source},
        )
        return alert.to_dict()

    def evaluate_signals(
        self,
        app_error_rate_pct: float = 0.0,
        db_pool_utilization_pct: float = 0.0,
        backup_failed: bool = False,
        failed_auth_attempts_5m: int = 0,
        delivery_failure_rate_pct: float = 0.0,
        correlation_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Evaluate operational telemetry signals and emit alerts for threshold breaches."""
        corr = sanitize_correlation_id(correlation_id)
        triggered: list[dict[str, Any]] = []

        if app_error_rate_pct >= 5.0:
            triggered.append(
                self.create_alert(
                    category=AlertCategory.APP_FAILURE,
                    severity=AlertSeverity.CRITICAL,
                    title="Application error rate threshold exceeded",
                    detail=f"5xx error rate reached {app_error_rate_pct:.1f}% (threshold 5.0%).",
                    source="signal_evaluator",
                    correlation_id=corr,
                )
            )
        if db_pool_utilization_pct >= 85.0:
            triggered.append(
                self.create_alert(
                    category=AlertCategory.DATABASE_EXHAUSTION,
                    severity=AlertSeverity.CRITICAL,
                    title="Database connection/storage exhaustion warning",
                    detail=f"Database pool utilization at {db_pool_utilization_pct:.1f}% (threshold 85.0%).",
                    source="signal_evaluator",
                    correlation_id=corr,
                )
            )
        if backup_failed:
            triggered.append(
                self.create_alert(
                    category=AlertCategory.BACKUP_FAILURE,
                    severity=AlertSeverity.CRITICAL,
                    title="Scheduled encrypted backup failed",
                    detail="Latest automated backup job failed verification.",
                    source="signal_evaluator",
                    correlation_id=corr,
                )
            )
        if failed_auth_attempts_5m >= 10:
            triggered.append(
                self.create_alert(
                    category=AlertCategory.UNUSUAL_AUTH_ACTIVITY,
                    severity=AlertSeverity.WARNING,
                    title="Unusual authentication activity detected",
                    detail=f"{failed_auth_attempts_5m} failed auth attempts in 5 minutes (threshold 10).",
                    source="signal_evaluator",
                    correlation_id=corr,
                )
            )
        if delivery_failure_rate_pct >= 15.0:
            triggered.append(
                self.create_alert(
                    category=AlertCategory.DELIVERY_FAILURE,
                    severity=AlertSeverity.WARNING,
                    title="Communication delivery failure spike",
                    detail=f"Email/SMS delivery failure rate at {delivery_failure_rate_pct:.1f}% (threshold 15.0%).",
                    source="signal_evaluator",
                    correlation_id=corr,
                )
            )
        return triggered

    def list_alerts(self, state: AlertState | None = None) -> list[dict[str, Any]]:
        alerts = list(self._alerts.values())
        if state is not None:
            alerts = [a for a in alerts if a.state == state]
        return [a.to_dict() for a in alerts]

    def acknowledge_alert(self, alert_id: str, actor: str) -> dict[str, Any] | None:
        alert = self._alerts.get(alert_id)
        if not alert:
            return None
        alert.state = AlertState.ACKNOWLEDGED
        alert.acknowledged_by = actor
        alert.updated_at = _utc_now_iso()
        return alert.to_dict()

    def resolve_alert(
        self, alert_id: str, actor: str, resolution_note: str = ""
    ) -> dict[str, Any] | None:
        alert = self._alerts.get(alert_id)
        if not alert:
            return None
        alert.state = AlertState.RESOLVED
        alert.resolved_by = actor
        alert.resolution_note = redact_text(resolution_note) if resolution_note else "Resolved"
        alert.updated_at = _utc_now_iso()
        return alert.to_dict()

    # --- Runbooks & Incidents ---

    def list_runbooks(self) -> list[dict[str, Any]]:
        return [rb.to_dict() for rb in self._runbooks.values()]

    def create_incident(
        self,
        title: str,
        severity: AlertSeverity,
        runbook_id: str,
        commander: str,
        summary: str,
        linked_alert_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        if runbook_id not in self._runbooks:
            raise ValueError(f"Unknown runbook_id: {runbook_id}")
        now = _utc_now_iso()
        incident = IncidentRecord(
            incident_id=f"inc-{uuid.uuid4().hex[:10]}",
            title=redact_text(title),
            severity=severity,
            runbook_id=runbook_id,
            commander=commander,
            summary=redact_text(summary),
            linked_alert_ids=list(linked_alert_ids or []),
            created_at=now,
            updated_at=now,
            timeline=[
                {
                    "timestamp": now,
                    "actor": commander,
                    "action": "incident.opened",
                    "note": f"Opened using runbook {runbook_id}",
                }
            ],
        )
        self._incidents[incident.incident_id] = incident
        return incident.to_dict()

    def list_incidents(self) -> list[dict[str, Any]]:
        return [inc.to_dict() for inc in self._incidents.values()]

    def update_incident(
        self,
        incident_id: str,
        actor: str,
        state: IncidentState | None = None,
        breach_escalated: bool | None = None,
        credentials_rotated: bool | None = None,
        note: str = "",
    ) -> dict[str, Any] | None:
        inc = self._incidents.get(incident_id)
        if not inc:
            return None
        now = _utc_now_iso()
        actions: list[str] = []
        if state is not None:
            inc.state = state
            actions.append(f"state={state.value}")
        if breach_escalated is not None:
            inc.breach_escalated = breach_escalated
            actions.append(f"breach_escalated={breach_escalated}")
        if credentials_rotated is not None:
            inc.credentials_rotated = credentials_rotated
            actions.append(f"credentials_rotated={credentials_rotated}")
        inc.updated_at = now
        inc.timeline.append(
            {
                "timestamp": now,
                "actor": actor,
                "action": ", ".join(actions) if actions else "incident.note",
                "note": redact_text(note) if note else "Updated incident record.",
            }
        )
        return inc.to_dict()

    # --- Operational Ownership & Support Process ---

    def get_ownership(self) -> dict[str, Any]:
        return self._ownership.to_dict()

    def update_ownership(self, **kwargs: Any) -> dict[str, Any]:
        for field_name in (
            "primary_owner_name",
            "primary_owner_role",
            "backup_owner_name",
            "backup_owner_role",
            "security_escalation_contact",
            "support_channel",
            "support_hours",
            "sla_targets",
            "support_process_steps",
        ):
            if field_name in kwargs and kwargs[field_name] is not None:
                setattr(self._ownership, field_name, kwargs[field_name])
        self._ownership.updated_at = _utc_now_iso()
        return self._ownership.to_dict()


monitoring_service = MonitoringService()
