"""Global scheduler for network orchestration (PR 17.7).

Prioritizes jobs, enforces global and per-tenant concurrency limits and
budgets/quotas, prevents starvation via aging and fair tenant tie-breaking,
recovers interrupted work with checkpoints, and records observable events.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class JobPriority(str, Enum):
    """Priority tiers for scheduled jobs."""

    CRITICAL = "critical"
    HIGH = "high"
    NORMAL = "normal"
    LOW = "low"

    @property
    def weight(self) -> int:
        return {
            JobPriority.CRITICAL: 100,
            JobPriority.HIGH: 50,
            JobPriority.NORMAL: 20,
            JobPriority.LOW: 5,
        }[self]


class JobStatus(str, Enum):
    """Lifecycle states for a scheduled job."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    CANCELLED = "cancelled"


class SchedulerError(Exception):
    """Base error for global scheduler operations."""


class JobNotFoundError(SchedulerError):
    """Raised when a referenced job does not exist."""


class InvalidJobStateError(SchedulerError):
    """Raised when an operation is invalid for the job's current state."""


@dataclass
class SchedulerConfig:
    """Global scheduler configuration."""

    max_global_concurrency: int = 4
    default_tenant_concurrency: int = 2
    default_tenant_budget: float = 100.0
    aging_boost_per_second: float = 0.5


@dataclass
class TenantQuota:
    """Per-tenant concurrency and budget quota."""

    tenant_id: str
    max_concurrency: int
    budget_limit: float
    budget_used: float = 0.0
    active_jobs: int = 0

    @property
    def budget_remaining(self) -> float:
        return max(0.0, self.budget_limit - self.budget_used)


@dataclass
class ScheduledJob:
    """A unit of work managed by the global scheduler."""

    job_id: str
    tenant_id: str
    job_type: str
    priority: JobPriority = JobPriority.NORMAL
    estimated_cost: float = 1.0
    max_attempts: int = 3
    attempts: int = 0
    status: JobStatus = JobStatus.QUEUED
    checkpoint: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=_utcnow)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    last_error: str | None = None


@dataclass(frozen=True)
class SchedulerEvent:
    """Observable scheduling event."""

    event_type: str
    job_id: str
    tenant_id: str
    timestamp: datetime
    detail: str = ""


