"""PR IA-08 / PR 1.10 (LM-05) — Data models for Model Session Manager.

Reuses L3-verified ENVIOR capabilities:
- instructor-data-models / openai-swarm-data-models / qdrant-client-data-models
- instructor-api-subsystem / stripe-python-api-subsystem
- instructor-container-blueprint / resend-python-container-blueprint /
  unleash-client-python-container-blueprint
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime lifecycle and health probe pattern",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 data model validation contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI thin-client control plane router pattern",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Stateless worker session isolation and retryable dispatch pattern",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent shared session and handoff metadata schema",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Resource-bounded telemetry and status snapshot schema",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Policy-gated feature and capacity toggle pattern",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent request lifecycle and error normalization pattern",
    },
}


class SessionState(StrEnum):
    """Lifecycle state of a loaded model session."""

    LOADING = "loading"
    READY = "ready"
    BUSY = "busy"
    DEGRADED = "degraded"
    EVICTING = "evicting"
    UNLOADED = "unloaded"
    FAILED = "failed"
    RECOVERING = "recovering"


class RequestPriority(StrEnum):
    """Priority tiers for queued inference requests."""

    CRITICAL = "critical"
    HIGH = "high"
    NORMAL = "normal"
    LOW = "low"
    BACKGROUND = "background"


PRIORITY_RANK: dict[RequestPriority, int] = {
    RequestPriority.CRITICAL: 0,
    RequestPriority.HIGH: 1,
    RequestPriority.NORMAL: 2,
    RequestPriority.LOW: 3,
    RequestPriority.BACKGROUND: 4,
}


class QueuedRequestState(StrEnum):
    """Lifecycle state of a session inference request."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    FAILED = "failed"


class MemoryPressureLevel(StrEnum):
    """Classified host memory pressure state."""

    NORMAL = "normal"
    ELEVATED = "elevated"
    HIGH = "high"
    CRITICAL = "critical"


class SessionManagerPolicy(BaseModel):
    """Policy governing model loading, concurrency, eviction, and recovery.

    Initial policy: one active local Qwen model by default. Additional loaded
    models are only permitted when ``benchmark_verified_multi_model`` is True
    and ``benchmark_approved_max_models`` > 1.
    """

    max_loaded_models: int = Field(default=1, ge=1)
    benchmark_verified_multi_model: bool = False
    benchmark_approved_max_models: int = Field(default=1, ge=1)
    max_concurrent_requests_per_session: int = Field(default=2, ge=1)
    max_queue_size: int = Field(default=64, ge=1)
    idle_eviction_seconds: float = Field(default=300.0, gt=0.0)
    request_timeout_seconds: float = Field(default=60.0, gt=0.0)
    max_recovery_attempts: int = Field(default=2, ge=0)
    elevated_memory_ratio: float = Field(default=0.75, gt=0.0, lt=1.0)
    high_memory_ratio: float = Field(default=0.85, gt=0.0, lt=1.0)
    critical_memory_ratio: float = Field(default=0.92, gt=0.0, lt=1.0)
    host_total_ram_gb: float = Field(default=32.0, gt=0.0)
    reserved_memory_gb: float = Field(default=6.0, ge=0.0)
    fairness_aging_seconds: float = Field(default=30.0, gt=0.0)

    def available_model_memory_mb(self) -> int:
        """Return memory budget (MB) available for loaded models after OS headroom."""
        usable_gb = max(0.0, self.host_total_ram_gb - self.reserved_memory_gb)
        return int(usable_gb * 1024)

    def effective_max_loaded_models(self) -> int:
        """Return effective loaded-model cap respecting benchmark gating."""
        if not self.benchmark_verified_multi_model:
            return 1
        return max(1, min(self.max_loaded_models, self.benchmark_approved_max_models))


