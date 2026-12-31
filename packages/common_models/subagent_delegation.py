"""PR IA-04 — Dynamic Subagent Delegation Pydantic data models.

Defines parent-child subagent delegation plans, scoped subagent contexts,
specialist selection audit records, workspace conflict/isolation metadata,
blocker & uncertainty reports, structured handoffs, recovery records, and
aggregated delegation results.

Reuses existing ENVIOR models from `packages.common_models.agent_contracts`
and `packages.agent_orchestration.task_assignment`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

from packages.agent_orchestration.task_assignment import TaskBudget
from packages.common_models.agent_contracts import (
    AgentHandoff,
    AgentRole,
    ConflictPolicy,
    FieldType,
    FileConflict,
    RetryDecision,
    RetryEscalationPolicy,
    TypedContractSchema,
    TypedFieldSpec,
)


class SubagentStatus(StrEnum):
    """Execution lifecycle state of a delegated subagent task."""

    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    FAILED = "failed"
    ESCALATED = "escalated"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class WorkspaceIsolationMode(StrEnum):
    """How conflicting file/workspace edits between subagents are coordinated."""

    SHARED_SERIALIZED = "shared_serialized"
    ISOLATED_WORKSPACE = "isolated_workspace"
    BRANCH_OWNERSHIP = "branch_ownership"


class BlockerSeverity(StrEnum):
    """Severity of a blocker reported by a subagent."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


def default_subagent_input_schema() -> TypedContractSchema:
    """Default typed input schema for delegated subagent tasks."""
    return TypedContractSchema(
        schema_name="subagent_task_input",
        schema_version="1.0",
        fields=[
            TypedFieldSpec(
                name="objective", field_type=FieldType.STRING, required=True, min_length=3
            ),
            TypedFieldSpec(name="context", field_type=FieldType.OBJECT, required=False),
        ],
        strict=False,
    )


def default_subagent_output_schema() -> TypedContractSchema:
    """Default typed output schema for delegated subagent deliverables."""
    return TypedContractSchema(
        schema_name="subagent_task_output",
        schema_version="1.0",
        fields=[
            TypedFieldSpec(
                name="summary", field_type=FieldType.STRING, required=True, min_length=3
            ),
            TypedFieldSpec(name="artifacts", field_type=FieldType.LIST, required=False),
            TypedFieldSpec(name="evidence_refs", field_type=FieldType.LIST, required=False),
            TypedFieldSpec(
                name="status",
                field_type=FieldType.STRING,
                required=True,
                allowed_values=["completed", "blocked", "partial"],
            ),
        ],
        strict=False,
    )


class SubtaskObjectiveSpec(BaseModel):
    """Declarative specification for a single subtask to delegate to a subagent."""

    subtask_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    objective: str = Field(min_length=3)
    role: AgentRole | None = None
    required_capabilities: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    scoped_context: dict[str, Any] = Field(default_factory=dict)
    input_schema: TypedContractSchema | None = None
    input_payload: dict[str, Any] | None = None
    output_schema: TypedContractSchema | None = None
    owned_paths: list[str] = Field(default_factory=list)
    isolation_mode: WorkspaceIsolationMode = WorkspaceIsolationMode.SHARED_SERIALIZED
    conflict_policy: ConflictPolicy = ConflictPolicy.QUEUE
    budget: TaskBudget | None = None
    retry_policy: RetryEscalationPolicy | None = None
    timeout_seconds: float = Field(default=60.0, gt=0.0)
    required_evidence: list[str] = Field(default_factory=list)
    priority: int = Field(default=50, ge=1, le=100)
    estimated_duration_seconds: float = Field(default=10.0, gt=0.0)
    optional: bool = False


class SpecialistSelectionRecord(BaseModel):
    """Explainable audit record of how a specialist role was chosen for a subtask."""

    subtask_id: str
    selected_role: AgentRole
    explicitly_pinned: bool = False
    used_fallback: bool = False
    score: float = Field(default=1.0, ge=0.0, le=1.0)
    explanation: str


class WorkspaceConflictRecord(BaseModel):
    """Detected workspace overlap between two delegated subtasks and its mitigation."""

    subtask_a: str
    subtask_b: str
    overlapping_paths: list[str] = Field(default_factory=list)
    resolution: Literal["serialized", "isolated_workspace", "branch_ownership", "blocked"]
    detail: str


