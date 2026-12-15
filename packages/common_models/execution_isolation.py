"""Canonical schemas for PR IA-14 — Execution Isolation and Permission Enforcement.

Reuses ENVIOR's existing L3-verified capability metadata and security primitives from:
- ``packages.common_models.permission_boundaries``
- ``packages.common_models.runtime_isolation``
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.permission_boundaries import (
    ActorType,
    Capability,
    PermissionBoundary,
    default_boundary_for,
)
from packages.common_models.runtime_isolation import (
    L3_VERIFIED_CAPABILITIES,
    EgressDecision,
    EgressPolicy,
    ResourceQuotaPolicy,
)

__all__ = [
    "ActorType",
    "AgentExecutionPolicy",
    "ApprovalDecision",
    "ApprovalRequest",
    "ApprovalStatus",
    "AuditEventType",
    "Capability",
    "CredentialIsolationPolicy",
    "EgressDecision",
    "EgressPolicy",
    "ExecutionAuditEntry",
    "IsolatedExecutionRequest",
    "IsolatedExecutionResponse",
    "L3_VERIFIED_CAPABILITIES",
    "PermissionBoundary",
    "ResourceQuotaPolicy",
    "SensitiveActionType",
    "WorkspaceBoundaryPolicy",
    "default_agent_execution_policy",
    "default_boundary_for",
]


class SensitiveActionType(StrEnum):
    """High-risk operations that require explicit human/control-plane approval."""

    DESTRUCTIVE_OP = "destructive_op"
    PRODUCTION_CHANGE = "production_change"
    PUBLISHING = "publishing"
    CREDENTIAL_MODIFICATION = "credential_modification"
    SPENDING_LIMIT_EXCEEDED = "spending_limit_exceeded"


class ApprovalStatus(StrEnum):
    """Lifecycle status of a sensitive-action approval request."""

    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"


class AuditEventType(StrEnum):
    """Canonical event types recorded in the execution isolation audit trail."""

    PERMISSION_CHECK = "permission_check"
    WORKSPACE_CHECK = "workspace_check"
    EGRESS_CHECK = "egress_check"
    APPROVAL_REQUESTED = "approval_requested"
    APPROVAL_DECIDED = "approval_decided"
    APPROVAL_CHECK = "approval_check"
    EXECUTION_STARTED = "execution_started"
    EXECUTION_COMPLETED = "execution_completed"
    EXECUTION_CANCELLED = "execution_cancelled"
    EXECUTION_TIMED_OUT = "execution_timed_out"
    SECRET_REDACTED = "secret_redacted"


class WorkspaceBoundaryPolicy(BaseModel):
    """Enforced filesystem workspace boundary for an autonomous agent."""

    model_config = ConfigDict(frozen=True)

    allowed_roots: tuple[str, ...] = ()
    allow_symlinks: bool = False
    allow_hidden_files: bool = False


class CredentialIsolationPolicy(BaseModel):
    """Controls which environment variables are exposed to isolated executions."""

    model_config = ConfigDict(frozen=True)

    allowed_env_vars: tuple[str, ...] = ("PATH", "LANG", "LC_ALL", "TZ", "TMPDIR", "TEMP", "TMP")
    blocked_env_substrings: tuple[str, ...] = (
        "SECRET",
        "TOKEN",
        "KEY",
        "PASSWORD",
        "PASSWD",
        "CREDENTIAL",
        "AUTH",
        "PRIVATE",
        "AWS_",
        "OPENAI_",
        "ANTHROPIC_",
        "GEMINI_",
        "STRIPE_",
        "GITHUB_",
        "RESEND_",
    )


class AgentExecutionPolicy(BaseModel):
    """Unified least-privilege execution isolation policy for an agent."""

    model_config = ConfigDict(frozen=True)

    agent_id: str
    permission_boundary: PermissionBoundary
    workspace_boundary: WorkspaceBoundaryPolicy = Field(default_factory=WorkspaceBoundaryPolicy)
    resource_quota: ResourceQuotaPolicy = Field(default_factory=ResourceQuotaPolicy)
    egress_policy: EgressPolicy = Field(default_factory=EgressPolicy)
    credential_policy: CredentialIsolationPolicy = Field(default_factory=CredentialIsolationPolicy)
    max_spend_usd: float = Field(default=1.0, ge=0.0)
    require_approval_for: frozenset[SensitiveActionType] = Field(
        default_factory=lambda: frozenset(SensitiveActionType)
    )


class ApprovalRequest(BaseModel):
    """Request for explicit authorization before executing a sensitive action."""

    approval_id: str = Field(default_factory=lambda: f"apr_{uuid4().hex[:12]}")
    agent_id: str
    action_type: SensitiveActionType
    resource: str = ""
    justification: str = ""
    estimated_spend_usd: float = Field(default=0.0, ge=0.0)
    status: ApprovalStatus = ApprovalStatus.PENDING
    requested_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    decided_at: datetime | None = None
    decided_by: str | None = None
    decision_reason: str = ""


class ApprovalDecision(BaseModel):
    """Decision submitted by an authorized approver."""

    approver_id: str
    approved: bool
    reason: str = ""


class ExecutionAuditEntry(BaseModel):
    """Immutable, secret-redacted audit record for execution isolation events."""

    model_config = ConfigDict(frozen=True)

    entry_id: str = Field(default_factory=lambda: f"aud_{uuid4().hex[:12]}")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    agent_id: str
    event_type: AuditEventType
    allowed: bool
    reason: str = ""
    resource: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class IsolatedExecutionRequest(BaseModel):
    """Request to run a command in an isolated workspace."""

    agent_id: str
    command: list[str] = Field(min_length=1)
    workspace_dir: str
    timeout_seconds: int | None = Field(default=None, ge=1, le=600)
    env: dict[str, str] = Field(default_factory=dict)


class IsolatedExecutionResponse(BaseModel):
    """Result of an isolated command execution with redacted output."""

    agent_id: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    cancelled: bool = False
    truncated: bool = False
    duration_ms: float = 0.0
    redactions_applied: int = 0


def default_agent_execution_policy(
    agent_id: str,
    *,
    allowed_roots: tuple[str, ...] = (),
    max_spend_usd: float = 1.0,
) -> AgentExecutionPolicy:
    """Create a least-privilege AgentExecutionPolicy for an autonomous agent."""
    return AgentExecutionPolicy(
        agent_id=agent_id,
        permission_boundary=default_boundary_for(ActorType.AGENT, agent_id),
        workspace_boundary=WorkspaceBoundaryPolicy(allowed_roots=allowed_roots),
        max_spend_usd=max_spend_usd,
    )
