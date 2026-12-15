"""Data models for PR IA-21 — Unified Intelligence Observability.

Provides end-to-end trace relationships across workflows, tasks, parent agents,
subagents, model requests, context packages, tool calls, artifacts, evaluations,
and verifications, while strictly redacting hidden chain-of-thought content.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Structured telemetry container runtime blueprint",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic trace and span schemas",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI observability control-plane route patterns",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized notification/alert dispatch blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent parent/subagent handoff attribution models",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Context package and vector retrieval trace metadata",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-gated observability sampling blueprint",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Metered token/resource cost accounting patterns",
    },
}

# Keys and inline tag patterns that represent hidden chain-of-thought and must NEVER be exposed.
FORBIDDEN_COT_KEYS: frozenset[str] = frozenset(
    {
        "chain_of_thought",
        "hidden_chain_of_thought",
        "hidden_reasoning",
        "reasoning_content",
        "reasoning_trace",
        "internal_monologue",
        "scratchpad",
        "thought_process",
        "raw_thinking",
    }
)

_THINK_TAG_RE = re.compile(
    r"<(think|thinking|thought|reasoning|scratchpad)\b[^>]*>.*?</\1>",
    re.IGNORECASE | re.DOTALL,
)


def sanitize_text(value: str) -> str:
    """Strip hidden chain-of-thought XML/tag blocks from any text field."""
    if not value:
        return value
    cleaned = _THINK_TAG_RE.sub("[REDACTED_COT]", value)
    return cleaned.strip()


def sanitize_metadata(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively remove forbidden chain-of-thought keys and strip inline think tags."""
    sanitized: dict[str, Any] = {}
    for key, val in data.items():
        if key.lower() in FORBIDDEN_COT_KEYS:
            continue
        if isinstance(val, dict):
            sanitized[key] = sanitize_metadata(val)
        elif isinstance(val, list):
            sanitized[key] = [
                sanitize_metadata(item)
                if isinstance(item, dict)
                else sanitize_text(item)
                if isinstance(item, str)
                else item
                for item in val
            ]
        elif isinstance(val, str):
            sanitized[key] = sanitize_text(val)
        else:
            sanitized[key] = val
    return sanitized


class TraceEntityKind(StrEnum):
    """Canonical entity types linked in a unified intelligence trace."""

    WORKFLOW = "workflow"
    TASK = "task"
    PARENT_AGENT = "parent_agent"
    SUBAGENT = "subagent"
    MODEL_REQUEST = "model_request"
    CONTEXT_PACKAGE = "context_package"
    TOOL_CALL = "tool_call"
    ARTIFACT = "artifact"
    EVALUATION = "evaluation"
    VERIFICATION = "verification"


class TraceRelationType(StrEnum):
    """Directed relationship types between trace entities."""

    CONTAINS = "contains"
    SPAWNED = "spawned"
    EXECUTED = "executed"
    REQUESTED_MODEL = "requested_model"
    USED_CONTEXT = "used_context"
    INVOKED_TOOL = "invoked_tool"
    PRODUCED_ARTIFACT = "produced_artifact"
    EVALUATED_BY = "evaluated_by"
    VERIFIED_BY = "verified_by"
    APPROVED_BY = "approved_by"


class AgentExecutionStatus(StrEnum):
    """Lifecycle status of an observed agent or subagent."""

    PENDING = "pending"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class VerificationStatus(StrEnum):
    """Final verification status of a workflow or task."""

    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"
    PARTIAL = "partial"
    SKIPPED = "skipped"


class ApprovalStatus(StrEnum):
    """Status of a human or policy approval gate."""

    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"


class TokenUsage(BaseModel):
    """Token consumption metrics for a model request or aggregated scope."""

    model_config = ConfigDict(extra="forbid")

    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _compute_total(self) -> TokenUsage:
        if self.total_tokens == 0 and (self.prompt_tokens or self.completion_tokens):
            self.total_tokens = self.prompt_tokens + self.completion_tokens
        return self


