"""PR IA-03 — Agent Lifecycle and Execution Manager Pydantic data models.

Defines persistent agent runtime instances, validated task execution states,
normalized structured errors, parent-child execution references, execution
events, and FastAPI Control Plane request schemas.

Reuses existing ENVIOR models from `packages.common_models.agent_contracts`,
`packages.agent_orchestration.task_assignment`, and
`packages.network_orchestration.mds_workflow_engine`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from packages.agent_orchestration.task_assignment import ExecutionUsage, TaskBudget
from packages.common_models.agent_contracts import (
    AgentRole,
    ConflictPolicy,
    RetryDecision,
    RetryEscalationPolicy,
    ToolPermissionScope,
    TypedContractSchema,
)
from packages.network_orchestration.mds_workflow_engine import WorkflowStage


class AgentRuntimeState(StrEnum):
    """Runtime lifecycle states for a logical specialist agent instance."""

    INITIALIZED = "initialized"
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    FAILED = "failed"


class ExecutionTaskState(StrEnum):
    """Canonical task execution states (Master Spec §3.1)."""

    PENDING = "pending"
    READY = "ready"
    ASSIGNED = "assigned"
    RUNNING = "running"
    BLOCKED = "blocked"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    VERIFICATION_FAILED = "verification_failed"


TERMINAL_TASK_STATES: frozenset[ExecutionTaskState] = frozenset(
    {
        ExecutionTaskState.COMPLETED,
        ExecutionTaskState.CANCELLED,
    }
)


VALID_TASK_TRANSITIONS: dict[ExecutionTaskState, frozenset[ExecutionTaskState]] = {
    ExecutionTaskState.PENDING: frozenset(
        {
            ExecutionTaskState.READY,
            ExecutionTaskState.ASSIGNED,
            ExecutionTaskState.BLOCKED,
            ExecutionTaskState.CANCELLED,
            ExecutionTaskState.FAILED,
        }
    ),
    ExecutionTaskState.READY: frozenset(
        {
            ExecutionTaskState.ASSIGNED,
            ExecutionTaskState.RUNNING,
            ExecutionTaskState.BLOCKED,
            ExecutionTaskState.AWAITING_APPROVAL,
            ExecutionTaskState.CANCELLED,
            ExecutionTaskState.FAILED,
        }
    ),
    ExecutionTaskState.ASSIGNED: frozenset(
        {
            ExecutionTaskState.READY,
            ExecutionTaskState.RUNNING,
            ExecutionTaskState.BLOCKED,
            ExecutionTaskState.AWAITING_APPROVAL,
            ExecutionTaskState.CANCELLED,
            ExecutionTaskState.FAILED,
        }
    ),
    ExecutionTaskState.RUNNING: frozenset(
        {
            ExecutionTaskState.READY,
            ExecutionTaskState.BLOCKED,
            ExecutionTaskState.AWAITING_APPROVAL,
            ExecutionTaskState.COMPLETED,
            ExecutionTaskState.FAILED,
            ExecutionTaskState.CANCELLED,
            ExecutionTaskState.VERIFICATION_FAILED,
        }
    ),
    ExecutionTaskState.BLOCKED: frozenset(
        {
            ExecutionTaskState.READY,
            ExecutionTaskState.ASSIGNED,
            ExecutionTaskState.RUNNING,
            ExecutionTaskState.CANCELLED,
            ExecutionTaskState.FAILED,
        }
    ),
    ExecutionTaskState.AWAITING_APPROVAL: frozenset(
        {
            ExecutionTaskState.READY,
            ExecutionTaskState.RUNNING,
            ExecutionTaskState.BLOCKED,
            ExecutionTaskState.CANCELLED,
            ExecutionTaskState.FAILED,
        }
    ),
    ExecutionTaskState.FAILED: frozenset(
        {
            ExecutionTaskState.READY,
            ExecutionTaskState.ASSIGNED,
            ExecutionTaskState.CANCELLED,
        }
    ),
    ExecutionTaskState.VERIFICATION_FAILED: frozenset(
        {
            ExecutionTaskState.READY,
            ExecutionTaskState.ASSIGNED,
            ExecutionTaskState.FAILED,
            ExecutionTaskState.CANCELLED,
        }
    ),
    ExecutionTaskState.COMPLETED: frozenset(),
    ExecutionTaskState.CANCELLED: frozenset(),
}


class NormalizedExecutionError(BaseModel):
    """Structured normalized error returned whenever an agent execution fails."""

    error_code: str = Field(min_length=1)
    category: str = Field(min_length=1)
    message: str = Field(min_length=1)
    retryable: bool = False
    exception_type: str = "RuntimeError"
    details: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _ensure_utc(cls, value: datetime) -> datetime:
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class ExecutionReference(BaseModel):
    """Persistent cross-system execution reference linking tasks, agents, and MDS workflows."""

    execution_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    role: AgentRole
    workflow_id: str | None = None
    mds_stage: WorkflowStage | None = None
    parent_task_id: str | None = None
    child_task_ids: list[str] = Field(default_factory=list)
    persisted_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("persisted_at", mode="before")
    @classmethod
    def _ensure_utc(cls, value: datetime) -> datetime:
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class AgentInstanceRecord(BaseModel):
    """Persisted runtime state of an initialized logical specialist agent."""

    agent_id: str = Field(min_length=1)
    role: AgentRole
    name: str = Field(min_length=1)
    state: AgentRuntimeState = AgentRuntimeState.INITIALIZED
    active_task_id: str | None = None
    total_tasks_executed: int = Field(default=0, ge=0)
    total_failures: int = Field(default=0, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    initialized_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("initialized_at", "updated_at", mode="before")
    @classmethod
    def _ensure_utc(cls, value: datetime) -> datetime:
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class ExecutionEvent(BaseModel):
    """Persisted state transition or lifecycle event for an agent execution."""

    seq: int = Field(default=0, ge=0)
    execution_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    event_type: str = Field(min_length=1)
    from_state: ExecutionTaskState | None = None
    to_state: ExecutionTaskState | None = None
    detail: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("created_at", mode="before")
    @classmethod
    def _ensure_utc(cls, value: datetime) -> datetime:
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class AgentExecutionResult(BaseModel):
    """Structured result emitted by AgentLifecycleManager.execute_task."""

    execution_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    state: ExecutionTaskState
    success: bool
    output_payload: dict[str, Any] | None = None
    evidence_artifacts: list[str] = Field(default_factory=list)
    usage: ExecutionUsage = Field(default_factory=ExecutionUsage)
    error: NormalizedExecutionError | None = None
    retry_decision: RetryDecision | None = None
    duration_seconds: float = Field(default=0.0, ge=0.0)
    completed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("completed_at", mode="before")
    @classmethod
    def _ensure_utc(cls, value: datetime) -> datetime:
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class AgentExecutionRecord(BaseModel):
    """Persisted lifecycle record for a specialist agent task execution."""

    execution_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    role: AgentRole
    title: str = Field(min_length=1)
    objective: str = ""
    workflow_id: str | None = None
    mds_stage: WorkflowStage | None = None
    parent_task_id: str | None = None
    child_task_ids: list[str] = Field(default_factory=list)
    state: ExecutionTaskState = ExecutionTaskState.ASSIGNED
    attempt: int = Field(default=0, ge=0)
    max_retries: int = Field(default=2, ge=0, le=10)
    timeout_seconds: float = Field(default=60.0, gt=0.0)
    deadline: datetime
    input_payload: dict[str, Any] = Field(default_factory=dict)
    output_payload: dict[str, Any] | None = None
    evidence_artifacts: list[str] = Field(default_factory=list)
    usage: ExecutionUsage = Field(default_factory=ExecutionUsage)
    last_error: NormalizedExecutionError | None = None
    retry_history: list[RetryDecision] = Field(default_factory=list)
    cancel_requested: bool = False
    cancel_reason: str | None = None
    recoverable: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None

    @field_validator(
        "deadline", "created_at", "started_at", "updated_at", "completed_at", mode="before"
    )
    @classmethod
    def _ensure_utc(cls, value: datetime | None) -> datetime | None:
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


# ---------------------------------------------------------------------------
# FastAPI Control Plane Request Schemas
# ---------------------------------------------------------------------------


class InitializeAgentRequest(BaseModel):
    """API request payload to initialize a logical specialist agent."""

    agent_id: str = Field(min_length=1)
    role: AgentRole
    name: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class SubmitExecutionTaskRequest(BaseModel):
    """API request payload to assign a contracted task to an initialized agent."""

    task_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    role: AgentRole
    title: str = Field(min_length=1)
    objective: str = ""
    input_schema: TypedContractSchema
    input_payload: dict[str, Any] = Field(default_factory=dict)
    output_schema: TypedContractSchema
    deadline: datetime
    timeout_seconds: float = Field(default=60.0, gt=0.0)
    workflow_id: str | None = None
    mds_stage: WorkflowStage | None = None
    parent_task_id: str | None = None
    tool_scope: ToolPermissionScope | None = None
    owned_paths: list[str] = Field(default_factory=list)
    conflict_policy: ConflictPolicy = ConflictPolicy.FAIL_FAST
    budget: TaskBudget | None = None
    retry_policy: RetryEscalationPolicy | None = None
    required_evidence: list[str] = Field(default_factory=list)
    requires_independent_review: bool | None = None
    recoverable: bool = True


class TransitionTaskStateRequest(BaseModel):
    """API request payload to perform a validated task state transition."""

    target_state: ExecutionTaskState
    detail: str = ""


class CancelExecutionRequest(BaseModel):
    """API request payload to cancel a task execution."""

    reason: str = "cancelled_by_operator"
    cascade_children: bool = True


class RecoverInterruptedRequest(BaseModel):
    """API request payload to recover tasks interrupted in RUNNING state."""

    strategy: Literal["requeue", "fail"] = "requeue"
