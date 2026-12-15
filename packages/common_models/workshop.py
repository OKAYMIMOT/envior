"""UI-10 — Workshop typed data contracts.

Reuses L3-verified ENVIOR capability schemas (`instructor-data-models`,
`openai-swarm-data-models`, `qdrant-client-data-models`,
`stripe-python-api-subsystem`) for implementation coordination, dependency-ordered
task execution, agent assignments, code diff access, build/test runs, budget
tracking, and human approvals.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class WorkshopTaskStatus(StrEnum):
    """Distinct execution states required by Master Spec Section 7.4."""

    QUEUED = "queued"
    RUNNING = "running"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    PAUSED = "paused"
    FAILED = "failed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


class WorkshopControlAction(StrEnum):
    """Supported backend execution control actions."""

    START = "start"
    PAUSE = "pause"
    RESUME = "resume"
    CANCEL = "cancel"
    RERUN = "rerun"


class WorkshopExperienceMode(StrEnum):
    """Progressive disclosure mode sharing one canonical project state."""

    GUIDED = "guided"
    BUILDER = "builder"
    EXPERT = "expert"


class BuildTestRunKind(StrEnum):
    """Kind of verification or compilation run triggered from Workshop."""

    BUILD = "build"
    TEST = "test"


class BuildTestRunStatus(StrEnum):
    """Truthful build/test execution status (NOT_RUN is never PASS)."""

    NOT_RUN = "not_run"
    RUNNING = "running"
    PASS = "pass"
    FAIL = "fail"
    CANCELLED = "cancelled"


class ApprovalDecision(StrEnum):
    """Human approval queue decision state."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class AgentAssignment(BaseModel):
    """Agent assignment and role metadata for a Workshop task."""

    agent_id: str = Field(..., min_length=1, max_length=120)
    role: str = Field(..., min_length=1, max_length=120)
    description: str = ""
    model_name: str = Field(default="gemini-hydrogen-low", max_length=120)
    tools: list[str] = Field(default_factory=list)
    backend_run_id: str | None = None
    is_backend_active: bool = False


class FileDiffRef(BaseModel):
    """Affected file/module reference with explicit code diff availability."""

    path: str = Field(..., min_length=1, max_length=400)
    module: str = Field(default="core", max_length=160)
    change_type: str = Field(default="modified", max_length=40)
    additions: int = Field(default=0, ge=0)
    deletions: int = Field(default=0, ge=0)
    diff_supported: bool = True
    diff_preview: str | None = None
    unavailable_reason: str | None = None


class WorkshopBlocker(BaseModel):
    """Explicit execution blocker attached to a Workshop task."""

    blocker_id: str = Field(..., min_length=1, max_length=120)
    task_id: str = Field(..., min_length=1, max_length=120)
    reason: str = Field(..., min_length=1, max_length=500)
    severity: str = Field(default="blocking", max_length=40)
    resolution_hint: str = ""


class WorkshopApprovalItem(BaseModel):
    """Human-in-the-loop approval item queued in Workshop."""

    approval_id: str = Field(..., min_length=1, max_length=120)
    task_id: str = Field(..., min_length=1, max_length=120)
    title: str = Field(..., min_length=1, max_length=240)
    risk_level: str = Field(default="medium", max_length=40)
    requested_by: str = Field(default="system", max_length=120)
    status: ApprovalDecision = ApprovalDecision.PENDING
    decided_by: str | None = None
    rationale: str = ""
    decided_at: str | None = None


class WorkshopTask(BaseModel):
    """Single implementation task coordinated in the Workshop."""

    task_id: str = Field(..., min_length=1, max_length=120)
    requirement_id: str = Field(default="REQ-001", max_length=120)
    title: str = Field(..., min_length=1, max_length=240)
    description: str = ""
    status: WorkshopTaskStatus = WorkshopTaskStatus.QUEUED
    depends_on: list[str] = Field(default_factory=list)
    agent: AgentAssignment | None = None
    affected_files: list[FileDiffRef] = Field(default_factory=list)
    blockers: list[WorkshopBlocker] = Field(default_factory=list)
    supported_controls: list[WorkshopControlAction] = Field(default_factory=list)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    actual_cost_usd: float = Field(default=0.0, ge=0.0)
    backend_run_id: str | None = None
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class WorkshopDependencyEdge(BaseModel):
    """Directed dependency edge in the Workshop task graph."""

    source_task_id: str
    target_task_id: str
    satisfied: bool = False