class ResourceUsage(BaseModel):
    """Compute and cost resource consumption where available."""

    model_config = ConfigDict(extra="forbid")

    cpu_ms: float = Field(default=0.0, ge=0.0)
    memory_mb: float = Field(default=0.0, ge=0.0)
    gpu_mb: float = Field(default=0.0, ge=0.0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class TraceNode(BaseModel):
    """A single attributable node in the unified intelligence trace graph."""

    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(default_factory=lambda: f"node-{uuid4().hex[:12]}")
    workflow_id: str
    kind: TraceEntityKind
    name: str
    task_id: str | None = None
    parent_agent_id: str | None = None
    agent_id: str | None = None
    status: str = "recorded"
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    ended_at: datetime | None = None
    duration_ms: float | None = Field(default=None, ge=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _sanitize_name(cls, v: str) -> str:
        return sanitize_text(v)

    @field_validator("metadata")
    @classmethod
    def _sanitize_meta(cls, v: dict[str, Any]) -> dict[str, Any]:
        return sanitize_metadata(v)


class TraceEdge(BaseModel):
    """Directed relationship between two trace nodes."""

    model_config = ConfigDict(extra="forbid")

    source_id: str
    target_id: str
    relation: TraceRelationType
    workflow_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ModelRequestRecord(BaseModel):
    """Attributable record of a model inference request."""

    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(default_factory=lambda: f"mreq-{uuid4().hex[:12]}")
    workflow_id: str
    task_id: str | None = None
    agent_id: str | None = None
    parent_agent_id: str | None = None
    context_package_id: str | None = None
    selected_model: str
    routing_reason: str
    model_latency_ms: float = Field(ge=0.0)
    tokens: TokenUsage = Field(default_factory=TokenUsage)
    resource_use: ResourceUsage = Field(default_factory=ResourceUsage)
    success: bool = True
    error_message: str | None = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("routing_reason")
    @classmethod
    def _sanitize_reason(cls, v: str) -> str:
        return sanitize_text(v)

    @field_validator("error_message")
    @classmethod
    def _sanitize_error(cls, v: str | None) -> str | None:
        return sanitize_text(v) if v is not None else None

    @field_validator("metadata")
    @classmethod
    def _sanitize_meta(cls, v: dict[str, Any]) -> dict[str, Any]:
        return sanitize_metadata(v)


class ToolActivityRecord(BaseModel):
    """Attributable record of a tool invocation."""

    model_config = ConfigDict(extra="forbid")

    tool_call_id: str = Field(default_factory=lambda: f"tool-{uuid4().hex[:12]}")
    workflow_id: str
    task_id: str | None = None
    agent_id: str | None = None
    tool_name: str
    latency_ms: float = Field(default=0.0, ge=0.0)
    success: bool = True
    error_message: str | None = None
    resource_use: ResourceUsage = Field(default_factory=ResourceUsage)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("error_message")
    @classmethod
    def _sanitize_error(cls, v: str | None) -> str | None:
        return sanitize_text(v) if v is not None else None

    @field_validator("metadata")
    @classmethod
    def _sanitize_meta(cls, v: dict[str, Any]) -> dict[str, Any]:
        return sanitize_metadata(v)


class ExecutionFailureRecord(BaseModel):
    """Structured failure record for diagnosing execution errors."""

    model_config = ConfigDict(extra="forbid")

    failure_id: str = Field(default_factory=lambda: f"fail-{uuid4().hex[:12]}")
    workflow_id: str
    task_id: str | None = None
    agent_id: str | None = None
    node_id: str | None = None
    error_type: str
    message: str
    recoverable: bool = False
    root_cause_hint: str | None = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("message")
    @classmethod
    def _sanitize_msg(cls, v: str) -> str:
        return sanitize_text(v)

    @field_validator("root_cause_hint")
    @classmethod
    def _sanitize_hint(cls, v: str | None) -> str | None:
        return sanitize_text(v) if v is not None else None

    @field_validator("metadata")
    @classmethod
    def _sanitize_meta(cls, v: dict[str, Any]) -> dict[str, Any]:
        return sanitize_metadata(v)


class ApprovalRecord(BaseModel):
    """Record of an autonomy or human approval event in a workflow."""

    model_config = ConfigDict(extra="forbid")

    approval_id: str = Field(default_factory=lambda: f"appr-{uuid4().hex[:12]}")
    workflow_id: str
    task_id: str | None = None
    agent_id: str | None = None
    action: str
    status: ApprovalStatus
    approver: str | None = None
    reason: str | None = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("reason")
    @classmethod
    def _sanitize_reason(cls, v: str | None) -> str | None:
        return sanitize_text(v) if v is not None else None


class AgentStatusRecord(BaseModel):
    """Current status and attribution of a parent agent or subagent."""

    model_config = ConfigDict(extra="forbid")

    agent_id: str
    workflow_id: str
    role: str
    is_subagent: bool = False
    parent_agent_id: str | None = None
    status: AgentExecutionStatus = AgentExecutionStatus.PENDING
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class WorkflowObservabilitySummary(BaseModel):
    """Complete, sanitized end-to-end observability view for a workflow."""

    model_config = ConfigDict(extra="forbid")

    workflow_id: str
    selected_models: list[str] = Field(default_factory=list)
    routing_reasons: list[dict[str, str]] = Field(default_factory=list)
    total_model_latency_ms: float = 0.0
    avg_model_latency_ms: float = 0.0
    token_consumption: TokenUsage = Field(default_factory=TokenUsage)
    resource_use: ResourceUsage = Field(default_factory=ResourceUsage)
    agent_statuses: list[AgentStatusRecord] = Field(default_factory=list)
    tool_activity: list[ToolActivityRecord] = Field(default_factory=list)
    model_requests: list[ModelRequestRecord] = Field(default_factory=list)
    execution_failures: list[ExecutionFailureRecord] = Field(default_factory=list)
    approvals: list[ApprovalRecord] = Field(default_factory=list)
    final_verification_status: VerificationStatus = VerificationStatus.PENDING
    nodes: list[TraceNode] = Field(default_factory=list)
    edges: list[TraceEdge] = Field(default_factory=list)
    entity_counts: dict[str, int] = Field(default_factory=dict)
    hidden_cot_redacted: bool = True
