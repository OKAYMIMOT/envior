"""Pydantic models for PR QA-36 — Operational Monitoring and Alerting."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class HealthStatus(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    CRITICAL = "critical"


class AlertSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertStatus(str, Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class MonitorDomain(str, Enum):
    APPLICATION = "application"
    DATABASE = "database"
    API_ERRORS = "api_errors"
    BACKGROUND_TASKS = "background_tasks"
    AUTH_FAILURES = "auth_failures"
    BACKUPS = "backups"
    RESOURCES = "resources"
    INTEGRATIONS = "integrations"
    LATENCY = "latency"


class ComponentHealth(BaseModel):
    domain: MonitorDomain
    status: HealthStatus
    message: str
    checked_at: datetime
    metrics: dict[str, Any] = Field(default_factory=dict)


class SystemHealthReport(BaseModel):
    overall_status: HealthStatus
    service: str = "harborlight-big-bear-food-bank"
    uptime_seconds: float
    checked_at: datetime
    open_alert_count: int
    critical_alert_count: int
    components: list[ComponentHealth]


class ApiErrorCreate(BaseModel):
    endpoint: str = Field(..., min_length=1, max_length=256)
    method: str = Field(default="GET", min_length=1, max_length=16)
    status_code: int = Field(..., ge=400, le=599)
    error_type: str = Field(..., min_length=1, max_length=128)
    message: str = Field(default="", max_length=1000)


class ApiErrorRecord(ApiErrorCreate):
    error_id: str
    occurred_at: datetime


class BackgroundTaskUpdate(BaseModel):
    task_name: str = Field(..., min_length=1, max_length=128)
    status: str = Field(..., pattern="^(running|succeeded|failed|stalled)$")
    duration_ms: float | None = Field(default=None, ge=0)
    error_summary: str | None = Field(default=None, max_length=1000)


class BackgroundTaskRecord(BackgroundTaskUpdate):
    task_id: str
    recorded_at: datetime


class AuthFailureCreate(BaseModel):
    actor_hint: str = Field(default="unknown", max_length=128)
    source_ip: str = Field(default="0.0.0.0", max_length=64)
    endpoint: str = Field(default="/api/v1/auth/login", max_length=256)
    reason: str = Field(..., min_length=1, max_length=256)


class AuthFailureRecord(BaseModel):
    event_id: str
    actor_hint: str
    source_ip_masked: str
    endpoint: str
    reason: str
    occurred_at: datetime


class BackupStatusCreate(BaseModel):
    backup_id: str = Field(..., min_length=1, max_length=128)
    target: str = Field(default="primary-database", max_length=128)
    status: str = Field(..., pattern="^(succeeded|failed|overdue)$")
    size_bytes: int = Field(default=0, ge=0)
    verified: bool = Field(default=False)
    details: str = Field(default="", max_length=1000)


class BackupStatusRecord(BackupStatusCreate):
    recorded_at: datetime


class ResourceMetricsCreate(BaseModel):
    cpu_percent: float = Field(..., ge=0.0, le=100.0)
    memory_percent: float = Field(..., ge=0.0, le=100.0)
    disk_percent: float = Field(..., ge=0.0, le=100.0)
    active_connections: int = Field(default=0, ge=0)


class ResourceMetricsRecord(ResourceMetricsCreate):
    recorded_at: datetime


class IntegrationCheckCreate(BaseModel):
    integration_name: str = Field(..., min_length=1, max_length=128)
    status: str = Field(..., pattern="^(healthy|degraded|failed)$")
    latency_ms: float = Field(default=0.0, ge=0.0)
    error_code: str | None = Field(default=None, max_length=64)
    details: str = Field(default="", max_length=1000)


class IntegrationCheckRecord(IntegrationCheckCreate):
    checked_at: datetime


class LatencySampleCreate(BaseModel):
    endpoint: str = Field(..., min_length=1, max_length=256)
    method: str = Field(default="GET", min_length=1, max_length=16)
    duration_ms: float = Field(..., ge=0.0)
    status_code: int = Field(default=200, ge=100, le=599)


class LatencySample(LatencySampleCreate):
    recorded_at: datetime


class LatencySummary(BaseModel):
    sample_count: int
    avg_ms: float
    p95_ms: float
    max_ms: float
    slow_request_count: int
    warning_threshold_ms: float
    critical_threshold_ms: float


class AlertCreate(BaseModel):
    domain: MonitorDomain
    severity: AlertSeverity
    title: str = Field(..., min_length=1, max_length=200)
    message: str = Field(..., min_length=1, max_length=2000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AlertAcknowledge(BaseModel):
    actor: str = Field(..., min_length=1, max_length=128)


class AlertResolve(BaseModel):
    actor: str = Field(..., min_length=1, max_length=128)
    resolution_note: str = Field(default="Resolved by administrator", max_length=1000)


class OperationalAlert(BaseModel):
    alert_id: str
    domain: MonitorDomain
    severity: AlertSeverity
    status: AlertStatus = AlertStatus.OPEN
    title: str
    message: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    resolution_note: str | None = None
