"""LM-13 — Tool Permissions, Isolation, and Approval Integration models.

Defines typed contracts for routing specialist-model tool requests through
ENVIOR's Centralized Tool Broker with strict agent permission enforcement,
workspace scoping, execution isolation, resource quotas, secret redaction,
sensitive-action approvals, and immutable audit logging.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.common_models.agent_contracts import ToolPermissionScope
from packages.common_models.tool_broker import (
    ToolExecutionResult,
    ToolExecutionStatus,
)


class SensitiveActionCategory(StrEnum):
    """Categories of sensitive actions that require explicit human approval."""

    DESTRUCTIVE = "destructive"
    PRODUCTION_CHANGE = "production_change"
    CREDENTIAL_CHANGE = "credential_change"
    EXTERNAL_PUBLICATION = "external_publication"
    SPEND_LIMIT_EXCEEDED = "spend_limit_exceeded"


class IsolationProfile(StrEnum):
    """Execution isolation boundary for brokered tool calls."""

    SANDBOXED_CONTAINER = "sandboxed_container"
    EPHEMERAL_MICROVM = "ephemeral_microvm"
    READ_ONLY_WORKSPACE = "read_only_workspace"
    HOST_UNRESTRICTED = "host_unrestricted"


class ApprovalDecisionStatus(StrEnum):
    """Lifecycle status of an approval request for a sensitive tool action."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class SpecialistToolDecision(StrEnum):
    """Authorization and policy decision made by the runtime before execution."""

    ALLOWED = "allowed"
    DENIED = "denied"
    APPROVAL_REQUIRED = "approval_required"
    QUOTA_EXCEEDED = "quota_exceeded"
    ISOLATION_VIOLATION = "isolation_violation"
    CANCELLED = "cancelled"


class SpecialistToolQuota(BaseModel):
    """Resource and spend quota enforced per task and per agent."""

    max_calls_per_task: int = Field(default=25, ge=1)
    max_calls_per_agent: int = Field(default=100, ge=1)
    max_spend_usd: float = Field(default=10.0, ge=0.0)
    spend_approval_threshold_usd: float = Field(default=2.0, ge=0.0)
    max_timeout_seconds: float = Field(default=60.0, gt=0.0)


class SpecialistToolRequest(BaseModel):
    """Tool invocation proposed by a specialist model on behalf of an agent."""

    request_id: str = Field(default_factory=lambda: f"streq-{uuid4().hex[:12]}")
    agent_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    run_id: str | None = None
    project_id: str = Field(min_length=1)
    workspace_path: str = Field(min_length=1)
    specialist_profile_id: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    tool_id: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    agent_allowed_tools: list[str] = Field(default_factory=list)
    model_suggested_tools: list[str] = Field(default_factory=list)
    permission_scope: ToolPermissionScope = Field(default_factory=ToolPermissionScope)
    isolation_profile: IsolationProfile = IsolationProfile.SANDBOXED_CONTAINER
    estimated_spend_usd: float = Field(default=0.0, ge=0.0)
    sensitive_category: SensitiveActionCategory | None = None
    approval_id: str | None = None
    timeout_seconds: float | None = Field(default=None, gt=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ApprovalRequestRecord(BaseModel):
    """Explicit approval record for a sensitive specialist tool action."""

    approval_id: str = Field(default_factory=lambda: f"appr-{uuid4().hex[:12]}")
    request_id: str
    agent_id: str
    task_id: str
    project_id: str
    tool_id: str
    specialist_profile_id: str
    model_id: str
    category: SensitiveActionCategory
    reason: str
    status: ApprovalDecisionStatus = ApprovalDecisionStatus.PENDING
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_note: str | None = None


class ApprovalActionPayload(BaseModel):
    """Payload to approve or reject a pending sensitive action."""

    decided_by: str = Field(min_length=1)
    note: str = ""


class SecretRedactionReport(BaseModel):
    """Summary of secrets redacted from tool inputs, outputs, or audit logs."""

    redacted_count: int = Field(default=0, ge=0)
    matched_patterns: list[str] = Field(default_factory=list)


class SpecialistToolAuditRecord(BaseModel):
    """Immutable audit record for every specialist-model tool request."""

    audit_id: str = Field(default_factory=lambda: f"staud-{uuid4().hex[:12]}")
    request_id: str
    invocation_id: str | None = None
    agent_id: str
    task_id: str
    project_id: str
    workspace_path: str
    specialist_profile_id: str
    model_id: str
    tool_id: str
    decision: SpecialistToolDecision
    reason: str
    isolation_profile: IsolationProfile
    approval_id: str | None = None
    redaction_report: SecretRedactionReport = Field(default_factory=SecretRedactionReport)
    execution_status: ToolExecutionStatus | None = None
    duration_ms: float = Field(default=0.0, ge=0.0)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SpecialistToolExecutionResponse(BaseModel):
    """Normalized response returned by the Specialist Tool Security Gateway."""

    request_id: str
    decision: SpecialistToolDecision
    allowed: bool
    reason: str
    approval_request: ApprovalRequestRecord | None = None
    broker_result: ToolExecutionResult | None = None
    redacted_output: Any = None
    redaction_report: SecretRedactionReport = Field(default_factory=SecretRedactionReport)
    audit_record: SpecialistToolAuditRecord


class QuotaUsageSnapshot(BaseModel):
    """Current quota consumption for a task and/or agent."""

    task_id: str | None = None
    agent_id: str | None = None
    task_calls_used: int = 0
    agent_calls_used: int = 0
    task_spend_usd: float = 0.0
    quota: SpecialistToolQuota