class GlobalScheduler:
    """Fair, observable, budget-aware global job scheduler."""

    def __init__(self, config: SchedulerConfig | None = None) -> None:
        self.config = config or SchedulerConfig()
        self._jobs: dict[str, ScheduledJob] = {}
        self._quotas: dict[str, TenantQuota] = {}
        self._events: list[SchedulerEvent] = []

    def set_tenant_quota(
        self,
        tenant_id: str,
        *,
        max_concurrency: int | None = None,
        budget_limit: float | None = None,
    ) -> TenantQuota:
        """Configure or update a tenant's concurrency and budget quota."""
        existing = self._quotas.get(tenant_id)
        if existing is None:
            quota = TenantQuota(
                tenant_id=tenant_id,
                max_concurrency=(
                    max_concurrency
                    if max_concurrency is not None
                    else self.config.default_tenant_concurrency
                ),
                budget_limit=(
                    budget_limit
                    if budget_limit is not None
                    else self.config.default_tenant_budget
                ),
            )
            self._quotas[tenant_id] = quota
            return quota

        if max_concurrency is not None:
            existing.max_concurrency = max_concurrency
        if budget_limit is not None:
            existing.budget_limit = budget_limit
        return existing

    def get_tenant_quota(self, tenant_id: str) -> TenantQuota:
        """Return existing quota or initialize default quota for tenant."""
        if tenant_id not in self._quotas:
            return self.set_tenant_quota(tenant_id)
        return self._quotas[tenant_id]

    def enqueue(
        self,
        job_id: str,
        tenant_id: str,
        job_type: str,
        *,
        priority: JobPriority = JobPriority.NORMAL,
        estimated_cost: float = 1.0,
        max_attempts: int = 3,
        metadata: dict[str, Any] | None = None,
        created_at: datetime | None = None,
    ) -> ScheduledJob:
        """Add a new job to the scheduler queue."""
        if job_id in self._jobs:
            raise SchedulerError(f"Job '{job_id}' already exists")
        if estimated_cost < 0:
            raise SchedulerError("estimated_cost cannot be negative")

        self.get_tenant_quota(tenant_id)
        job = ScheduledJob(
            job_id=job_id,
            tenant_id=tenant_id,
            job_type=job_type,
            priority=priority,
            estimated_cost=estimated_cost,
            max_attempts=max_attempts,
            metadata=dict(metadata or {}),
            created_at=created_at or _utcnow(),
        )
        self._jobs[job_id] = job
        self._record_event("ENQUEUED", job, f"priority={priority.value}, cost={estimated_cost}")
        return job

    def get_job(self, job_id: str) -> ScheduledJob:
        """Retrieve a job by ID."""
        if job_id not in self._jobs:
            raise JobNotFoundError(f"Job '{job_id}' not found")
        return self._jobs[job_id]

    def _effective_score(self, job: ScheduledJob, now: datetime) -> tuple[float, int, float]:
        """Compute fair scheduling score: higher priority + aging, fewer active tenant jobs."""
        wait_seconds = max(0.0, (now - job.created_at).total_seconds())
        priority_score = job.priority.weight + (wait_seconds * self.config.aging_boost_per_second)
        quota = self.get_tenant_quota(job.tenant_id)
        # Prefer higher priority_score, then fewer active jobs for fairness, then older created_at
        return (priority_score, -quota.active_jobs, -job.created_at.timestamp())

    def dispatch_next(self, now: datetime | None = None) -> ScheduledJob | None:
        """Select and start the highest-scoring eligible job, or return None."""
        current_time = now or _utcnow()
        running_count = sum(1 for j in self._jobs.values() if j.status == JobStatus.RUNNING)
        if running_count >= self.config.max_global_concurrency:
            return None

        queued = [j for j in self._jobs.values() if j.status == JobStatus.QUEUED]
        if not queued:
            return None

        queued.sort(key=lambda j: self._effective_score(j, current_time), reverse=True)

        for job in queued:
            quota = self.get_tenant_quota(job.tenant_id)
            if quota.active_jobs >= quota.max_concurrency:
                self._record_event(
                    "SKIPPED_CONCURRENCY",
                    job,
                    f"tenant active={quota.active_jobs}/{quota.max_concurrency}",
                )
                continue
            if job.estimated_cost > quota.budget_remaining:
                self._record_event(
                    "SKIPPED_BUDGET",
                    job,
                    f"cost={job.estimated_cost} > remaining={quota.budget_remaining:.2f}",
                )
                continue

            job.status = JobStatus.RUNNING
            job.attempts += 1
            job.started_at = current_time
            quota.active_jobs += 1
            quota.budget_used += job.estimated_cost
            self._record_event("DISPATCHED", job, f"attempt={job.attempts}/{job.max_attempts}")
            return job

        return None

    def complete_job(
        self,
        job_id: str,
        *,
        actual_cost: float | None = None,
        now: datetime | None = None,
    ) -> ScheduledJob:
        """Mark a running job as completed and reconcile actual cost."""
        job = self.get_job(job_id)
        if job.status != JobStatus.RUNNING:
            raise InvalidJobStateError(f"Job '{job_id}' is {job.status.value}, expected running")

        quota = self.get_tenant_quota(job.tenant_id)
        quota.active_jobs = max(0, quota.active_jobs - 1)
        if actual_cost is not None:
            quota.budget_used = max(0.0, quota.budget_used - job.estimated_cost + actual_cost)

        job.status = JobStatus.COMPLETED
        job.completed_at = now or _utcnow()
        self._record_event("COMPLETED", job)
        return job

    def fail_job(
        self,
        job_id: str,
        *,
        error: str = "execution failed",
        now: datetime | None = None,
    ) -> ScheduledJob:
        """Mark a running job as failed and release its concurrency slot."""
        job = self.get_job(job_id)
        if job.status != JobStatus.RUNNING:
            raise InvalidJobStateError(f"Job '{job_id}' is {job.status.value}, expected running")

        quota = self.get_tenant_quota(job.tenant_id)
        quota.active_jobs = max(0, quota.active_jobs - 1)
        job.status = JobStatus.FAILED
        job.last_error = error
        job.completed_at = now or _utcnow()
        self._record_event("FAILED", job, error)
        return job

    def mark_interrupted(
        self,
        job_id: str,
        *,
        checkpoint: dict[str, Any] | None = None,
        reason: str = "worker interrupted",
    ) -> ScheduledJob:
        """Transition a running job to interrupted, releasing its slot and saving checkpoint."""
        job = self.get_job(job_id)
        if job.status != JobStatus.RUNNING:
            raise InvalidJobStateError(f"Job '{job_id}' is {job.status.value}, expected running")

        quota = self.get_tenant_quota(job.tenant_id)
        quota.active_jobs = max(0, quota.active_jobs - 1)
        # Refund estimated cost since work was interrupted before completion
        quota.budget_used = max(0.0, quota.budget_used - job.estimated_cost)

        if checkpoint is not None:
            job.checkpoint = dict(checkpoint)
        job.status = JobStatus.INTERRUPTED
        job.last_error = reason
        self._record_event("INTERRUPTED", job, reason)
        return job

    def recover_interrupted_jobs(self) -> list[ScheduledJob]:
        """Re-queue interrupted jobs within retry limits; fail those that exhausted attempts."""
        recovered: list[ScheduledJob] = []
        for job in self._jobs.values():
            if job.status != JobStatus.INTERRUPTED:
                continue
            if job.attempts < job.max_attempts:
                job.status = JobStatus.QUEUED
                self._record_event(
                    "RECOVERED",
                    job,
                    f"requeued attempt {job.attempts}/{job.max_attempts}",
                )
                recovered.append(job)
            else:
                job.status = JobStatus.FAILED
                job.completed_at = _utcnow()
                job.last_error = job.last_error or "max_attempts exceeded"
                self._record_event("FAILED", job, "max_attempts exceeded during recovery")
        return recovered

    def get_metrics(self) -> dict[str, Any]:
        """Return observable scheduler metrics and recent events."""
        counts = {status.value: 0 for status in JobStatus}
        for job in self._jobs.values():
            counts[job.status.value] += 1

        return {
            "counts": counts,
            "global_concurrency_used": counts[JobStatus.RUNNING.value],
            "global_concurrency_limit": self.config.max_global_concurrency,
            "tenants": {
                tid: {
                    "active_jobs": q.active_jobs,
                    "max_concurrency": q.max_concurrency,
                    "budget_used": q.budget_used,
                    "budget_limit": q.budget_limit,
                    "budget_remaining": q.budget_remaining,
                }
                for tid, q in self._quotas.items()
            },
            "event_count": len(self._events),
            "events": list(self._events),
        }

    def _record_event(self, event_type: str, job: ScheduledJob, detail: str = "") -> None:
        self._events.append(
            SchedulerEvent(
                event_type=event_type,
                job_id=job.job_id,
                tenant_id=job.tenant_id,
                timestamp=_utcnow(),
                detail=detail,
            )
        )
