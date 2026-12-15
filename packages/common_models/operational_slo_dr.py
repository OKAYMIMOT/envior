"""Canonical Pydantic v2 schemas for P9-07 Operational SLOs, Backup, and Disaster Recovery.

Reuses ENVIOR's existing ``workers.provisioning.ops_readiness`` backup/restore
primitives and L3-verified capability contracts without rebuilding core modules.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Hardened container health-check and restart-policy baseline for SLO targets",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 contracts for SLOs, backups, restore drills, incidents, and capacity plans",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Thin FastAPI control-plane routes for operational SLO and DR endpoints",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification and alert-delivery container conventions for critical workflow alerts",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Structured operator/actor attribution for incidents, postmortems, and restore drills",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Structured telemetry, runbook, and dashboard query schemas",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Controlled failover and progressive recovery toggle conventions",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Strict API boundary validation, idempotency, and audit-safe error reporting",
    },
}


class SloStatus(StrEnum):
    """Evaluated health state of an operational SLO."""

    INSUFFICIENT_DATA = "insufficient_data"
    HEALTHY = "healthy"
    AT_RISK = "at_risk"
    BREACHED = "breached"


class AlertSeverity(StrEnum):
    """Severity levels for operational alerts."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertState(StrEnum):
    """Lifecycle states for an operational alert."""

    FIRING = "firing"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class IncidentSeverity(StrEnum):
    """Severity classification for operational incidents."""

    SEV1 = "sev1"
    SEV2 = "sev2"
    SEV3 = "sev3"
    SEV4 = "sev4"


class IncidentStatus(StrEnum):
    """Lifecycle states for an operational incident."""

    OPEN = "open"
    INVESTIGATING = "investigating"
    MITIGATED = "mitigated"
    RESOLVED = "resolved"


class SloDefinition(BaseModel):
    """Availability and latency SLO target for a critical platform workflow."""

    model_config = ConfigDict(extra="forbid")

    workflow_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    availability_target_pct: float = Field(gt=0.0, le=100.0)
    latency_p95_target_ms: float = Field(gt=0.0)
    latency_p99_target_ms: float = Field(gt=0.0)
    window_minutes: int = Field(default=60, ge=1, le=43200)
    critical: bool = True
    owner: str = Field(default="platform-ops", min_length=1, max_length=128)


class SloSampleCreate(BaseModel):
    """Observed request/workflow execution sample used to evaluate an SLO."""

    model_config = ConfigDict(extra="forbid")

    workflow_id: str = Field(min_length=1, max_length=128)
    success: bool
    latency_ms: float = Field(ge=0.0)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    error_code: str | None = Field(default=None, max_length=64)


class SloEvaluation(BaseModel):
    """Measured SLO status computed strictly from recorded samples."""

    model_config = ConfigDict(extra="forbid")

    workflow_id: str
    name: str
    critical: bool
    status: SloStatus
    sample_count: int
    success_count: int
    error_count: int
    availability_target_pct: float
    measured_availability_pct: float | None = None
    latency_p95_target_ms: float
    latency_p99_target_ms: float
    measured_p50_ms: float | None = None
    measured_p95_ms: float | None = None
    measured_p99_ms: float | None = None
    error_budget_remaining_pct: float | None = None
    burn_rate: float | None = None
    breach_reasons: list[str] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class OperationalAlert(BaseModel):
    """Alert generated for a critical workflow SLO, backup, restore, or capacity issue."""

    model_config = ConfigDict(extra="forbid")

    alert_id: str
    source: str
    workflow_id: str | None = None
    severity: AlertSeverity
    state: AlertState = AlertState.FIRING
    title: str
    detail: str
    triggered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None
    resolved_at: datetime | None = None


class AlertAcknowledgeRequest(BaseModel):
    """Request to acknowledge an active operational alert."""

    model_config = ConfigDict(extra="forbid")

    actor_id: str = Field(min_length=1, max_length=128)