class WorkshopBudgetSummary(BaseModel):
    """Cost and budget telemetry for the project Workshop."""

    budget_limit_usd: float = Field(default=25.0, ge=0.0)
    spent_usd: float = Field(default=0.0, ge=0.0)
    remaining_usd: float = Field(default=25.0, ge=0.0)
    token_count: int = Field(default=0, ge=0)
    over_budget: bool = False
    currency: str = "USD"


class BuildTestRunRecord(BaseModel):
    """Recorded build or test run with honest execution status."""

    run_id: str = Field(..., min_length=1, max_length=120)
    kind: BuildTestRunKind
    status: BuildTestRunStatus = BuildTestRunStatus.NOT_RUN
    command: str = ""
    exit_code: int | None = None
    started_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    finished_at: str | None = None
    summary: str = ""


class WorkshopWorkspace(BaseModel):
    """Canonical Workshop view model for a project."""

    project_id: str = Field(..., min_length=1, max_length=120)
    project_name: str = Field(default="ENVIOR Project", max_length=240)
    experience_mode: WorkshopExperienceMode = WorkshopExperienceMode.BUILDER
    tasks: list[WorkshopTask] = Field(default_factory=list)
    dependency_order: list[str] = Field(default_factory=list)
    dependency_edges: list[WorkshopDependencyEdge] = Field(default_factory=list)
    approvals: list[WorkshopApprovalItem] = Field(default_factory=list)
    build_test_runs: list[BuildTestRunRecord] = Field(default_factory=list)
    budget: WorkshopBudgetSummary = Field(default_factory=WorkshopBudgetSummary)
    active_agent_count: int = Field(default=0, ge=0)
    simulated: bool = False
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class CreateWorkshopTaskRequest(BaseModel):
    """Request to add a requirement-linked task to the Workshop plan."""

    task_id: str = Field(..., min_length=1, max_length=120)
    requirement_id: str = Field(default="REQ-001", max_length=120)
    title: str = Field(..., min_length=1, max_length=240)
    description: str = ""
    depends_on: list[str] = Field(default_factory=list)
    requires_approval: bool = False
    approval_risk_level: str = Field(default="medium", max_length=40)
    agent_id: str | None = None
    agent_role: str = "Implementation Builder"
    agent_description: str = ""
    model_name: str = "gemini-hydrogen-low"
    tools: list[str] = Field(default_factory=list)
    affected_files: list[FileDiffRef] = Field(default_factory=list)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class TaskControlRequest(BaseModel):
    """Request to invoke a supported execution control on a Workshop task."""

    action: WorkshopControlAction
    actor: str = Field(default="operator", max_length=120)
    backend_run_id: str | None = None
    actual_cost_usd: float | None = Field(default=None, ge=0.0)
    tokens_used: int = Field(default=0, ge=0)
    complete_immediately: bool = False
    fail_reason: str | None = None


class ApprovalDecisionRequest(BaseModel):
    """Human decision for a queued Workshop approval item."""

    decision: ApprovalDecision
    actor: str = Field(..., min_length=1, max_length=120)
    rationale: str = Field(default="", max_length=1000)


class TriggerBuildTestRequest(BaseModel):
    """Trigger or record a build/test execution run from Workshop."""

    kind: BuildTestRunKind
    command: str = Field(default="pytest -q", max_length=400)
    status: BuildTestRunStatus = BuildTestRunStatus.RUNNING
    exit_code: int | None = None
    summary: str = ""


class UpdateWorkshopBudgetRequest(BaseModel):
    """Update the project Workshop budget limit."""

    budget_limit_usd: float = Field(..., ge=0.0)
