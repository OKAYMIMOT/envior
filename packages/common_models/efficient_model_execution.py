"""PR 1.9 — Phase 2 — Efficient Model Execution contracts.

Defines typed request, trace, result, and summary models that unify:
- LM-05: ModelSessionManager
- LM-06: HardwareAwareResourceScheduler
- LM-07: TaskBasedModelRouter & SpecialistProfileRegistry
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.model_session_manager import RequestPriority
from packages.common_models.task_model_routing import (
    ExecutionTier,
    TaskCategory,
    TaskComplexity,
)


class PrivacyClassification(str, Enum):
    """Data sensitivity level used to gate optional remote escalation."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class ExecutionOutcomeStatus(str, Enum):
    """Lifecycle outcome of an efficient model execution request."""

    COMPLETED = "completed"
    DETERMINISTIC_COMPLETED = "deterministic_completed"
    QUEUED = "queued"
    FALLBACK_COMPLETED = "fallback_completed"
    ESCALATED = "escalated"
    FAILED = "failed"
    REJECTED = "rejected"


class EfficientExecutionRequest(BaseModel):
    """Unified request submitted by any logical agent to the Phase 2 engine."""

    request_id: str
    agent_id: str
    task_category: TaskCategory
    profile_id: str | None = None
    complexity: TaskComplexity = TaskComplexity.MEDIUM
    prompt: str = ""
    context_tokens: int = Field(default=2048, ge=1)
    priority: RequestPriority = RequestPriority.NORMAL
    privacy_classification: PrivacyClassification = PrivacyClassification.INTERNAL
    allow_deterministic: bool = True
    allow_remote_escalation: bool = False
    max_latency_ms: float | None = Field(default=None, gt=0)
    timeout_seconds: float | None = Field(default=None, gt=0)
    required_capabilities: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ExecutionTraceStep(BaseModel):
    """Auditable step recorded during routing, scheduling, and execution."""

    stage: str
    status: str
    detail: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class EfficientExecutionResult(BaseModel):
    """Structured result returned by EfficientModelExecutionEngine."""

    request_id: str
    agent_id: str
    status: ExecutionOutcomeStatus
    selected_model_id: str | None = None
    selected_profile_id: str | None = None
    session_id: str | None = None
    reused_session: bool = False
    execution_tier: ExecutionTier | None = None
    backend: str | None = None
    output: Any = None
    fallback_used: bool = False
    escalated_remote: bool = False
    latency_ms: float = 0.0
    error: str | None = None
    trace: list[ExecutionTraceStep] = Field(default_factory=list)


class Phase2ExecutionSummary(BaseModel):
    """Operational summary for Phase 2 efficient model execution."""

    total_requests: int = 0
    completed_requests: int = 0
    deterministic_requests: int = 0
    queued_requests: int = 0
    fallback_requests: int = 0
    escalated_requests: int = 0
    failed_requests: int = 0
    session_reuses: int = 0
    active_sessions: int = 0
    hardware_memory_pressure: str = "normal"
    available_ram_gb: float = 0.0