class ModelSession(BaseModel):
    """A single loaded model instance shared across multiple logical agents."""

    session_id: str
    model_id: str
    runtime: str = "ollama"
    backend: str = "ollama"
    device: str = "cpu"
    state: SessionState = SessionState.READY
    active_agents: list[str] = Field(default_factory=list)
    active_request_ids: list[str] = Field(default_factory=list)
    max_concurrency: int = Field(default=2, ge=1)
    estimated_memory_mb: int = Field(default=4096, ge=0)
    load_count: int = Field(default=1, ge=1)
    reuse_count: int = Field(default=0, ge=0)
    completed_requests: int = Field(default=0, ge=0)
    failure_count: int = Field(default=0, ge=0)
    recovery_attempts: int = Field(default=0, ge=0)
    healthy: bool = True
    warmed_up: bool = False
    last_warmed_up_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    last_used_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    last_health_check_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def active_concurrency(self) -> int:
        """Number of currently executing requests on this session."""
        return len(self.active_request_ids)

    @property
    def has_capacity(self) -> bool:
        """Whether this session can immediately accept another request."""
        return (
            self.state in (SessionState.READY, SessionState.BUSY)
            and self.healthy
            and self.active_concurrency < self.max_concurrency
        )


class SessionRequest(BaseModel):
    """A logical agent request scheduled against a shared model session."""

    request_id: str
    agent_id: str
    model_id: str
    priority: RequestPriority = RequestPriority.NORMAL
    state: QueuedRequestState = QueuedRequestState.QUEUED
    timeout_seconds: float = Field(default=60.0, gt=0.0)
    assigned_session_id: str | None = None
    backend: str | None = None
    device: str | None = None
    enqueued_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryPressureSnapshot(BaseModel):
    """Snapshot of host memory utilization and resulting pressure level."""

    total_ram_gb: float = Field(gt=0.0)
    available_ram_gb: float = Field(ge=0.0)
    used_ratio: float = Field(ge=0.0, le=1.0)
    level: MemoryPressureLevel = MemoryPressureLevel.NORMAL
    evicted_session_ids: list[str] = Field(default_factory=list)
    cancelled_request_ids: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SessionHealthReport(BaseModel):
    """Health check output for a model session."""

    session_id: str
    model_id: str
    state: SessionState
    healthy: bool
    active_concurrency: int
    max_concurrency: int
    failure_count: int
    recovery_attempts: int
    last_error: str | None = None
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SessionManagerMetrics(BaseModel):
    """Aggregate operational metrics for the Model Session Manager."""

    loaded_sessions: int = 0
    effective_max_loaded_models: int = 1
    queued_requests: int = 0
    running_requests: int = 0
    completed_requests: int = 0
    timed_out_requests: int = 0
    cancelled_requests: int = 0
    failed_requests: int = 0
    total_session_reuses: int = 0
    duplicate_loads_prevented: int = 0
    warmed_up_sessions: int = 0
    per_model_queue_depth: dict[str, int] = Field(default_factory=dict)
    memory_pressure_level: MemoryPressureLevel = MemoryPressureLevel.NORMAL


class LoadModelRequest(BaseModel):
    """API payload to load or reuse a model session."""

    model_id: str = Field(min_length=1)
    runtime: str = "ollama"
    backend: str | None = None
    device: str = "cpu"
    estimated_memory_mb: int = Field(default=4096, ge=0)
    warm_up: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class SubmitSessionRequest(BaseModel):
    """API payload to submit an agent inference request."""

    agent_id: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    priority: RequestPriority = RequestPriority.NORMAL
    timeout_seconds: float | None = Field(default=None, gt=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryPressureUpdateRequest(BaseModel):
    """API payload to report host memory availability."""

    total_ram_gb: float = Field(gt=0.0)
    available_ram_gb: float = Field(ge=0.0)


class SessionFailureRequest(BaseModel):
    """API payload to record a session failure and trigger recovery policy."""

    error: str = Field(min_length=1)
    auto_recover: bool = True
