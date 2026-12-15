"""P7-04 — Agent contracts and role specialization Pydantic data models.

Defines typed task input/output contracts, tool permission scopes, file ownership
and conflict policies, budget/deadline envelopes, retry/escalation policies,
handoff validation schemas, and independent review verdicts.

Reuses existing ENVIOR models from `packages.agent_orchestration.task_assignment`
and `packages.common_models.permission_boundaries`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from packages.agent_orchestration.task_assignment import ExecutionUsage, TaskBudget
from packages.common_models.permission_boundaries import Capability


class AgentRole(StrEnum):
    """Canonical specialist agent roles (Roadmap §3.12 — no agent sprawl)."""

    PRODUCT_ANALYST = "product_analyst"
    RESEARCH_EVIDENCE_ANALYST = "research_evidence_analyst"
    REPO_REVERSE_ENGINEER = "repo_reverse_engineer"
    REQUIREMENTS_ENGINEER = "requirements_engineer"
    ARCHITECT = "architect"
    DATA_SCHEMA_ENGINEER = "data_schema_engineer"
    BACKEND_ENGINEER = "backend_engineer"
    FRONTEND_UX_ENGINEER = "frontend_ux_engineer"
    INTEGRATION_ENGINEER = "integration_engineer"
    TEST_ENGINEER = "test_engineer"
    SECURITY_REVIEWER = "security_reviewer"
    PERFORMANCE_RELIABILITY_ENGINEER = "performance_reliability_engineer"
    RELEASE_OPS_ENGINEER = "release_ops_engineer"
    INDEPENDENT_VERIFIER = "independent_verifier"


class FieldType(StrEnum):
    """Supported primitive and container types for typed task contracts."""

    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    LIST = "list"
    OBJECT = "object"
    ANY = "any"


class TypedFieldSpec(BaseModel):
    """Schema specification for a single typed input or output field."""

    name: str = Field(min_length=1)
    field_type: FieldType = FieldType.STRING
    required: bool = True
    description: str = ""
    allowed_values: list[Any] | None = None
    min_value: float | None = None
    max_value: float | None = None
    min_length: int | None = Field(default=None, ge=0)


class TypedContractSchema(BaseModel):
    """Typed schema for validating task inputs or agent outputs."""

    schema_name: str = Field(min_length=1)
    schema_version: str = "1.0"
    fields: list[TypedFieldSpec] = Field(default_factory=list)
    strict: bool = True


class ToolPermissionScope(BaseModel):
    """Explicit least-privilege tool, action, capability, and path boundaries."""

    allowed_tools: list[str] = Field(default_factory=list)
    denied_tools: list[str] = Field(default_factory=list)
    allowed_actions: list[str] = Field(default_factory=list)
    allowed_capabilities: list[Capability] = Field(default_factory=list)
    denied_capabilities: list[Capability] = Field(
        default_factory=lambda: [
            Capability.EXECUTE_HOST_SHELL,
            Capability.MANAGE_SECRETS,
            Capability.ADMINISTER_PLATFORM,
        ]
    )
    allow_write: bool = False
    allow_network: bool = False
    allowed_path_prefixes: list[str] = Field(default_factory=list)
    protected_path_prefixes: list[str] = Field(
        default_factory=lambda: [
            ".git/",
            ".env",
            "secrets/",
            "apps/control-plane/app/auth.py",
            "packages/common_models/permission_boundaries.py",
            "packages/common_models/rbac.py",
            "workers/intelligence/model_routing.py",
        ]
    )


class ConflictPolicy(StrEnum):
    """Policy applied when two active tasks claim overlapping file ownership."""

    FAIL_FAST = "fail_fast"
    ESCALATE = "escalate"
    QUEUE = "queue"


class FileOwnershipClaim(BaseModel):
    """Ownership claim over a file or path prefix by an active agent task."""

    task_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    role: AgentRole
    paths: list[str] = Field(default_factory=list)
    exclusive: bool = True
    conflict_policy: ConflictPolicy = ConflictPolicy.FAIL_FAST
    claimed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class FileConflict(BaseModel):
    """Detected file ownership overlap between two agent tasks."""

    requested_path: str
    conflicting_path: str
    owning_task_id: str
    owning_agent_id: str
    policy_applied: ConflictPolicy
    resolution: Literal["blocked", "escalated", "queued"]


class RetryEscalationPolicy(BaseModel):
    """Bounded retry and escalation policy for agent task failures."""

    max_retries: int = Field(default=2, ge=0, le=10)
    backoff_seconds: float = Field(default=5.0, ge=0.0)
    backoff_multiplier: float = Field(default=2.0, ge=1.0)
    retryable_categories: list[str] = Field(
        default_factory=lambda: ["transient_error", "timeout", "rate_limit", "validation_retry"]
    )
    immediate_escalation_categories: list[str] = Field(
        default_factory=lambda: [
            "permission_violation",
            "security_violation",
            "budget_exceeded",
            "file_conflict",
        ]
    )
    escalation_target: str = "architect"
    require_human_on_exhaustion: bool = True


class RetryOutcome(StrEnum):
    """Deterministic outcome after evaluating an agent failure."""

    RETRY = "retry"
    ESCALATE = "escalate"
    ABORT = "abort"


class RetryDecision(BaseModel):
    """Recorded retry or escalation decision for a failed attempt."""

    task_id: str
    attempt_number: int = Field(ge=1)
    error_category: str
    error_message: str
    outcome: RetryOutcome
    next_backoff_seconds: float = 0.0
    escalate_to: str | None = None
    requires_human_approval: bool = False
    decided_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RoleSpecification(BaseModel):
    """Canonical definition of a specialist agent role and its default bounds."""

    role: AgentRole
    title: str
    description: str
    default_scope: ToolPermissionScope
    default_budget: TaskBudget
    default_retry_policy: RetryEscalationPolicy
    can_independently_verify: bool = False
    requires_independent_review: bool = True


class TaskLifecycleStatus(StrEnum):
    """Lifecycle states for a contracted agent task."""

    ASSIGNED = "assigned"
    RUNNING = "running"
    COMPLETED_UNVERIFIED = "completed_unverified"
    VERIFIED = "verified"
    CHANGES_REQUESTED = "changes_requested"
    FAILED = "failed"
    ESCALATED = "escalated"
    REJECTED = "rejected"


class AgentTaskContract(BaseModel):
    """Complete bounded execution contract for a specialist agent task."""

    task_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    role: AgentRole
    title: str = Field(min_length=1)
    input_schema: TypedContractSchema
    input_payload: dict[str, Any] = Field(default_factory=dict)
    output_schema: TypedContractSchema
    tool_scope: ToolPermissionScope
    owned_paths: list[str] = Field(default_factory=list)
    conflict_policy: ConflictPolicy = ConflictPolicy.FAIL_FAST
    budget: TaskBudget
    deadline: datetime
    retry_policy: RetryEscalationPolicy = Field(default_factory=RetryEscalationPolicy)
    definition_of_done: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    requires_independent_review: bool = True
    status: TaskLifecycleStatus = TaskLifecycleStatus.ASSIGNED
    attempts: int = Field(default=0, ge=0)
    output_payload: dict[str, Any] | None = None
    evidence_artifacts: list[str] = Field(default_factory=list)
    usage: ExecutionUsage = Field(default_factory=ExecutionUsage)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("deadline", "created_at", mode="before")
    @classmethod
    def _ensure_utc(cls, value: datetime) -> datetime:
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class AgentHandoff(BaseModel):
    """Structured handoff from a producer agent task to a consumer agent task."""

    handoff_id: str = Field(min_length=1)
    from_task_id: str = Field(min_length=1)
    from_agent_id: str = Field(min_length=1)
    from_role: AgentRole
    to_task_id: str = Field(min_length=1)
    to_agent_id: str = Field(min_length=1)
    to_role: AgentRole
    payload: dict[str, Any] = Field(default_factory=dict)
    evidence_refs: list[str] = Field(default_factory=list)
    transfer_file_ownership: bool = False
    summary: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class HandoffValidationResult(BaseModel):
    """Result of validating an agent-to-agent handoff."""

    handoff_id: str
    valid: bool
    errors: list[str] = Field(default_factory=list)
    transferred_paths: list[str] = Field(default_factory=list)
    validated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReviewStatus(StrEnum):
    """Verdict emitted by an independent review role."""

    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    REJECTED = "rejected"


class IndependentReviewRequest(BaseModel):
    """Request submitted by an independent verifier or security reviewer."""

    review_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    reviewer_agent_id: str = Field(min_length=1)
    reviewer_role: AgentRole
    status: ReviewStatus
    findings: list[str] = Field(default_factory=list)
    verified_evidence_refs: list[str] = Field(default_factory=list)
    notes: str = ""


class IndependentReviewVerdict(BaseModel):
    """Recorded independent review verdict enforcing separation of duties."""

    review_id: str
    task_id: str
    author_agent_id: str
    reviewer_agent_id: str
    reviewer_role: AgentRole
    status: ReviewStatus
    findings: list[str] = Field(default_factory=list)
    verified_evidence_refs: list[str] = Field(default_factory=list)
    notes: str = ""
    reviewed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ToolAuthorizationRequest(BaseModel):
    """API request payload for authorizing a tool invocation under a contract."""

    tool: str = Field(min_length=1)
    action: str = Field(min_length=1)
    capability: Capability | None = None
    target_path: str | None = None
    is_write: bool = False
    uses_network: bool = False


class TaskCompletionRequest(BaseModel):
    """API request payload for submitting typed agent output and usage."""

    output_payload: dict[str, Any] = Field(default_factory=dict)
    usage: ExecutionUsage = Field(default_factory=ExecutionUsage)
    evidence_artifacts: list[str] = Field(default_factory=list)


class TaskFailureRequest(BaseModel):
    """API request payload for evaluating retry/escalation on a task failure."""

    error_category: str = Field(min_length=1)
    error_message: str = Field(min_length=1)


class CreateContractRequest(BaseModel):
    """API request payload for creating a bounded agent task contract."""

    task_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    role: AgentRole
    title: str = Field(min_length=1)
    input_schema: TypedContractSchema
    input_payload: dict[str, Any] = Field(default_factory=dict)
    output_schema: TypedContractSchema
    deadline: datetime
    tool_scope: ToolPermissionScope | None = None
    owned_paths: list[str] = Field(default_factory=list)
    conflict_policy: ConflictPolicy = ConflictPolicy.FAIL_FAST
    budget: TaskBudget | None = None
    retry_policy: RetryEscalationPolicy | None = None
    definition_of_done: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    requires_independent_review: bool | None = None
