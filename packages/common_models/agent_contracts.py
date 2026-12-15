"""P7-04 — Agent contracts and role specialization Pydantic data models.

Defines typed task input/output contracts, tool permission scopes, file ownership
and conflict policies, budget/deadline envelopes, retry/escalation policies,
handoff validation schemas, and independent review verdicts.

Reuses existing ENVIOR models from `packages.agent_orchestration.task_assignment`
and `packages.common_models.permission_boundaries`.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from packages.agent_orchestration.task_assignment import ExecutionUsage, TaskBudget
from packages.common_models.permission_boundaries import Capability
from workers.intelligence.model_routing import ALLOWED_REMOTE_MODELS, validate_remote_model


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


# ---------------------------------------------------------------------------
# PR IA-02 — Standardized Agent Contract System models
# ---------------------------------------------------------------------------

_SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_AGENT_ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
_PROHIBITED_AGENT_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        Capability.EXECUTE_HOST_SHELL,
        Capability.MANAGE_SECRETS,
        Capability.ADMINISTER_PLATFORM,
    }
)


class CoreAgentRole(StrEnum):
    """Canonical 11 logical agent roles (Shared Intelligence Runtime §5.1)."""

    ORCHESTRATOR = "orchestrator"
    ARCHITECT = "architect"
    RESEARCHER = "researcher"
    REPOSITORY_ANALYST = "repository_analyst"
    ENGINEER = "engineer"
    DEBUGGER = "debugger"
    TESTER = "tester"
    SECURITY_REVIEWER = "security_reviewer"
    QUALITY_REVIEWER = "quality_reviewer"
    LIBRARIAN = "librarian"
    EVALUATOR = "evaluator"


class ExecutionTier(StrEnum):
    """Four-tier execution policy (Shared Intelligence Runtime §3.3)."""

    TIER_0_DETERMINISTIC = "tier_0_deterministic"
    TIER_1_QWEN_SMALL = "tier_1_qwen_small"
    TIER_2_QWEN_STRONG = "tier_2_qwen_strong"
    TIER_3_ESCALATION = "tier_3_escalation"


class MemoryIsolationLevel(StrEnum):
    """Isolation scope for agent memory access."""

    TASK = "task"
    WORKFLOW = "workflow"
    PROJECT = "project"
    SHARED_READ_ONLY = "shared_read_only"


class MemoryScopePolicy(BaseModel):
    """Bounded memory read/write namespaces and context constraints for an agent."""

    read_namespaces: list[str] = Field(default_factory=list)
    write_namespaces: list[str] = Field(default_factory=list)
    isolation_level: MemoryIsolationLevel = MemoryIsolationLevel.WORKFLOW
    max_context_tokens: int = Field(default=16_000, ge=512, le=262_144)
    redact_secrets: bool = True
    allow_cross_project_read: bool = False


class ModelExecutionPolicy(BaseModel):
    """Model selection and escalation bounds (Qwen local family + ENVIOR remote allowlist)."""

    preferred_tier: ExecutionTier = ExecutionTier.TIER_1_QWEN_SMALL
    local_model_family: str = "qwen"
    preferred_local_models: list[str] = Field(default_factory=lambda: ["qwen2.5-coder:7b"])
    allow_remote_escalation: bool = False
    allowed_remote_models: list[str] = Field(default_factory=list)
    require_structured_output: bool = True
    require_tool_calling: bool = False
    max_escalation_tier: ExecutionTier = ExecutionTier.TIER_2_QWEN_STRONG

    @field_validator("local_model_family")
    @classmethod
    def _enforce_qwen_local_family(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized != "qwen":
            raise ValueError(
                f"Unsupported local model family '{value}'. "
                "Only 'qwen' is permitted as the local model family."
            )
        return normalized

    @field_validator("allowed_remote_models")
    @classmethod
    def _enforce_remote_allowlist(cls, models: list[str]) -> list[str]:
        for model_name in models:
            validate_remote_model(model_name)
        return models

    @model_validator(mode="after")
    def _check_escalation_consistency(self) -> ModelExecutionPolicy:
        if self.allow_remote_escalation and not self.allowed_remote_models:
            raise ValueError(
                "allowed_remote_models must be non-empty when allow_remote_escalation is True "
                f"(permitted: {sorted(ALLOWED_REMOTE_MODELS)})."
            )
        if not self.allow_remote_escalation and self.allowed_remote_models:
            raise ValueError(
                "allowed_remote_models must be empty when allow_remote_escalation is False."
            )
        return self


class TimeoutPolicy(BaseModel):
    """Soft, hard, and per-tool execution timeout limits."""

    soft_timeout_seconds: float = Field(default=120.0, gt=0.0)
    hard_timeout_seconds: float = Field(default=300.0, gt=0.0)
    per_tool_timeout_seconds: float = Field(default=60.0, gt=0.0)
    on_timeout: Literal["retry", "escalate", "cancel", "fail"] = "escalate"

    @model_validator(mode="after")
    def _validate_bounds(self) -> TimeoutPolicy:
        if self.soft_timeout_seconds > self.hard_timeout_seconds:
            raise ValueError("soft_timeout_seconds cannot exceed hard_timeout_seconds.")
        if self.per_tool_timeout_seconds > self.hard_timeout_seconds:
            raise ValueError("per_tool_timeout_seconds cannot exceed hard_timeout_seconds.")
        return self


class QualityCriteria(BaseModel):
    """Structured quality gates and independent verification requirements."""

    min_confidence: float = Field(default=0.70, ge=0.0, le=1.0)
    required_evidence_types: list[str] = Field(default_factory=list)
    requires_independent_verification: bool = True
    can_independently_verify: bool = False
    enforce_strict_output_schema: bool = True
    acceptance_checks: list[str] = Field(default_factory=list)


class StandardAgentContract(BaseModel):
    """Machine-readable, versioned agent definition contract (PR IA-02 / Spec §5.2)."""

    agent_id: str = Field(min_length=2)
    name: str = Field(min_length=1)
    role: CoreAgentRole
    description: str = Field(min_length=1)
    objectives: list[str] = Field(min_length=1)
    input_schema: TypedContractSchema
    output_schema: TypedContractSchema
    allowed_tools: list[str] = Field(default_factory=list)
    permissions: ToolPermissionScope
    memory_scope: MemoryScopePolicy = Field(default_factory=MemoryScopePolicy)
    model_policy: ModelExecutionPolicy = Field(default_factory=ModelExecutionPolicy)
    budget_policy: TaskBudget = Field(
        default_factory=lambda: TaskBudget(
            max_tokens=32_000,
            max_cost_usd=0.50,
            max_steps=25,
            max_duration_seconds=300.0,
        )
    )
    timeout_policy: TimeoutPolicy = Field(default_factory=TimeoutPolicy)
    quality_criteria: QualityCriteria = Field(default_factory=QualityCriteria)
    failure_policy: RetryEscalationPolicy = Field(default_factory=RetryEscalationPolicy)
    version: str = "1.0.0"
    legacy_role: AgentRole | None = None
    discovery_system: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("agent_id")
    @classmethod
    def _validate_agent_id(cls, value: str) -> str:
        if not _AGENT_ID_RE.match(value):
            raise ValueError(
                f"Invalid agent_id '{value}'. Must match ^[a-z][a-z0-9_.-]{{1,63}}$."
            )
        return value

    @field_validator("version")
    @classmethod
    def _validate_semver(cls, value: str) -> str:
        if not _SEMVER_RE.match(value):
            raise ValueError(
                f"Invalid contract version '{value}'. Expected semantic version MAJOR.MINOR.PATCH."
            )
        return value

    @field_validator("objectives")
    @classmethod
    def _validate_objectives(cls, values: list[str]) -> list[str]:
        cleaned = [v.strip() for v in values if v and v.strip()]
        if not cleaned:
            raise ValueError("objectives must contain at least one non-empty objective.")
        return cleaned

    @model_validator(mode="after")
    def _validate_security_and_tool_consistency(self) -> StandardAgentContract:
        # 1. Prohibited capabilities must never be granted.
        prohibited = [
            c.value
            for c in self.permissions.allowed_capabilities
            if c in _PROHIBITED_AGENT_CAPABILITIES
        ]
        if prohibited:
            raise ValueError(
                f"Agent '{self.agent_id}' cannot be granted prohibited capabilities: {sorted(prohibited)}."
            )

        # 2. Denied tools cannot appear in allowed_tools or permissions.allowed_tools.
        denied = set(self.permissions.denied_tools)
        overlap = sorted(set(self.allowed_tools) & denied)
        if overlap:
            raise ValueError(
                f"Agent '{self.agent_id}' allowed_tools conflict with denied_tools: {overlap}."
            )
        scope_overlap = sorted(set(self.permissions.allowed_tools) & denied)
        if scope_overlap:
            raise ValueError(
                f"Agent '{self.agent_id}' permissions.allowed_tools conflict with denied_tools: {scope_overlap}."
            )

        # 3. Contract allowed_tools must be a subset of permissions.allowed_tools when scope lists tools.
        if self.permissions.allowed_tools:
            out_of_scope = sorted(set(self.allowed_tools) - set(self.permissions.allowed_tools))
            if out_of_scope:
                raise ValueError(
                    f"Agent '{self.agent_id}' allowed_tools exceed permissions.allowed_tools: {out_of_scope}."
                )

        # 4. Agents cannot verify their own work unless explicitly designated as independent verifiers,
        #    and even then verification of own tasks is blocked at runtime.
        if (
            self.quality_criteria.can_independently_verify
            and self.role
            not in {
                CoreAgentRole.SECURITY_REVIEWER,
                CoreAgentRole.QUALITY_REVIEWER,
                CoreAgentRole.EVALUATOR,
            }
        ):
            raise ValueError(
                f"Role '{self.role.value}' is not permitted to hold can_independently_verify=True."
            )
        return self


class ContractPayloadValidationRequest(BaseModel):
    """API request payload for validating an agent input or output against its contract."""

    payload: dict[str, Any] = Field(default_factory=dict)
    version: str | None = None


class ContractPayloadValidationResponse(BaseModel):
    """Result of validating an agent input or output payload."""

    agent_id: str
    version: str
    direction: Literal["input", "output"]
    valid: bool
    errors: list[str] = Field(default_factory=list)
