"""Pydantic contracts for UI-20 — Agent/Task Detail & Intervention Queue.

Implements Section 9.2 (Agent Detail) and Section 9.5 (Intervention Queue) of
the ENVIOR UI/UX Master Specification while reusing P6-06 Agent Observatory
telemetry models and RBAC primitives.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.rbac import Permission


class ValidationStatus(StrEnum):
    """Outcome of a single validation or verification check on an agent task."""

    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    PENDING = "pending"


class ActionEvidenceKind(StrEnum):
    """Observable action/evidence event kinds (never private chain-of-thought)."""

    DECISION = "decision"
    TOOL_CALL = "tool_call"
    EVIDENCE = "evidence"
    VALIDATION = "validation"
    TIMELINE = "timeline"
    INTERVENTION = "intervention"


class InterventionCategory(StrEnum):
    """Canonical human intervention categories from Section 9.5."""

    ARCHITECTURE_APPROVAL = "architecture_approval"
    DESTRUCTIVE_OR_EXTERNAL_ACTION = "destructive_or_external_action"
    CREDENTIAL_OR_INTEGRATION_SETUP = "credential_or_integration_setup"
    BUDGET_THRESHOLD_OVERRIDE = "budget_threshold_override"
    RISK_WAIVER = "risk_waiver"
    DEPLOYMENT_APPROVAL = "deployment_approval"
    SENSITIVE_DATA_ACCESS = "sensitive_data_access"
    REQUIREMENT_AMBIGUITY = "requirement_ambiguity"


class InterventionImpact(StrEnum):
    """Blast radius / severity classification for a queued intervention."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class InterventionStatus(StrEnum):
    """Lifecycle status of an intervention queue item."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    DEFERRED = "deferred"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


DEFAULT_CATEGORY_PERMISSION: dict[InterventionCategory, Permission] = {
    InterventionCategory.ARCHITECTURE_APPROVAL: Permission.PROJECT_CREATE,
    InterventionCategory.DESTRUCTIVE_OR_EXTERNAL_ACTION: Permission.PLATFORM_ADMINISTER,
    InterventionCategory.CREDENTIAL_OR_INTEGRATION_SETUP: Permission.INFRA_MANAGE,
    InterventionCategory.BUDGET_THRESHOLD_OVERRIDE: Permission.PLATFORM_ADMINISTER,
    InterventionCategory.RISK_WAIVER: Permission.PLATFORM_ADMINISTER,
    InterventionCategory.DEPLOYMENT_APPROVAL: Permission.ENV_DEPLOY,
    InterventionCategory.SENSITIVE_DATA_ACCESS: Permission.SECURITY_READ,
    InterventionCategory.REQUIREMENT_AMBIGUITY: Permission.PROJECT_CREATE,
}


class ValidationResultRecord(BaseModel):
    """Structured validation check attached to an agent execution."""

    check_id: str = Field(min_length=1, max_length=128)
    check_name: str = Field(min_length=1, max_length=255)
    status: ValidationStatus = ValidationStatus.PENDING
    summary: str = Field(default="", max_length=2048)
    evidence_ref: str | None = Field(default=None, max_length=512)
    redaction_applied: bool = False
    verified_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ActionEvidenceItem(BaseModel):
    """Concise observable action/evidence trail item (no private CoT)."""

    item_id: str
    kind: ActionEvidenceKind
    summary: str
    rationale_summary: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    tool_name: str | None = None
    model_used: str | None = None
    status: str = "recorded"
    redaction_applied: bool = False
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AgentTaskMetadata(BaseModel):
    """Extended Section 9.2 metadata layered on top of an AgentAssignment."""

    assignment_id: str = Field(min_length=1, max_length=128)
    agent_version: str = Field(default="1.0.0", min_length=1, max_length=64)
    task_objective: str = Field(default="", max_length=2048)
    accepted_inputs: dict[str, Any] = Field(default_factory=dict)
    parent_workflow_id: str | None = Field(default=None, max_length=128)
    ended_at: datetime | None = None
    validation_results: list[ValidationResultRecord] = Field(default_factory=list)
    redaction_applied: bool = False


class InterventionOption(BaseModel):
    """Selectable decision option presented in the Intervention Queue."""

    option_id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=1024)
    consequences: str = Field(default="", max_length=1024)
    is_recommended: bool = False


class InterventionAuditEntry(BaseModel):
    """Immutable audit trail entry for an intervention item."""

    entry_id: str
    action: str
    actor: str
    actor_role: str
    decision: str | None = None
    chosen_option_id: str | None = None
    note: str = ""
    authorized: bool = True
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class InterventionItem(BaseModel):
    """Centralized human decision item in the Section 9.5 Intervention Queue."""

    intervention_id: str = Field(min_length=1, max_length=128)
    assignment_id: str | None = Field(default=None, max_length=128)
    workflow_id: str | None = Field(default=None, max_length=128)
    category: InterventionCategory
    title: str = Field(min_length=1, max_length=255)
    impact: InterventionImpact = InterventionImpact.MEDIUM
    impact_summary: str = Field(default="", max_length=1024)
    reason: str = Field(min_length=1, max_length=2048)
    evidence: list[str] = Field(default_factory=list)
    options: list[InterventionOption] = Field(default_factory=list)
    consequences: str = Field(default="", max_length=2048)
    requester: str = Field(default="agent", min_length=1, max_length=128)
    required_permission: Permission
    status: InterventionStatus = InterventionStatus.PENDING
    chosen_option_id: str | None = None
    resolved_by: str | None = None
    resolved_by_role: str | None = None
    resolution_note: str | None = None
    redaction_applied: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime | None = None
    resolved_at: datetime | None = None
    audit_trail: list[InterventionAuditEntry] = Field(default_factory=list)


class AgentTaskDetailView(BaseModel):
    """Complete Section 9.2 Agent/Task Detail payload for a single execution."""

    assignment_id: str
    agent_id: str
    role: str
    agent_version: str
    task_title: str
    task_objective: str
    current_task: str
    accepted_inputs: dict[str, Any] = Field(default_factory=dict)
    model_used: str | None = None
    tools_used: list[str] = Field(default_factory=list)
    started_at: datetime
    ended_at: datetime | None = None
    duration_seconds: float = 0.0
    status: str
    outputs: list[str] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    validation_results: list[ValidationResultRecord] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    retry_state: dict[str, Any] = Field(default_factory=dict)
    budget: dict[str, Any] = Field(default_factory=dict)
    approval_state: str
    approval_requests: list[dict[str, Any]] = Field(default_factory=list)
    interventions: list[InterventionItem] = Field(default_factory=list)
    parent_workflow_id: str | None = None
    dependencies: list[str] = Field(default_factory=list)
    dependent_tasks: list[str] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    action_evidence_trail: list[ActionEvidenceItem] = Field(default_factory=list)
    supports_pause: bool = True
    supports_cancel: bool = True
    private_chain_of_thought_exposed: bool = False
    telemetry_source: str = "real_workflow_telemetry"
    simulated_telemetry: bool = False


class InterventionQueueSummary(BaseModel):
    """Aggregated view of the centralized Intervention Queue."""

    total_items: int
    pending_count: int
    approved_count: int
    rejected_count: int
    deferred_count: int
    expired_count: int
    critical_pending_count: int
    by_category: dict[str, int] = Field(default_factory=dict)
    server_side_rbac_enforced: bool = True
    items: list[InterventionItem] = Field(default_factory=list)
