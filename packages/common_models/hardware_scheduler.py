"""PR IA-09 — Hardware-Aware Resource Scheduler Pydantic data models.

Reuses L3-verified ENVIOR capabilities and existing IA-05/IA-08 models:
- instructor-data-models / instructor-api-subsystem / instructor-container-blueprint
- openai-swarm-data-models / qdrant-client-data-models
- resend-python-container-blueprint / unleash-client-python-container-blueprint
- stripe-python-api-subsystem
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from packages.common_models.model_session_manager import (
    L3_VERIFIED_CAPABILITIES,
    PRIORITY_RANK,
    MemoryPressureLevel,
    RequestPriority,
)
from packages.common_models.qwen_model_registry import MemoryEstimate

__all__ = [
    "L3_VERIFIED_CAPABILITIES",
    "PRIORITY_RANK",
    "MemoryPressureLevel",
    "RequestPriority",
    "MemoryEstimate",
    "AcceleratorType",
    "ExecutionBackend",
    "ScheduleDecisionStatus",
    "AcceleratorInfo",
    "HardwareSnapshot",
    "ResourceHeadroomConfig",
    "HardwareThresholds",
    "LoadedModelRecord",
    "ScheduledInferenceRequest",
    "ScheduleDecision",
    "UnloadResult",
    "InferenceTelemetryRecord",
    "SchedulerPerformanceTelemetry",
]


class AcceleratorType(StrEnum):
    """Detected hardware accelerator family."""

    NONE = "none"
    CUDA = "cuda"
    ROCM = "rocm"
    METAL = "metal"
    INTEGRATED_GPU = "integrated_gpu"


class ExecutionBackend(StrEnum):
    """Actual execution backend selected for an inference request."""

    GPU = "gpu"
    HYBRID = "hybrid"
    CPU = "cpu"


class ScheduleDecisionStatus(StrEnum):
    """Outcome of a scheduling attempt."""

    DISPATCHED = "dispatched"
    QUEUED = "queued"
    REJECTED = "rejected"


class AcceleratorInfo(BaseModel):
    """Detected GPU or hardware accelerator capabilities."""

    accelerator_type: AcceleratorType = AcceleratorType.NONE
    name: str = "CPU-only"
    available: bool = False
    total_vram_gb: float = Field(default=0.0, ge=0.0)
    available_vram_gb: float = Field(default=0.0, ge=0.0)
    utilization_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    supports_offload: bool = False


class HardwareSnapshot(BaseModel):
    """Point-in-time host hardware and runtime utilization snapshot."""

    total_ram_gb: float = Field(gt=0.0)
    available_ram_gb: float = Field(ge=0.0)
    used_ram_gb: float = Field(ge=0.0)
    memory_used_ratio: float = Field(ge=0.0, le=1.0)
    memory_pressure: MemoryPressureLevel = MemoryPressureLevel.NORMAL
    cpu_cores: int = Field(default=1, ge=1)
    cpu_utilization_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    accelerator: AcceleratorInfo = Field(default_factory=AcceleratorInfo)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ResourceHeadroomConfig(BaseModel):
    """Configurable memory headroom reserved for OS, host apps, and accelerator safety."""

    os_reserve_ram_gb: float = Field(default=2.0, ge=0.0)
    app_reserve_ram_gb: float = Field(default=1.0, ge=0.0)
    vram_headroom_gb: float = Field(default=0.5, ge=0.0)

    @property
    def total_ram_headroom_gb(self) -> float:
        """Total RAM reserved for OS and host applications."""
        return round(self.os_reserve_ram_gb + self.app_reserve_ram_gb, 3)


class HardwareThresholds(BaseModel):
    """Configurable hardware resource thresholds and scheduling limits."""

    max_memory_utilization_ratio: float = Field(default=0.85, gt=0.0, lt=1.0)
    elevated_memory_ratio: float = Field(default=0.70, gt=0.0, lt=1.0)
    high_memory_ratio: float = Field(default=0.82, gt=0.0, lt=1.0)
    critical_memory_ratio: float = Field(default=0.90, gt=0.0, lt=1.0)
    min_available_ram_gb: float = Field(default=2.0, ge=0.0)
    headroom: ResourceHeadroomConfig = Field(default_factory=ResourceHeadroomConfig)
    max_loaded_models: int = Field(default=1, ge=1)
    max_concurrent_model_loads: int = Field(default=1, ge=1)
    max_concurrent_requests: int = Field(default=2, ge=1)
    max_queue_size: int = Field(default=64, ge=1)
    allow_cpu_fallback: bool = True
    prefer_gpu_when_available: bool = True

    @model_validator(mode="after")
    def _validate_ratios(self) -> HardwareThresholds:
        if not (
            self.elevated_memory_ratio
            < self.high_memory_ratio
            < self.critical_memory_ratio
        ):
            raise ValueError(
                "Memory ratios must satisfy elevated < high < critical."
            )
        return self


class LoadedModelRecord(BaseModel):
    """Tracks a model currently loaded in memory under scheduler control."""

    model_id: str
    estimated_memory_gb: float = Field(gt=0.0)
    execution_backend: ExecutionBackend = ExecutionBackend.CPU
    active_request_ids: list[str] = Field(default_factory=list)
    load_time_ms: float = Field(default=0.0, ge=0.0)
    loaded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    last_used_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def is_idle(self) -> bool:
        return len(self.active_request_ids) == 0


class ScheduledInferenceRequest(BaseModel):
    """Inference request submitted to the hardware-aware scheduler."""

    request_id: str
    agent_id: str
    model_id: str
    session_id: str | None = None
    priority: RequestPriority = RequestPriority.NORMAL
    context_tokens: int = Field(default=8192, gt=0)
    estimated_memory_gb: float | None = Field(default=None, gt=0.0)
    require_gpu: bool = False
    enqueued_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = Field(default_factory=dict)


class ScheduleDecision(BaseModel):
    """Result of evaluating a request against current hardware capacity."""

    request_id: str
    model_id: str
    status: ScheduleDecisionStatus
    execution_backend: ExecutionBackend | None = None
    device_name: str = "CPU"
    session_reused: bool = False
    cpu_fallback_used: bool = False
    cpu_fallback_reason: str | None = None
    queue_position: int | None = None
    estimated_memory_gb: float = Field(ge=0.0)
    effective_max_concurrency: int = Field(ge=0)
    memory_pressure: MemoryPressureLevel = MemoryPressureLevel.NORMAL
    unloaded_models: list[str] = Field(default_factory=list)
    reason: str = ""
    decided_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UnloadResult(BaseModel):
    """Outcome of a safe model unload operation."""

    unloaded_models: list[str] = Field(default_factory=list)
    skipped_active_models: list[str] = Field(default_factory=list)
    freed_estimated_gb: float = Field(default=0.0, ge=0.0)
    reason: str = ""


class InferenceTelemetryRecord(BaseModel):
    """Telemetry for a single completed or failed inference execution."""

    request_id: str
    model_id: str
    execution_backend: ExecutionBackend
    device_name: str = "CPU"
    success: bool = True
    latency_ms: float = Field(default=0.0, ge=0.0)
    load_time_ms: float = Field(default=0.0, ge=0.0)
    tokens_generated: int = Field(default=0, ge=0)
    tokens_per_second: float = Field(default=0.0, ge=0.0)
    error: str | None = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SchedulerPerformanceTelemetry(BaseModel):
    """Aggregated hardware and performance telemetry for the Model Gateway."""

    hardware: HardwareSnapshot
    effective_max_concurrency: int = Field(ge=0)
    active_sessions: int = Field(ge=0)
    loaded_models: list[str] = Field(default_factory=list)
    loading_models: list[str] = Field(default_factory=list)
    reserved_ram_headroom_gb: float = Field(default=0.0, ge=0.0)
    measured_memory_models: dict[str, float] = Field(default_factory=dict)
    active_requests: int = Field(ge=0)
    queue_depth: int = Field(ge=0)
    max_queue_size: int = Field(ge=1)
    total_dispatched: int = Field(default=0, ge=0)
    total_queued: int = Field(default=0, ge=0)
    total_completed: int = Field(default=0, ge=0)
    total_failed: int = Field(default=0, ge=0)
    gpu_executions: int = Field(default=0, ge=0)
    hybrid_executions: int = Field(default=0, ge=0)
    cpu_executions: int = Field(default=0, ge=0)
    cpu_fallback_count: int = Field(default=0, ge=0)
    avg_load_time_ms: float = Field(default=0.0, ge=0.0)
    avg_inference_latency_ms: float = Field(default=0.0, ge=0.0)
    avg_tokens_per_second: float = Field(default=0.0, ge=0.0)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
