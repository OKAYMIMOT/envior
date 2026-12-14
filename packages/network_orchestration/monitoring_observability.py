"""Monitoring and observability for Project 15 (PR 15.4).

Captures application health, errors, security events, usage, and cost,
evaluates alert rules against real recorded telemetry, and builds live
dashboard snapshots.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from packages.dscvrysrch.observability import get_trace_id


class HealthStatus(StrEnum):
    """Application health status."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"


class ErrorSeverity(StrEnum):
    """Severity level for application error events."""

    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class SecuritySeverity(StrEnum):
    """Severity level for security events."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SecurityOutcome(StrEnum):
    """Outcome of a security-relevant action."""

    ALLOWED = "allowed"
    BLOCKED = "blocked"
    FLAGGED = "flagged"


class AlertSeverity(StrEnum):
    """Severity level for triggered alerts."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertCategory(StrEnum):
    """Telemetry category that triggered an alert."""

    HEALTH = "health"
    ERROR = "error"
    SECURITY = "security"
    USAGE = "usage"
    COST = "cost"


class HealthCheckEvent(BaseModel):
    """Application health check telemetry event."""

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    service: str
    environment: str = "production"
    status: HealthStatus
    latency_ms: float = Field(default=0.0, ge=0.0)
    details: dict[str, Any] = Field(default_factory=dict)
    trace_id: str = Field(default_factory=get_trace_id)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ErrorEvent(BaseModel):
    """Application error telemetry event."""

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    service: str
    environment: str = "production"
    error_type: str
    message: str
    severity: ErrorSeverity = ErrorSeverity.ERROR
    context: dict[str, Any] = Field(default_factory=dict)
    trace_id: str = Field(default_factory=get_trace_id)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SecurityEvent(BaseModel):
    """Security telemetry event."""

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    service: str
    environment: str = "production"
    event_type: str
    actor_id: str
    outcome: SecurityOutcome
    severity: SecuritySeverity = SecuritySeverity.MEDIUM
    details: dict[str, Any] = Field(default_factory=dict)
    trace_id: str = Field(default_factory=get_trace_id)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UsageEvent(BaseModel):
    """Resource or API usage telemetry event."""

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    service: str
    environment: str = "production"
    actor_id: str
    resource: str
    units: float = Field(ge=0.0)
    unit_type: str = "requests"
    metadata: dict[str, Any] = Field(default_factory=dict)
    trace_id: str = Field(default_factory=get_trace_id)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CostEvent(BaseModel):
    """Cost telemetry event."""

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    service: str
    environment: str = "production"
    category: str
    amount_usd: float = Field(ge=0.0)
    currency: str = "USD"
    usage_units: float = Field(default=0.0, ge=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    trace_id: str = Field(default_factory=get_trace_id)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AlertThresholds(BaseModel):
    """Configurable thresholds for real-time telemetry alerting."""

    max_error_count: int = Field(default=5, ge=1)
    max_cost_usd: float = Field(default=100.0, ge=0.0)
    alert_on_unhealthy: bool = True
    alert_on_high_security: bool = True


class Alert(BaseModel):
    """Alert generated from real recorded telemetry."""

    alert_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    rule_name: str
    category: AlertCategory
    severity: AlertSeverity
    service: str
    environment: str
    message: str
    metric_value: float
    threshold: float
    acknowledged: bool = False
    triggered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DashboardSnapshot(BaseModel):
    """Aggregated observability dashboard reflecting real telemetry."""

    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    environment_filter: str | None = None
    service_filter: str | None = None
    overall_health: HealthStatus
    service_health: dict[str, HealthStatus]
    total_health_checks: int
    total_errors: int
    errors_by_severity: dict[str, int]
    total_security_events: int
    security_events_by_outcome: dict[str, int]
    total_usage_events: int
    usage_by_resource: dict[str, float]
    total_cost_usd: float
    cost_by_category: dict[str, float]
    active_alerts: list[Alert]


class MonitoringRegistry:
    """In-memory monitoring and observability store with real-time alerting."""

    def __init__(self, thresholds: AlertThresholds | None = None) -> None:
        self.thresholds = thresholds or AlertThresholds()
        self._health_events: list[HealthCheckEvent] = []
        self._error_events: list[ErrorEvent] = []
        self._security_events: list[SecurityEvent] = []
        self._usage_events: list[UsageEvent] = []
        self._cost_events: list[CostEvent] = []
        self._alerts: list[Alert] = []

    def record_health(self, event: HealthCheckEvent) -> HealthCheckEvent:
        """Record an application health check and evaluate health alerts."""
        self._health_events.append(event)
        if self.thresholds.alert_on_unhealthy and event.status == HealthStatus.UNHEALTHY:
            self._alerts.append(
                Alert(
                    rule_name="service_unhealthy",
                    category=AlertCategory.HEALTH,
                    severity=AlertSeverity.CRITICAL,
                    service=event.service,
                    environment=event.environment,
                    message=f"Service '{event.service}' reported unhealthy status",
                    metric_value=1.0,
                    threshold=0.0,
                )
            )
        return event

    def record_error(self, event: ErrorEvent) -> ErrorEvent:
        """Record an application error and evaluate error count alerts."""
        self._error_events.append(event)
        matching_errors = [
            e
            for e in self._error_events
            if e.service == event.service and e.environment == event.environment
        ]
        if len(matching_errors) >= self.thresholds.max_error_count:
            self._alerts.append(
                Alert(
                    rule_name="error_count_threshold",
                    category=AlertCategory.ERROR,
                    severity=(
                        AlertSeverity.CRITICAL
                        if event.severity == ErrorSeverity.CRITICAL
                        else AlertSeverity.WARNING
                    ),
                    service=event.service,
                    environment=event.environment,
                    message=(
                        f"Service '{event.service}' reached {len(matching_errors)} errors "
                        f"(threshold: {self.thresholds.max_error_count})"
                    ),
                    metric_value=float(len(matching_errors)),
                    threshold=float(self.thresholds.max_error_count),
                )
            )
        return event

    def record_security_event(self, event: SecurityEvent) -> SecurityEvent:
        """Record a security event and evaluate high/critical security alerts."""
        self._security_events.append(event)
        if self.thresholds.alert_on_high_security and event.severity in (
            SecuritySeverity.HIGH,
            SecuritySeverity.CRITICAL,
        ):
            self._alerts.append(
                Alert(
                    rule_name="high_severity_security_event",
                    category=AlertCategory.SECURITY,
                    severity=AlertSeverity.CRITICAL,
                    service=event.service,
                    environment=event.environment,
                    message=(
                        f"Security event '{event.event_type}' ({event.severity.value}, "
                        f"outcome={event.outcome.value}) by '{event.actor_id}'"
                    ),
                    metric_value=1.0,
                    threshold=0.0,
                )
            )
        return event

    def record_usage(self, event: UsageEvent) -> UsageEvent:
        """Record a resource or API usage event."""
        self._usage_events.append(event)
        return event

    def record_cost(self, event: CostEvent) -> CostEvent:
        """Record a cost event and evaluate cost budget alerts."""
        self._cost_events.append(event)
        total_cost = sum(
            c.amount_usd
            for c in self._cost_events
            if c.service == event.service and c.environment == event.environment
        )
        if total_cost > self.thresholds.max_cost_usd:
            self._alerts.append(
                Alert(
                    rule_name="cost_budget_exceeded",
                    category=AlertCategory.COST,
                    severity=AlertSeverity.CRITICAL,
                    service=event.service,
                    environment=event.environment,
                    message=(
                        f"Service '{event.service}' cost ${total_cost:.2f} exceeded "
                        f"budget ${self.thresholds.max_cost_usd:.2f}"
                    ),
                    metric_value=round(total_cost, 6),
                    threshold=self.thresholds.max_cost_usd,
                )
            )
        return event

    def list_alerts(self, *, active_only: bool = True) -> list[Alert]:
        """Return recorded alerts, optionally filtered to unacknowledged ones."""
        if active_only:
            return [a for a in self._alerts if not a.acknowledged]
        return list(self._alerts)

    def acknowledge_alert(self, alert_id: str) -> Alert:
        """Acknowledge an alert by ID."""
        for alert in self._alerts:
            if alert.alert_id == alert_id:
                alert.acknowledged = True
                return alert
        raise KeyError(f"Alert '{alert_id}' not found")

    def get_dashboard_snapshot(
        self,
        *,
        environment: str | None = None,
        service: str | None = None,
    ) -> DashboardSnapshot:
        """Build a live dashboard snapshot from recorded telemetry."""

        def _match(ev: Any) -> bool:
            if environment is not None and ev.environment != environment:
                return False
            return not (service is not None and ev.service != service)

        health_events = [e for e in self._health_events if _match(e)]
        error_events = [e for e in self._error_events if _match(e)]
        security_events = [e for e in self._security_events if _match(e)]
        usage_events = [e for e in self._usage_events if _match(e)]
        cost_events = [e for e in self._cost_events if _match(e)]

        service_health: dict[str, HealthStatus] = {}
        for ev in health_events:
            service_health[ev.service] = ev.status

        if any(s == HealthStatus.UNHEALTHY for s in service_health.values()):
            overall_health = HealthStatus.UNHEALTHY
        elif any(s == HealthStatus.DEGRADED for s in service_health.values()):
            overall_health = HealthStatus.DEGRADED
        else:
            overall_health = HealthStatus.HEALTHY

        errors_by_severity: dict[str, int] = defaultdict(int)
        for err_ev in error_events:
            errors_by_severity[err_ev.severity.value] += 1

        security_by_outcome: dict[str, int] = defaultdict(int)
        for sec_ev in security_events:
            security_by_outcome[sec_ev.outcome.value] += 1

        usage_by_resource: dict[str, float] = defaultdict(float)
        for usage_ev in usage_events:
            usage_by_resource[usage_ev.resource] += usage_ev.units

        cost_by_category: dict[str, float] = defaultdict(float)
        total_cost = 0.0
        for cost_ev in cost_events:
            cost_by_category[cost_ev.category] += cost_ev.amount_usd
            total_cost += cost_ev.amount_usd

        active_alerts = [
            a
            for a in self._alerts
            if not a.acknowledged
            and (environment is None or a.environment == environment)
            and (service is None or a.service == service)
        ]

        return DashboardSnapshot(
            environment_filter=environment,
            service_filter=service,
            overall_health=overall_health,
            service_health=service_health,
            total_health_checks=len(health_events),
            total_errors=len(error_events),
            errors_by_severity=dict(errors_by_severity),
            total_security_events=len(security_events),
            security_events_by_outcome=dict(security_by_outcome),
            total_usage_events=len(usage_events),
            usage_by_resource={k: round(v, 6) for k, v in usage_by_resource.items()},
            total_cost_usd=round(total_cost, 6),
            cost_by_category={k: round(v, 6) for k, v in cost_by_category.items()},
            active_alerts=active_alerts,
        )


_default_registry = MonitoringRegistry()


def get_monitoring_registry() -> MonitoringRegistry:
    """Return the default in-memory monitoring registry."""
    return _default_registry


router = APIRouter(prefix="/api/v1/monitoring", tags=["monitoring"])


@router.post("/health", response_model=HealthCheckEvent)
def post_health(event: HealthCheckEvent) -> HealthCheckEvent:
    return _default_registry.record_health(event)


@router.post("/errors", response_model=ErrorEvent)
def post_error(event: ErrorEvent) -> ErrorEvent:
    return _default_registry.record_error(event)


@router.post("/security", response_model=SecurityEvent)
def post_security(event: SecurityEvent) -> SecurityEvent:
    return _default_registry.record_security_event(event)


@router.post("/usage", response_model=UsageEvent)
def post_usage(event: UsageEvent) -> UsageEvent:
    return _default_registry.record_usage(event)


@router.post("/cost", response_model=CostEvent)
def post_cost(event: CostEvent) -> CostEvent:
    return _default_registry.record_cost(event)


@router.get("/alerts", response_model=list[Alert])
def get_alerts(active_only: bool = True) -> list[Alert]:
    return _default_registry.list_alerts(active_only=active_only)


@router.post("/alerts/{alert_id}/acknowledge", response_model=Alert)
def post_acknowledge_alert(alert_id: str) -> Alert:
    try:
        return _default_registry.acknowledge_alert(alert_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/dashboard", response_model=DashboardSnapshot)
def get_dashboard(
    environment: str | None = None,
    service: str | None = None,
) -> DashboardSnapshot:
    return _default_registry.get_dashboard_snapshot(
        environment=environment,
        service=service,
    )
