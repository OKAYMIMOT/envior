"""Pydantic data models for PR IA-22 — Intelligence Observatory UI Integration."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

L3_VERIFIED_CAPABILITIES: tuple[str, ...] = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
)


class ObservatoryViewId(StrEnum):
    """All 12 required Intelligence Observatory views (PR IA-22)."""

    MODEL_REGISTRY = "model_registry"
    MODEL_PERFORMANCE = "model_performance"
    AGENT_REGISTRY = "agent_registry"
    AGENT_ACTIVITY = "agent_activity"
    SUBAGENT_EXECUTION = "subagent_execution"
    WORKFLOW_TIMELINE = "workflow_timeline"
    HARDWARE_MONITOR = "hardware_monitor"
    MODEL_ROUTING = "model_routing"
    MEMORY_EXPLORER = "memory_explorer"
    EVALUATION_CENTER = "evaluation_center"
    APPROVAL_QUEUE = "approval_queue"
    RUNTIME_HEALTH = "runtime_health"


class ViewDataState(StrEnum):
    """Explicit data truthfulness states for every Observatory view."""

    LOADING = "loading"
    EMPTY = "empty"
    ERROR = "error"
    STALE = "stale"
    VERIFIED = "verified"


class ViewTelemetryMeta(BaseModel):
    """Provenance and freshness metadata for a single Observatory view."""

    state: ViewDataState = ViewDataState.EMPTY
    source_service: str = Field(min_length=1, max_length=128)
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    stale_after_seconds: int = Field(default=300, ge=1)
    is_live: bool = True
    error_message: str | None = None
    record_count: int = Field(default=0, ge=0)


class ObservatoryViewPayload(BaseModel):
    """Structured payload for one Intelligence Observatory view."""

    view_id: ObservatoryViewId
    title: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=512)
    meta: ViewTelemetryMeta
    summary: dict[str, Any] = Field(default_factory=dict)
    items: list[dict[str, Any]] = Field(default_factory=list)


class TaskModelAssignment(BaseModel):
    """Inspectable mapping of a task to its assigned agent and model."""

    task_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    role: str = Field(default="unknown", max_length=128)
    task_title: str = Field(default="", max_length=255)
    model_id: str | None = Field(default=None, max_length=128)
    status: str = Field(default="unknown", max_length=64)
    workflow_id: str | None = Field(default=None, max_length=128)
    can_pause: bool = False
    can_cancel: bool = False
    source_service: str = Field(default="agent_observatory", max_length=128)


class WorkControlAction(StrEnum):
    """Supported operator control actions on eligible tasks."""

    PAUSE = "pause"
    CANCEL = "cancel"


class WorkControlResult(BaseModel):
    """Result of pausing or cancelling an eligible task."""

    task_id: str
    action: WorkControlAction
    status: str
    previous_status: str | None = None
    source_service: str
    message: str


class ApprovalDecisionInput(StrEnum):
    """Supported approval decisions in the Observatory Approval Queue."""

    APPROVE = "approve"
    REJECT = "reject"


class ApprovalActionResult(BaseModel):
    """Result of approving or rejecting a pending approval request."""

    approval_id: str
    decision: ApprovalDecisionInput
    status: str
    actor_id: str
    source_service: str
    message: str


class IntelligenceObservatorySnapshot(BaseModel):
    """Complete Intelligence Observatory snapshot across all 12 views."""

    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    active_view: ObservatoryViewId = ObservatoryViewId.MODEL_REGISTRY
    views: dict[str, ObservatoryViewPayload] = Field(default_factory=dict)
    task_assignments: list[TaskModelAssignment] = Field(default_factory=list)
    l3_capabilities: list[str] = Field(default_factory=lambda: list(L3_VERIFIED_CAPABILITIES))
    mock_telemetry_present: bool = False