class BackupSchedule(BaseModel):
    """Backup schedule, retention policy, and RPO/RTO objectives for a data store."""

    model_config = ConfigDict(extra="forbid")

    schedule_id: str = Field(min_length=1, max_length=128)
    target_name: str = Field(min_length=1, max_length=128)
    source_db_path: str = Field(min_length=1, max_length=512)
    backup_dir: str = Field(min_length=1, max_length=512)
    interval_minutes: int = Field(default=60, ge=1, le=43200)
    retention_count: int = Field(default=7, ge=1, le=365)
    retention_days: int = Field(default=30, ge=1, le=3650)
    rpo_target_seconds: float = Field(default=3600.0, gt=0.0)
    rto_target_seconds: float = Field(default=300.0, gt=0.0)
    enabled: bool = True


class BackupRecord(BaseModel):
    """Immutable record of a completed, checksum-verified SQLite backup."""

    model_config = ConfigDict(extra="forbid")

    backup_id: str
    schedule_id: str
    target_name: str
    source_path: str
    backup_path: str
    sha256: str
    size_bytes: int = Field(ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    pruned: bool = False


class RetentionEnforcementResult(BaseModel):
    """Result of enforcing backup retention policy on a schedule."""

    model_config = ConfigDict(extra="forbid")

    schedule_id: str
    retained_backup_ids: list[str]
    pruned_backup_ids: list[str]
    enforced_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RestoreDrillRequest(BaseModel):
    """Parameters to execute a measurable restore drill against a recorded backup."""

    model_config = ConfigDict(extra="forbid")

    backup_id: str = Field(min_length=1, max_length=128)
    target_restore_path: str = Field(min_length=1, max_length=512)
    operator_id: str = Field(default="platform-ops", min_length=1, max_length=128)
    expected_tables: list[str] = Field(default_factory=list)


class RestoreDrillRecord(BaseModel):
    """Auditable evidence from an executed restore drill with measured RTO/RPO."""

    model_config = ConfigDict(extra="forbid")

    drill_id: str
    backup_id: str
    schedule_id: str
    operator_id: str
    restored_path: str
    passed: bool
    integrity_ok: bool
    checksum_verified: bool
    missing_tables: list[str] = Field(default_factory=list)
    measured_rto_seconds: float = Field(ge=0.0)
    target_rto_seconds: float = Field(gt=0.0)
    rto_met: bool
    measured_rpo_seconds: float = Field(ge=0.0)
    target_rpo_seconds: float = Field(gt=0.0)
    rpo_met: bool
    failure_reason: str | None = None
    executed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RunbookStep(BaseModel):
    """Single verifiable step in a disaster recovery runbook scenario."""

    model_config = ConfigDict(extra="forbid")

    order: int = Field(ge=1)
    action: str
    verification: str
    owner_role: str = "platform-ops"


class RunbookScenario(BaseModel):
    """Disaster recovery scenario with targets, triggers, and step-by-step recovery."""

    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    title: str
    severity: IncidentSeverity
    rto_target_seconds: float = Field(gt=0.0)
    rpo_target_seconds: float = Field(ge=0.0)
    trigger_signals: list[str]
    steps: list[RunbookStep]
    escalation_contacts: list[str]


class DisasterRecoveryRunbook(BaseModel):
    """Versioned disaster recovery runbook for the ENVIOR platform."""

    model_config = ConfigDict(extra="forbid")

    version: str = "1.0.0"
    doc_path: str = "docs/operations/DISASTER_RECOVERY_RUNBOOK.md"
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    scenarios: list[RunbookScenario]


class IncidentCreateRequest(BaseModel):
    """Request to open an operational incident."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=240)
    severity: IncidentSeverity
    affected_workflows: list[str] = Field(default_factory=list)
    detected_by: str = Field(default="alert-engine", min_length=1, max_length=128)
    summary: str = Field(min_length=1, max_length=2000)
    detected_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class IncidentTimelineEventCreate(BaseModel):
    """Request to append an event to an incident timeline."""

    model_config = ConfigDict(extra="forbid")

    event_type: str = Field(min_length=1, max_length=64)
    actor_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=2000)
    new_status: IncidentStatus | None = None
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class IncidentTimelineEvent(BaseModel):
    """Immutable timestamped entry in an incident timeline."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    event_type: str
    actor_id: str
    message: str
    occurred_at: datetime


class PostmortemActionItem(BaseModel):
    """Follow-up remediation task from a postmortem."""

    model_config = ConfigDict(extra="forbid")

    action_id: str
    description: str = Field(min_length=1, max_length=500)
    owner: str = Field(min_length=1, max_length=128)
    due_days: int = Field(default=14, ge=1, le=365)
    completed: bool = False


class PostmortemCreateRequest(BaseModel):
    """Request to create a blameless postmortem for an incident."""

    model_config = ConfigDict(extra="forbid")

    author_id: str = Field(min_length=1, max_length=128)
    root_cause: str = Field(min_length=1, max_length=2000)
    customer_impact: str = Field(min_length=1, max_length=2000)
    contributing_factors: list[str] = Field(default_factory=list)
    what_went_well: list[str] = Field(default_factory=list)
    action_items: list[PostmortemActionItem] = Field(default_factory=list)


class IncidentPostmortem(BaseModel):
    """Completed blameless postmortem linked to an incident timeline."""

    model_config = ConfigDict(extra="forbid")

    postmortem_id: str
    incident_id: str
    author_id: str
    root_cause: str
    customer_impact: str
    contributing_factors: list[str]
    what_went_well: list[str]
    action_items: list[PostmortemActionItem]
    mttr_seconds: float | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class IncidentRecord(BaseModel):
    """Tracked operational incident with timeline and optional postmortem."""

    model_config = ConfigDict(extra="forbid")

    incident_id: str
    title: str
    severity: IncidentSeverity
    status: IncidentStatus = IncidentStatus.OPEN
    affected_workflows: list[str]
    detected_by: str
    summary: str
    detected_at: datetime
    mitigated_at: datetime | None = None
    resolved_at: datetime | None = None
    mttr_seconds: float | None = None
    timeline: list[IncidentTimelineEvent] = Field(default_factory=list)
    postmortem: IncidentPostmortem | None = None


class CapacityObservationCreate(BaseModel):
    """Observed resource utilization and cost snapshot for capacity planning."""

    model_config = ConfigDict(extra="forbid")

    service_name: str = Field(min_length=1, max_length=128)
    cpu_utilization_pct: float = Field(ge=0.0, le=100.0)
    memory_utilization_pct: float = Field(ge=0.0, le=100.0)
    storage_used_gb: float = Field(ge=0.0)
    storage_capacity_gb: float = Field(gt=0.0)
    backup_storage_gb: float = Field(default=0.0, ge=0.0)
    monthly_cost_usd: float = Field(ge=0.0)
    monthly_budget_usd: float = Field(gt=0.0)
    monthly_growth_rate_pct: float = Field(default=10.0, ge=0.0, le=500.0)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CapacityPlanProjection(BaseModel):
    """Deterministic capacity and cost forecast derived from real observations."""

    model_config = ConfigDict(extra="forbid")

    service_name: str
    horizon_months: int = Field(ge=1, le=60)
    current_cpu_pct: float
    current_memory_pct: float
    current_storage_pct: float
    current_monthly_cost_usd: float
    monthly_budget_usd: float
    budget_utilization_pct: float
    projected_storage_gb: float
    projected_storage_pct: float
    projected_monthly_cost_usd: float
    months_until_storage_saturation: float | None = None
    months_until_budget_exceeded: float | None = None
    headroom_status: str
    recommendations: list[str] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class OperationalDashboardSnapshot(BaseModel):
    """Truthful live operational dashboard reflecting actual measured platform state."""

    model_config = ConfigDict(extra="forbid")

    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    fabricated_data: bool = False
    overall_status: str
    slo_evaluations: list[SloEvaluation]
    active_alerts: list[OperationalAlert]
    backup_schedules_count: int
    total_backups_count: int
    latest_backups: dict[str, BackupRecord]
    restore_drills_count: int
    latest_restore_drill: RestoreDrillRecord | None = None
    open_incidents_count: int
    incidents: list[IncidentRecord]
    capacity_projections: list[CapacityPlanProjection]
    l3_capabilities_reused: list[str]
    metadata: dict[str, Any] = Field(default_factory=dict)
