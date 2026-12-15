"""UI-19 — Observatory: Execution and Agent Operations data models.

Defines typed Pydantic v2 contracts for the operational control room covering:
- Live activity across active projects and workflow runs
- Workflow dependency graphs and tabular task views with correlation IDs
- Model and tool routing summaries with budget alerts and secret redaction status
- Centralized human intervention queue with impact, options, and audit trail
- Preserved project context across Guided, Builder, and Expert modes
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ObservatoryTab(StrEnum):
    """Primary sub-views within the Observatory control room."""

    LIVE_ACTIVITY = "live_activity"
    WORKFLOWS = "workflows"
    AGENTS = "agents"
    ROUTING_COSTS = "routing_costs"
    INTERVENTIONS = "interventions"
    TRACES = "traces"


class ObservatoryExperienceMode(StrEnum):
    """Progressive disclosure mode preserved across Observatory views."""

    GUIDED = "guided"
    BUILDER = "builder"
    EXPERT = "expert"


class WorkflowViewMode(StrEnum):
    """Workflow visualization mode: dependency graph or tabular alternative."""

    GRAPH = "graph"
    TABLE = "table"


class WorkflowRunStatus(StrEnum):
    """Canonical lifecycle states for a workflow run."""

    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    WAITING = "waiting"
    FAILED = "failed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class WorkflowTaskStatus(StrEnum):
    """Canonical lifecycle states for an individual workflow task node."""

    PENDING = "pending"
    RUNNING = "running"
    RETRYING = "retrying"
    PAUSED = "paused"
    BLOCKED = "blocked"
    FAILED = "failed"
    SKIPPED = "skipped"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class InterventionCategory(StrEnum):
    """Categories of decisions requiring human intervention (Spec Section 9.5)."""

    ARCHITECTURE_APPROVAL = "architecture_approval"
    DESTRUCTIVE_ACTION = "destructive_action"
    CREDENTIAL_SETUP = "credential_setup"
    BUDGET_OVERRIDE = "budget_override"
    RISK_WAIVER = "risk_waiver"
    DEPLOYMENT_APPROVAL = "deployment_approval"
    SENSITIVE_DATA_ACCESS = "sensitive_data_access"
    REQUIREMENT_AMBIGUITY = "requirement_ambiguity"


class WorkflowTaskNode(BaseModel):
    """Single task/agent node in both the workflow graph and tabular task view."""

    task_id: str
    assignment_id: str
    workflow_id: str
    project_id: str | None = None
    stage: str = "execution"
    title: str
    agent_id: str
    agent_role: str
    status: WorkflowTaskStatus = WorkflowTaskStatus.PENDING
    dependencies: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    model_used: str | None = None
    tools_used: list[str] = Field(default_factory=list)
    correlation_id: str = ""
    input_refs: list[str] = Field(default_factory=list)
    output_refs: list[str] = Field(default_factory=list)
    artifact_links: list[str] = Field(default_factory=list)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    elapsed_seconds: float = Field(default=0.0, ge=0.0)
    retry_count: int = Field(default=0, ge=0)
    max_retries: int = Field(default=3, ge=0)
    last_error: str | None = None
    supports_pause: bool = True
    supports_cancel: bool = True
    approval_required: bool = False
    approval_state: str = "not_required"
    layer: int = Field(default=0, ge=0)
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class WorkflowGraphEdge(BaseModel):
    """Directed edge in the workflow dependency or retry-recovery graph."""

    source_task_id: str
    target_task_id: str
    relation: str = "depends_on"


class WorkflowRunSummary(BaseModel):
    """Workflow execution summary supporting both dependency graph and table views."""

    workflow_id: str
    project_id: str | None = None
    title: str
    current_stage: str = "execution"
    status: WorkflowRunStatus = WorkflowRunStatus.QUEUED
    correlation_id: str = ""
    active_execution_path: list[str] = Field(default_factory=list)
    nodes: list[WorkflowTaskNode] = Field(default_factory=list)
    edges: list[WorkflowGraphEdge] = Field(default_factory=list)
    total_tasks: int = 0
    completed_tasks: int = 0
    active_tasks: int = 0
    blocked_tasks: int = 0
    failed_tasks: int = 0
    pending_approvals: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    total_elapsed_seconds: float = 0.0
    supports_pause: bool = False
    supports_cancel: bool = False
    simulated_telemetry: bool = False
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ModelToolRoutingSummary(BaseModel):
    """Measured model and tool routing telemetry without exposing secrets."""

    provider: str = "local"
    model_name: str
    routing_policy: str = "policy_enforced"
    reason_category: str = "task_execution"
    invocations: int = Field(default=0, ge=0)
    failures: int = Field(default=0, ge=0)
    fallbacks: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_cost_usd: float = Field(default=0.0, ge=0.0)
    avg_latency_ms: float = Field(default=0.0, ge=0.0)
    cache_hits: int = Field(default=0, ge=0)
    budget_limit_usd: float | None = Field(default=None, ge=0.0)
    budget_alert: bool = False
    redaction_active: bool = True
    tools_attributed: list[str] = Field(default_factory=list)


class InterventionAuditEntry(BaseModel):
    """Immutable audit record for an intervention queue item."""

    actor: str
    action: str
    note: str = ""
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class InterventionQueueItem(BaseModel):
    """Human decision item in the centralized Observatory Intervention Queue."""

    intervention_id: str
    assignment_id: str
    workflow_id: str | None = None
    project_id: str | None = None
    category: InterventionCategory = InterventionCategory.ARCHITECTURE_APPROVAL
    title: str
    impact: str = ""
    reason: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    options: list[str] = Field(default_factory=lambda: ["approve", "reject"])
    consequences: str = ""
    requester: str = "agent"
    state: str = "pending"
    expires_at: datetime | None = None
    resolved_by: str | None = None
    resolution_note: str | None = None
    redaction_applied: bool = False
    requested_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    resolved_at: datetime | None = None
    audit_trail: list[InterventionAuditEntry] = Field(default_factory=list)


class TraceRecord(BaseModel):
    """Correlated execution trace event linking UI, API, worker, and logs."""

    event_id: str
    sequence: int
    correlation_id: str = ""
    workflow_id: str | None = None
    project_id: str | None = None
    assignment_id: str
    agent_id: str
    event_type: str
    summary: str
    why_acted: str = ""
    tool_name: str | None = None
    model_used: str | None = None
    duration_ms: int = 0
    cost_usd: float = 0.0
    redaction_applied: bool = False
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ObservatoryMetrics(BaseModel):
    """Top-level real-telemetry KPI summary for the Observatory control room."""

    active_projects: int = 0
    active_workflows: int = 0
    total_workflows: int = 0
    running_tasks: int = 0
    paused_tasks: int = 0
    waiting_approvals: int = 0
    failed_tasks: int = 0
    completed_tasks: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    total_elapsed_seconds: float = 0.0
    redaction_active: bool = True


class ObservatoryWorkspaceState(BaseModel):
    """Canonical UI-19 Observatory workspace state preserving project context."""

    active_tab: ObservatoryTab = ObservatoryTab.LIVE_ACTIVITY
    experience_mode: ObservatoryExperienceMode = ObservatoryExperienceMode.BUILDER
    workflow_view_mode: WorkflowViewMode = WorkflowViewMode.GRAPH
    active_project_id: str | None = None
    active_workflow_id: str | None = None
    telemetry_source: str = "real_workflow_telemetry"
    simulated_telemetry: bool = False
    metrics: ObservatoryMetrics = Field(default_factory=ObservatoryMetrics)
    live_activity: list[WorkflowTaskNode] = Field(default_factory=list)
    workflows: list[WorkflowRunSummary] = Field(default_factory=list)
    routing_summaries: list[ModelToolRoutingSummary] = Field(default_factory=list)
    interventions: list[InterventionQueueItem] = Field(default_factory=list)
    recent_traces: list[TraceRecord] = Field(default_factory=list)
    l3_capabilities_reused: dict[str, dict[str, str]] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
