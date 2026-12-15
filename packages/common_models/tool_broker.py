"""PR IA-13 — Centralized Tool Broker Pydantic data models.

Defines typed models for the centralized tool registry, tool schemas,
execution identity, invocation requests, normalized results, structured
failure reports, availability checks, and audit records.

Reuses existing ENVIOR models from `packages.common_models.agent_contracts`
and `packages.common_models.permission_boundaries`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.common_models.agent_contracts import (
    ToolPermissionScope,
    TypedContractSchema,
)
from packages.common_models.permission_boundaries import Capability


class ToolCategory(StrEnum):
    """Canonical tool categories integrated into the Centralized Tool Broker."""

    GIT = "git"
    FILE = "file"
    BROWSER = "browser"
    CODE_EXECUTION = "code_execution"
    TESTING = "testing"
    MCP = "mcp"
    CUSTOM = "custom"


class ToolStatus(StrEnum):
    """Operational availability status of a registered tool."""

    AVAILABLE = "available"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    DEPRECATED = "deprecated"


class ToolExecutionStatus(StrEnum):
    """Terminal or active status of a brokered tool invocation."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    DENIED = "denied"
    VALIDATION_ERROR = "validation_error"


class ToolFailureCode(StrEnum):
    """Structured failure codes for brokered tool executions."""

    TOOL_NOT_FOUND = "tool_not_found"
    TOOL_UNAVAILABLE = "tool_unavailable"
    INVALID_ARGUMENTS = "invalid_arguments"
    PERMISSION_DENIED = "permission_denied"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    EXECUTION_ERROR = "execution_error"
    INTERNAL_ERROR = "internal_error"


class ToolDefinition(BaseModel):
    """Registered tool metadata, schema, and security requirements."""

    tool_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = "1.0.0"
    category: ToolCategory = ToolCategory.CUSTOM
    description: str = ""
    input_schema: TypedContractSchema
    output_schema: TypedContractSchema | None = None
    required_capabilities: list[Capability] = Field(default_factory=list)
    requires_write: bool = False
    requires_network: bool = False
    default_timeout_seconds: float = Field(default=30.0, gt=0.0)
    max_timeout_seconds: float = Field(default=300.0, gt=0.0)
    status: ToolStatus = ToolStatus.AVAILABLE
    adapter_type: str = "builtin"
    metadata: dict[str, Any] = Field(default_factory=dict)


class ExecutionIdentity(BaseModel):
    """Caller identity and least-privilege scope for a tool invocation."""

    agent_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    run_id: str | None = None
    role: str | None = None
    tenant_id: str | None = None
    permission_scope: ToolPermissionScope = Field(default_factory=ToolPermissionScope)


class ToolInvocationRequest(BaseModel):
    """Request to invoke a registered tool through the Centralized Tool Broker."""

    invocation_id: str = Field(default_factory=lambda: f"inv-{uuid4().hex[:12]}")
    tool_id: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    identity: ExecutionIdentity
    timeout_seconds: float | None = Field(default=None, gt=0.0)
    idempotency_key: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ToolFailureReport(BaseModel):
    """Structured failure report returned whenever a tool invocation does not succeed."""

    code: ToolFailureCode
    message: str = Field(min_length=1)
    retryable: bool = False
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ToolExecutionResult(BaseModel):
    """Normalized, task-traceable result of a brokered tool invocation."""

    invocation_id: str
    tool_id: str
    task_id: str
    agent_id: str
    run_id: str | None = None
    status: ToolExecutionStatus
    output: Any = None
    failure: ToolFailureReport | None = None
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    duration_ms: float = Field(default=0.0, ge=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ToolAuditRecord(BaseModel):
    """Immutable audit record for every brokered tool invocation."""

    audit_id: str = Field(default_factory=lambda: f"aud-{uuid4().hex[:12]}")
    invocation_id: str
    tool_id: str
    task_id: str
    agent_id: str
    run_id: str | None = None
    role: str | None = None
    status: ToolExecutionStatus
    arguments_summary: dict[str, Any] = Field(default_factory=dict)
    failure_code: ToolFailureCode | None = None
    duration_ms: float = Field(default=0.0, ge=0.0)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ToolAvailabilityReport(BaseModel):
    """Availability check result for a registered tool."""

    tool_id: str
    available: bool
    status: ToolStatus
    reason: str = ""
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RegisterToolRequest(BaseModel):
    """API request payload to register or update a tool definition."""

    definition: ToolDefinition


class CancelInvocationRequest(BaseModel):
    """API request payload to cancel an active tool invocation."""

    reason: str = "cancelled by caller"
