"""Data models for PR IA-20 — Autonomy and Approval Manager."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class AutonomyMode(StrEnum):
    """Configurable autonomy operating modes for agents."""

    GUIDED = "guided"
    SUPERVISED_AUTONOMOUS = "supervised_autonomous"
    TRUSTED_AUTONOMOUS = "trusted_autonomous"


class RiskLevel(StrEnum):
    """Risk classification for operations and tools."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


RISK_LEVEL_ORDER: dict[RiskLevel, int] = {
    RiskLevel.LOW: 0,
    RiskLevel.MEDIUM: 1,
    RiskLevel.HIGH: 2,
    RiskLevel.CRITICAL: 3,
}


class RuleAction(StrEnum):
    """Outcome action for an operation approval rule."""

    ALLOW = "allow"
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"


class ApprovalQueueStatus(StrEnum):
    """Lifecycle status of an approval queue item."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class AuthorizationOutcome(StrEnum):
    """Decision returned when evaluating an agent operation."""

    ALLOW = "allow"
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"


class BudgetLimitConfig(BaseModel):
    """Hard budget and usage limits enforced independently of agent prompts."""

    max_cost_usd: float = Field(default=10.0, ge=0.0)
    max_tokens: int = Field(default=500_000, ge=0)
    max_operations: int = Field(default=500, ge=0)
    approval_threshold_usd: float = Field(default=1.0, ge=0.0)


class BudgetUsage(BaseModel):
    """Tracked cumulative budget usage for a project or agent."""

    spent_cost_usd: float = Field(default=0.0, ge=0.0)
    spent_tokens: int = Field(default=0, ge=0)
    executed_operations: int = Field(default=0, ge=0)


class ProjectAutonomySettings(BaseModel):
    """Project-level autonomy configuration."""

    project_id: str
    mode: AutonomyMode = AutonomyMode.SUPERVISED_AUTONOMOUS
    budget_limits: BudgetLimitConfig = Field(default_factory=BudgetLimitConfig)
    require_approval_for_sensitive: bool = True
    allowed_agents: list[str] = Field(default_factory=list)
    blocked_tools: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_by: str = "system"


class AgentPermissionPolicy(BaseModel):
    """Agent-level permission policy."""

    agent_id: str
    project_id: str | None = None
    allowed_operations: list[str] = Field(default_factory=list)
    denied_operations: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    denied_tools: list[str] = Field(default_factory=list)
    max_risk_level: RiskLevel = RiskLevel.HIGH
    budget_limits: BudgetLimitConfig | None = None


class ToolPermissionPolicy(BaseModel):
    """Tool-level permission policy."""

    tool_name: str
    project_id: str | None = None
    enabled: bool = True
    risk_level: RiskLevel = RiskLevel.LOW
    requires_approval: bool = False
    allowed_agents: list[str] = Field(default_factory=list)
    denied_agents: list[str] = Field(default_factory=list)
    max_calls_per_project: int | None = Field(default=None, ge=1)


class OperationApprovalRule(BaseModel):
    """Configurable rule matching operations/tools to allow, require approval, or deny."""

    rule_id: str
    name: str
    project_id: str | None = None
    operation_pattern: str = "*"
    tool_pattern: str = "*"
    min_risk_level: RiskLevel = RiskLevel.LOW
    min_cost_usd: float = Field(default=0.0, ge=0.0)
    action: RuleAction = RuleAction.REQUIRE_APPROVAL
    priority: int = Field(default=100, ge=0)
    enabled: bool = True


class OperationRequest(BaseModel):
    """An operation requested by an agent that must be evaluated before execution."""

    project_id: str
    agent_id: str
    operation: str
    tool_name: str | None = None
    risk_level: RiskLevel = RiskLevel.LOW
    sensitive: bool = False
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    estimated_tokens: int = Field(default=0, ge=0)
    approval_request_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ApprovalQueueItem(BaseModel):
    """An approval request stored in the approval queue."""

    request_id: str
    project_id: str
    agent_id: str
    operation: str
    tool_name: str | None = None
    risk_level: RiskLevel = RiskLevel.MEDIUM
    sensitive: bool = False
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    estimated_tokens: int = Field(default=0, ge=0)
    reason: str
    status: ApprovalQueueStatus = ApprovalQueueStatus.PENDING
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime | None = None
    decided_at: datetime | None = None
    decided_by: str | None = None
    decided_role: str | None = None
    decision_note: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class ApprovalHistoryEntry(BaseModel):
    """Immutable audit record of an approval or enforcement event."""

    event_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    event_type: str
    project_id: str
    agent_id: str
    operation: str
    tool_name: str | None = None
    request_id: str | None = None
    actor_id: str | None = None
    actor_role: str | None = None
    outcome: str
    reason: str = ""


class AuthorizationDecision(BaseModel):
    """Result of evaluating an operation against autonomy, permission, rule, and budget policies."""

    outcome: AuthorizationOutcome
    allowed: bool
    reason: str
    mode: AutonomyMode
    approval_request_id: str | None = None
    matched_rule_id: str | None = None
    budget_remaining_usd: float | None = None