class BlockerReport(BaseModel):
    """Structured blocker and uncertainty report submitted by a subagent."""

    blocker_id: str = Field(min_length=1)
    subtask_id: str = Field(min_length=1)
    subagent_id: str = Field(min_length=1)
    severity: BlockerSeverity = BlockerSeverity.HIGH
    summary: str = Field(min_length=3)
    details: str = ""
    uncertainty_score: float = Field(default=0.5, ge=0.0, le=1.0)
    suggested_resolution: str = ""
    blocking_downstream: bool = True
    reported_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SubagentTaskRecord(BaseModel):
    """Runtime record for a dynamically created parent-child subagent task."""

    subtask_id: str = Field(min_length=1)
    parent_task_id: str = Field(min_length=1)
    parent_workflow_id: str = Field(min_length=1)
    parent_objective: str = Field(min_length=3)
    subagent_id: str = Field(min_length=1)
    role: AgentRole
    title: str
    objective: str
    scoped_context: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    owned_paths: list[str] = Field(default_factory=list)
    isolation_mode: WorkspaceIsolationMode = WorkspaceIsolationMode.SHARED_SERIALIZED
    assigned_workspace: str | None = None
    assigned_branch: str | None = None
    timeout_seconds: float = Field(default=60.0, gt=0.0)
    optional: bool = False
    status: SubagentStatus = SubagentStatus.PENDING
    attempt: int = 0
    output_payload: dict[str, Any] | None = None
    artifacts: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    blockers: list[BlockerReport] = Field(default_factory=list)
    uncertainty_notes: list[str] = Field(default_factory=list)
    retry_history: list[RetryDecision] = Field(default_factory=list)
    error: str | None = None
    escalation_reason: str | None = None
    handoff_ids: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    completed_at: datetime | None = None


class DelegationPlan(BaseModel):
    """Full parent-child delegation plan with DAG order, waves, and conflict analysis."""

    plan_id: str = Field(min_length=1)
    parent_task_id: str = Field(min_length=1)
    parent_workflow_id: str = Field(min_length=1)
    parent_objective: str = Field(min_length=3)
    subtasks: dict[str, SubagentTaskRecord] = Field(default_factory=dict)
    topological_order: list[str] = Field(default_factory=list)
    parallel_waves: list[list[str]] = Field(default_factory=list)
    specialist_selections: list[SpecialistSelectionRecord] = Field(default_factory=list)
    workspace_conflicts: list[WorkspaceConflictRecord] = Field(default_factory=list)
    file_conflicts: list[FileConflict] = Field(default_factory=list)
    status: Literal[
        "planned", "running", "completed", "partially_completed", "failed", "cancelled"
    ] = "planned"
    recovered_subtasks: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AggregatedDelegationResult(BaseModel):
    """Validated aggregated deliverables returned to the parent orchestrator."""

    plan_id: str
    parent_task_id: str
    parent_workflow_id: str
    parent_objective: str
    status: Literal["completed", "partially_completed", "failed", "cancelled"]
    completed_subtasks: list[str] = Field(default_factory=list)
    failed_subtasks: list[str] = Field(default_factory=list)
    blocked_subtasks: list[str] = Field(default_factory=list)
    cancelled_subtasks: list[str] = Field(default_factory=list)
    outputs_by_subtask: dict[str, dict[str, Any]] = Field(default_factory=dict)
    all_artifacts: list[str] = Field(default_factory=list)
    all_evidence_refs: list[str] = Field(default_factory=list)
    blockers: list[BlockerReport] = Field(default_factory=list)
    handoffs: list[AgentHandoff] = Field(default_factory=list)
    recovered_from_failures: list[str] = Field(default_factory=list)
    summary: str = ""


# ---------------------------------------------------------------------------
# Control Plane API Request Schemas
# ---------------------------------------------------------------------------


class CreateDelegationPlanRequest(BaseModel):
    """API request to decompose/delegate a parent objective to specialist subagents."""

    parent_task_id: str = Field(min_length=1)
    parent_workflow_id: str = Field(default="wf-default", min_length=1)
    parent_objective: str = Field(min_length=3)
    parent_context: dict[str, Any] = Field(default_factory=dict)
    subtasks: list[SubtaskObjectiveSpec] | None = None
    auto_decompose_roles: list[AgentRole] | None = None
    max_parallel: int = Field(default=4, ge=1, le=16)


class ReportBlockerRequest(BaseModel):
    """API request for a subagent to report a structured blocker."""

    severity: BlockerSeverity = BlockerSeverity.HIGH
    summary: str = Field(min_length=3)
    details: str = ""
    uncertainty_score: float = Field(default=0.5, ge=0.0, le=1.0)
    suggested_resolution: str = ""
    blocking_downstream: bool = True


class CancelSubagentRequest(BaseModel):
    """API request to cancel a subagent and optionally cascade to dependents."""

    reason: str = Field(default="Cancelled by parent orchestrator", min_length=1)
    cascade: bool = True


class RecoverSubtaskRequest(BaseModel):
    """API request to recover a failed/blocked subtask so the parent workflow can continue."""

    strategy: Literal["retry", "reassign_role", "skip_optional"] = "retry"
    new_role: AgentRole | None = None
    updated_context: dict[str, Any] = Field(default_factory=dict)
    resolution_note: str = Field(default="Recovered by parent orchestrator", min_length=1)
