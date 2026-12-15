"""P7-05 — Dependency-aware scheduler data models.

Defines task DAG specifications, critical-path analysis, resource pools,
file/schema ownership scopes, backpressure status, cancellation metadata,
and structured scheduling decision records.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class TaskStatus(StrEnum):
    """Lifecycle states of a scheduled DAG task."""

    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ScheduleDecisionReason(StrEnum):
    """Structured reasons explaining why a task was ordered, delayed, or cancelled."""

    CRITICAL_PATH_PRIORITY = "critical_path_priority"
    CONCURRENT_READY = "concurrent_ready"
    WAITING_ON_DEPENDENCIES = "waiting_on_dependencies"
    FILE_OWNERSHIP_CONFLICT = "file_ownership_conflict"
    SCHEMA_OWNERSHIP_CONFLICT = "schema_ownership_conflict"
    MIGRATION_SERIALIZED = "migration_serialized"
    RESOURCE_CAPACITY_EXCEEDED = "resource_capacity_exceeded"
    CONCURRENCY_LIMIT_REACHED = "concurrency_limit_reached"
    BACKPRESSURE_ACTIVE = "backpressure_active"
    QUEUE_LIMIT_EXCEEDED = "queue_limit_exceeded"
    CANCELLED_OBSOLETE = "cancelled_obsolete"
    CANCELLED_UPSTREAM_CASCADE = "cancelled_upstream_cascade"
    DEPENDENCY_FAILED = "dependency_failed"
    TASK_COMPLETED = "task_completed"
    TASK_FAILED = "task_failed"


class ResourceProfile(BaseModel):
    """Compute and I/O resource footprint for a single task or active pool usage."""

    cpu_units: float = Field(default=1.0, ge=0.0)
    memory_mb: int = Field(default=256, ge=0)
    gpu_units: float = Field(default=0.0, ge=0.0)
    io_slots: int = Field(default=1, ge=0)


class OwnershipScope(BaseModel):
    """File paths, database schemas, and migration locks owned by a task."""

    write_files: list[str] = Field(default_factory=list)
    read_files: list[str] = Field(default_factory=list)
    write_schemas: list[str] = Field(default_factory=list)
    read_schemas: list[str] = Field(default_factory=list)
    exclusive_migration: bool = Field(default=False)


class ScheduledTaskSpec(BaseModel):
    """Declarative specification for a task node in the scheduler DAG."""

    task_id: str = Field(min_length=1)
    name: str = Field(default="")
    dependencies: list[str] = Field(default_factory=list)
    estimated_duration_ms: int = Field(default=1000, ge=1)
    priority: int = Field(default=0)
    resources: ResourceProfile = Field(default_factory=ResourceProfile)
    ownership: OwnershipScope = Field(default_factory=OwnershipScope)
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _default_name_and_dedupe(self) -> ScheduledTaskSpec:
        if not self.name:
            self.name = self.task_id
        # Preserve deterministic order while deduplicating dependencies
        seen: set[str] = set()
        deduped: list[str] = []
        for dep in self.dependencies:
            if dep == self.task_id:
                raise ValueError(f"Task '{self.task_id}' cannot depend on itself.")
            if dep not in seen:
                seen.add(dep)
                deduped.append(dep)
        self.dependencies = deduped
        return self


class ResourcePoolLimits(BaseModel):
    """Resource-aware concurrency, backpressure, and queue limits."""

    max_concurrent_tasks: int = Field(default=4, ge=1)
    max_cpu_units: float = Field(default=4.0, gt=0.0)
    max_memory_mb: int = Field(default=4096, ge=64)
    max_gpu_units: float = Field(default=0.0, ge=0.0)
    max_io_slots: int = Field(default=4, ge=1)
    max_queue_depth: int = Field(default=64, ge=1)
    backpressure_high_watermark: float = Field(default=0.8, gt=0.0, le=1.0)


class SchedulingDecisionRecord(BaseModel):
    """Auditable record explaining why a task was ordered, delayed, or cancelled."""

    decision_id: str = Field(min_length=1)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    task_id: str = Field(min_length=1)
    action: str = Field(min_length=1)
    reason: ScheduleDecisionReason
    detail: str = Field(min_length=1)
    critical_path_ms: int = Field(default=0, ge=0)
    blocking_task_ids: list[str] = Field(default_factory=list)
    conflicting_resources: list[str] = Field(default_factory=list)


class CriticalPathAnalysis(BaseModel):
    """Forward/backward critical-path analysis over the task DAG."""

    critical_path_task_ids: list[str] = Field(default_factory=list)
    critical_path_duration_ms: int = Field(default=0, ge=0)
    total_work_ms: int = Field(default=0, ge=0)
    theoretical_speedup: float = Field(default=1.0, ge=1.0)
    earliest_start_ms: dict[str, int] = Field(default_factory=dict)
    earliest_finish_ms: dict[str, int] = Field(default_factory=dict)
    latest_start_ms: dict[str, int] = Field(default_factory=dict)
    slack_ms: dict[str, int] = Field(default_factory=dict)
    task_critical_path_weight_ms: dict[str, int] = Field(default_factory=dict)


class BackpressureStatus(BaseModel):
    """Live queue utilization and backpressure state."""

    active: bool = False
    queued_count: int = Field(default=0, ge=0)
    running_count: int = Field(default=0, ge=0)
    max_queue_depth: int = Field(default=64, ge=1)
    utilization_ratio: float = Field(default=0.0, ge=0.0)
    reason: str = Field(default="nominal")


class TaskExecutionState(BaseModel):
    """Runtime execution state for a task in a scheduler plan."""

    task_id: str
    name: str
    status: TaskStatus = TaskStatus.PENDING
    dependencies: list[str] = Field(default_factory=list)
    estimated_duration_ms: int = Field(default=1000, ge=1)
    critical_path_weight_ms: int = Field(default=0, ge=0)
    slack_ms: int = Field(default=0, ge=0)
    is_on_critical_path: bool = False
    started_at: datetime | None = None
    finished_at: datetime | None = None
    cancel_reason: str | None = None
    result: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class SchedulerPlanRequest(BaseModel):
    """API request payload to create a dependency-aware scheduler plan."""

    plan_id: str | None = None
    tasks: list[ScheduledTaskSpec] = Field(default_factory=list)
    limits: ResourcePoolLimits = Field(default_factory=ResourcePoolLimits)


class TaskCompletionRequest(BaseModel):
    """API request payload to mark a running task completed."""

    result: dict[str, Any] = Field(default_factory=dict)


class TaskFailureRequest(BaseModel):
    """API request payload to mark a running task failed."""

    error: str = Field(min_length=1)
    cascade_cancel: bool = True


class TaskCancelRequest(BaseModel):
    """API request payload to cancel an obsolete task and optionally cascade."""

    reason: str = Field(default="obsolete", min_length=1)
    cascade: bool = True


class SchedulerSnapshot(BaseModel):
    """Complete inspectable state of a dependency-aware scheduler plan."""

    plan_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    critical_path: CriticalPathAnalysis
    backpressure: BackpressureStatus
    active_resources: ResourceProfile
    limits: ResourcePoolLimits
    tasks: dict[str, TaskExecutionState] = Field(default_factory=dict)
    decisions: list[SchedulingDecisionRecord] = Field(default_factory=list)
    l3_capabilities_reused: list[str] = Field(default_factory=list)
