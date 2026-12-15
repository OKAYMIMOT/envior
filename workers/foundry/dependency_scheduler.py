"""P7-05 — Dependency-aware scheduler engine.

Parallelizes safe independent tasks while minimizing critical-path time,
enforcing resource-aware concurrency, serializing conflicting file/schema/
migration ownership, cascading cancellation of obsolete tasks to downstream
work, applying backpressure & queue limits, and recording auditable scheduling
decisions.
"""

from __future__ import annotations

import math
import threading
import uuid
from collections import deque
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import UTC, datetime
from typing import Any

from packages.common_models.dependency_scheduler import (
    BackpressureStatus,
    CriticalPathAnalysis,
    OwnershipScope,
    ResourcePoolLimits,
    ResourceProfile,
    ScheduleDecisionReason,
    ScheduledTaskSpec,
    SchedulerSnapshot,
    SchedulingDecisionRecord,
    TaskExecutionState,
    TaskStatus,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized worker execution blueprint for isolated scheduled tasks",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic DAG, ownership, resource, and decision contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane scheduler route patterns and validation",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification and webhook dispatch worker container blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent handoff and task graph coordination data models",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Typed metadata and filter payload schemas for task/decision lookup",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flagged rollout and backpressure policy container blueprint",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent API resource lifecycle and status transition conventions",
    },
}

_TERMINAL_STATUSES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}
)


class SchedulerError(Exception):
    """Base error for dependency-aware scheduler operations."""


class CyclicDependencyError(SchedulerError, ValueError):
    """Raised when a task DAG contains a dependency cycle."""


class UnknownDependencyError(SchedulerError, KeyError):
    """Raised when a task declares a dependency on an unknown task ID."""


class QueueLimitExceededError(SchedulerError, RuntimeError):
    """Raised when submitting a task exceeds the configured max_queue_depth."""


def _normalize_path(path: str) -> str:
    """Normalize file paths for deterministic ownership conflict detection."""
    cleaned = path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.rstrip("/") if cleaned != "/" else cleaned


def _paths_overlap(path_a: str, path_b: str) -> bool:
    """Return True if two normalized paths match or one is a parent directory of the other."""
    a = _normalize_path(path_a)
    b = _normalize_path(path_b)
    if not a or not b:
        return False
    if a == b:
        return True
    return a.startswith(b + "/") or b.startswith(a + "/")


def _normalize_schema(schema: str) -> str:
    return schema.strip().lower()


def _schemas_overlap(schema_a: str, schema_b: str) -> bool:
    a = _normalize_schema(schema_a)
    b = _normalize_schema(schema_b)
    if not a or not b:
        return False
    if a == b or a == "*" or b == "*":
        return True
    return a.startswith(b + ".") or b.startswith(a + ".")


def detect_ownership_conflict(
    candidate: OwnershipScope,
    active: OwnershipScope,
) -> tuple[ScheduleDecisionReason, list[str]] | None:
    """Detect whether candidate conflicts with an active task's ownership scope.

    Returns `(reason, conflicting_resources)` or `None` if safe to run concurrently.
    Read-only access to the same file or schema is safe to parallelize.
    """
    # 1. Exclusive migration serialization: serialize against any other migration or schema writer
    if candidate.exclusive_migration or active.exclusive_migration:
        candidate_touches_schema = bool(
            candidate.exclusive_migration or candidate.write_schemas or candidate.read_schemas
        )
        active_touches_schema = bool(
            active.exclusive_migration or active.write_schemas or active.read_schemas
        )
        if candidate_touches_schema and active_touches_schema:
            schemas = sorted(
                {
                    *(_normalize_schema(s) for s in candidate.write_schemas),
                    *(_normalize_schema(s) for s in active.write_schemas),
                    "exclusive_migration",
                }
            )
            return ScheduleDecisionReason.MIGRATION_SERIALIZED, schemas

    # 2. Schema write-write or read-write conflicts
    schema_conflicts: set[str] = set()
    for cw in candidate.write_schemas:
        for aw in active.write_schemas:
            if _schemas_overlap(cw, aw):
                schema_conflicts.add(_normalize_schema(cw))
        for ar in active.read_schemas:
            if _schemas_overlap(cw, ar):
                schema_conflicts.add(_normalize_schema(cw))
    for cr in candidate.read_schemas:
        for aw in active.write_schemas:
            if _schemas_overlap(cr, aw):
                schema_conflicts.add(_normalize_schema(aw))
    if schema_conflicts:
        return ScheduleDecisionReason.SCHEMA_OWNERSHIP_CONFLICT, sorted(schema_conflicts)

    # 3. File write-write or read-write conflicts
    file_conflicts: set[str] = set()
    for cw in candidate.write_files:
        for aw in active.write_files:
            if _paths_overlap(cw, aw):
                file_conflicts.add(_normalize_path(cw))
        for ar in active.read_files:
            if _paths_overlap(cw, ar):
                file_conflicts.add(_normalize_path(cw))
    for cr in candidate.read_files:
        for aw in active.write_files:
            if _paths_overlap(cr, aw):
                file_conflicts.add(_normalize_path(aw))
    if file_conflicts:
        return ScheduleDecisionReason.FILE_OWNERSHIP_CONFLICT, sorted(file_conflicts)

    return None


class TaskDAG:
    """Directed Acyclic Graph of scheduled tasks with critical-path computation."""

    def __init__(self, tasks: list[ScheduledTaskSpec] | None = None) -> None:
        self._tasks: dict[str, ScheduledTaskSpec] = {}
        self._dependents: dict[str, list[str]] = {}
        if tasks:
            self.add_tasks(tasks)

    @property
    def tasks(self) -> dict[str, ScheduledTaskSpec]:
        return dict(self._tasks)

    def add_tasks(self, tasks: list[ScheduledTaskSpec]) -> None:
        """Add multiple tasks atomically, validating uniqueness, dependencies, and acyclicity."""
        new_tasks = dict(self._tasks)
        for task in tasks:
            if task.task_id in new_tasks:
                raise ValueError(f"Duplicate task_id '{task.task_id}' in DAG.")
            new_tasks[task.task_id] = task

        for task in new_tasks.values():
            for dep in task.dependencies:
                if dep not in new_tasks:
                    raise UnknownDependencyError(
                        f"Task '{task.task_id}' depends on unknown task '{dep}'."
                    )

        dependents: dict[str, list[str]] = {tid: [] for tid in new_tasks}
        for task in new_tasks.values():
            for dep in task.dependencies:
                dependents[dep].append(task.task_id)

        # Validate acyclicity via Kahn's algorithm
        self._validate_acyclic(new_tasks, dependents)
        self._tasks = new_tasks
        self._dependents = dependents

    def add_task(self, task: ScheduledTaskSpec) -> None:
        """Add a single task to the DAG, validating dependencies and acyclicity."""
        self.add_tasks([task])

    @staticmethod
    def _validate_acyclic(
        tasks: dict[str, ScheduledTaskSpec],
        dependents: dict[str, list[str]],
    ) -> list[str]:
        in_degree: dict[str, int] = {tid: len(t.dependencies) for tid, t in tasks.items()}
        queue: deque[str] = deque(sorted(tid for tid, deg in in_degree.items() if deg == 0))
        order: list[str] = []
        while queue:
            current = queue.popleft()
            order.append(current)
            for nxt in sorted(dependents.get(current, [])):
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    queue.append(nxt)
        if len(order) != len(tasks):
            cyclic = sorted(tid for tid, deg in in_degree.items() if deg > 0)
            raise CyclicDependencyError(
                f"Dependency cycle detected involving tasks: {', '.join(cyclic)}"
            )
        return order

    def topological_order(self) -> list[str]:
        """Return a deterministic topological ordering of all task IDs."""
        return self._validate_acyclic(self._tasks, self._dependents)

    def descendants(self, task_id: str) -> list[str]:
        """Return all transitive downstream dependent task IDs in BFS order."""
        if task_id not in self._tasks:
            raise KeyError(f"Task '{task_id}' not found in DAG.")
        visited: list[str] = []
        seen: set[str] = set()
        queue: deque[str] = deque(sorted(self._dependents.get(task_id, [])))
        while queue:
            curr = queue.popleft()
            if curr in seen:
                continue
            seen.add(curr)
            visited.append(curr)
            for nxt in sorted(self._dependents.get(curr, [])):
                if nxt not in seen:
                    queue.append(nxt)
        return visited

    def compute_critical_path(self) -> CriticalPathAnalysis:
        """Compute forward/backward critical-path timings, slack, and bottom-level weights."""
        if not self._tasks:
            return CriticalPathAnalysis()

        topo = self.topological_order()
        earliest_start: dict[str, int] = {}
        earliest_finish: dict[str, int] = {}

        for tid in topo:
            task = self._tasks[tid]
            es = max((earliest_finish[d] for d in task.dependencies), default=0)
            earliest_start[tid] = es
            earliest_finish[tid] = es + task.estimated_duration_ms

        makespan = max(earliest_finish.values(), default=0)
        total_work = sum(t.estimated_duration_ms for t in self._tasks.values())

        latest_start: dict[str, int] = {}
        latest_finish: dict[str, int] = {}
        bottom_level_weight: dict[str, int] = {}

        for tid in reversed(topo):
            task = self._tasks[tid]
            children = self._dependents.get(tid, [])
            if not children:
                lf = makespan
                weight = task.estimated_duration_ms
            else:
                lf = min(latest_start[c] for c in children)
                weight = task.estimated_duration_ms + max(bottom_level_weight[c] for c in children)
            latest_finish[tid] = lf
            latest_start[tid] = lf - task.estimated_duration_ms
            bottom_level_weight[tid] = weight

        slack: dict[str, int] = {tid: latest_start[tid] - earliest_start[tid] for tid in topo}

        # Reconstruct one primary critical path from root(s) with slack == 0
        critical_path: list[str] = []
        zero_slack_roots = [
            tid for tid in topo if not self._tasks[tid].dependencies and slack[tid] == 0
        ]
        if zero_slack_roots:
            curr = max(
                zero_slack_roots,
                key=lambda tid: (bottom_level_weight[tid], -topo.index(tid)),
            )
            critical_path.append(curr)
            while True:
                next_candidates = [
                    c
                    for c in self._dependents.get(curr, [])
                    if slack[c] == 0 and earliest_start[c] == earliest_finish[curr]
                ]
                if not next_candidates:
                    break
                curr = max(
                    next_candidates,
                    key=lambda tid: (bottom_level_weight[tid], -topo.index(tid)),
                )
                critical_path.append(curr)

        speedup = round(total_work / makespan, 3) if makespan > 0 else 1.0
        return CriticalPathAnalysis(
            critical_path_task_ids=critical_path,
            critical_path_duration_ms=makespan,
            total_work_ms=total_work,
            theoretical_speedup=max(1.0, speedup),
            earliest_start_ms=earliest_start,
            earliest_finish_ms=earliest_finish,
            latest_start_ms=latest_start,
            slack_ms=slack,
            task_critical_path_weight_ms=bottom_level_weight,
        )


class DependencyAwareScheduler:
    """Dependency-aware, critical-path, resource- and ownership-safe task scheduler."""

    def __init__(
        self,
        *,
        plan_id: str | None = None,
        tasks: list[ScheduledTaskSpec] | None = None,
        limits: ResourcePoolLimits | None = None,
    ) -> None:
        self.plan_id = plan_id or f"sched-{uuid.uuid4().hex[:10]}"
        self.created_at = datetime.now(UTC)
        self.limits = limits or ResourcePoolLimits()
        self._lock = threading.RLock()
        self._dag = TaskDAG()
        self._states: dict[str, TaskExecutionState] = {}
        self._decisions: list[SchedulingDecisionRecord] = []
        self._critical_path = CriticalPathAnalysis()
        if tasks:
            self.submit_tasks(tasks)

    def _record_decision(
        self,
        *,
        task_id: str,
        action: str,
        reason: ScheduleDecisionReason,
        detail: str,
        blocking_task_ids: list[str] | None = None,
        conflicting_resources: list[str] | None = None,
    ) -> SchedulingDecisionRecord:
        cp_weight = self._critical_path.task_critical_path_weight_ms.get(task_id, 0)
        record = SchedulingDecisionRecord(
            decision_id=f"dec-{uuid.uuid4().hex[:10]}",
            task_id=task_id,
            action=action,
            reason=reason,
            detail=detail,
            critical_path_ms=cp_weight,
            blocking_task_ids=sorted(set(blocking_task_ids or [])),
            conflicting_resources=sorted(set(conflicting_resources or [])),
        )
        self._decisions.append(record)
        return record

    def _queued_count(self) -> int:
        return sum(
            1 for s in self._states.values() if s.status in {TaskStatus.PENDING, TaskStatus.QUEUED}
        )

    def _running_task_ids(self) -> list[str]:
        return [tid for tid, s in self._states.items() if s.status == TaskStatus.RUNNING]

    def _active_resources(self) -> ResourceProfile:
        cpu = 0.0
        mem = 0
        gpu = 0.0
        io_slots = 0
        for tid in self._running_task_ids():
            res = self._dag.tasks[tid].resources
            cpu += res.cpu_units
            mem += res.memory_mb
            gpu += res.gpu_units
            io_slots += res.io_slots
        return ResourceProfile(
            cpu_units=round(cpu, 4),
            memory_mb=mem,
            gpu_units=round(gpu, 4),
            io_slots=io_slots,
        )

    def _fits_resources(self, spec: ScheduledTaskSpec) -> tuple[bool, list[str]]:
        active = self._active_resources()
        exceeded: list[str] = []
        if active.cpu_units + spec.resources.cpu_units > self.limits.max_cpu_units + 1e-9:
            exceeded.append(
                f"cpu:{active.cpu_units + spec.resources.cpu_units:.2f}/{self.limits.max_cpu_units:.2f}"
            )
        if active.memory_mb + spec.resources.memory_mb > self.limits.max_memory_mb:
            exceeded.append(
                f"memory_mb:{active.memory_mb + spec.resources.memory_mb}/{self.limits.max_memory_mb}"
            )
        if active.gpu_units + spec.resources.gpu_units > self.limits.max_gpu_units + 1e-9:
            exceeded.append(
                f"gpu:{active.gpu_units + spec.resources.gpu_units:.2f}/{self.limits.max_gpu_units:.2f}"
            )
        if active.io_slots + spec.resources.io_slots > self.limits.max_io_slots:
            exceeded.append(
                f"io_slots:{active.io_slots + spec.resources.io_slots}/{self.limits.max_io_slots}"
            )
        return (len(exceeded) == 0), exceeded

    def backpressure_status(self) -> BackpressureStatus:
        """Compute current queue utilization and backpressure state."""
        with self._lock:
            queued = self._queued_count()
            running = len(self._running_task_ids())
            max_q = self.limits.max_queue_depth
            ratio = round(queued / max_q, 4) if max_q > 0 else 0.0
            watermark_count = math.ceil(max_q * self.limits.backpressure_high_watermark)
            active = queued >= watermark_count
            if queued >= max_q:
                reason = f"queue_full ({queued}/{max_q})"
            elif active:
                reason = (
                    f"high_watermark_reached ({queued}/{max_q}, "
                    f"threshold={watermark_count})"
                )
            else:
                reason = "nominal"
            return BackpressureStatus(
                active=active,
                queued_count=queued,
                running_count=running,
                max_queue_depth=max_q,
                utilization_ratio=ratio,
                reason=reason,
            )

    def _refresh_critical_path_metadata(self) -> None:
        self._critical_path = self._dag.compute_critical_path()
        cp_set = set(self._critical_path.critical_path_task_ids)
        for tid, state in self._states.items():
            state.critical_path_weight_ms = self._critical_path.task_critical_path_weight_ms.get(
                tid, state.estimated_duration_ms
            )
            state.slack_ms = self._critical_path.slack_ms.get(tid, 0)
            state.is_on_critical_path = tid in cp_set

    def submit_tasks(self, tasks: list[ScheduledTaskSpec]) -> list[TaskExecutionState]:
        """Submit a batch of tasks into the DAG, enforcing queue limits and backpressure."""
        with self._lock:
            current_queued = self._queued_count()
            if current_queued + len(tasks) > self.limits.max_queue_depth:
                rejected_id = tasks[0].task_id if tasks else "batch"
                self._record_decision(
                    task_id=rejected_id,
                    action="rejected",
                    reason=ScheduleDecisionReason.QUEUE_LIMIT_EXCEEDED,
                    detail=(
                        f"Queue limit exceeded: queued={current_queued} + incoming={len(tasks)} "
                        f"> max_queue_depth={self.limits.max_queue_depth}."
                    ),
                )
                raise QueueLimitExceededError(
                    f"Queue limit exceeded ({current_queued + len(tasks)} > "
                    f"{self.limits.max_queue_depth})."
                )

            self._dag.add_tasks(tasks)
            created: list[TaskExecutionState] = []
            for task in tasks:
                state = TaskExecutionState(
                    task_id=task.task_id,
                    name=task.name,
                    status=TaskStatus.QUEUED,
                    dependencies=list(task.dependencies),
                    estimated_duration_ms=task.estimated_duration_ms,
                )
                self._states[task.task_id] = state
                created.append(state)

            self._refresh_critical_path_metadata()

            bp = self.backpressure_status()
            if bp.active and tasks:
                self._record_decision(
                    task_id=tasks[-1].task_id,
                    action="backpressure",
                    reason=ScheduleDecisionReason.BACKPRESSURE_ACTIVE,
                    detail=f"Backpressure active after enqueue: {bp.reason}.",
                )
            return created

    def submit_task(self, task: ScheduledTaskSpec) -> TaskExecutionState:
        """Submit a single task into the DAG."""
        return self.submit_tasks([task])[0]

    def schedule_next(self) -> list[str]:
        """Select and start all eligible tasks respecting DAG, critical path, resources, and ownership.

        Returns the ordered list of newly started task IDs.
        """
        with self._lock:
            ready_candidates: list[str] = []

            for tid, state in self._states.items():
                if state.status not in {TaskStatus.PENDING, TaskStatus.QUEUED}:
                    continue

                spec = self._dag.tasks[tid]
                failed_or_cancelled = [
                    d
                    for d in spec.dependencies
                    if self._states[d].status in {TaskStatus.FAILED, TaskStatus.CANCELLED}
                ]
                if failed_or_cancelled:
                    state.status = TaskStatus.CANCELLED
                    state.finished_at = datetime.now(UTC)
                    state.cancel_reason = (
                        f"Upstream dependency stopped: {', '.join(failed_or_cancelled)}"
                    )
                    self._record_decision(
                        task_id=tid,
                        action="cancelled",
                        reason=ScheduleDecisionReason.CANCELLED_UPSTREAM_CASCADE,
                        detail=state.cancel_reason,
                        blocking_task_ids=failed_or_cancelled,
                    )
                    continue

                incomplete_deps = [
                    d for d in spec.dependencies if self._states[d].status != TaskStatus.COMPLETED
                ]
                if incomplete_deps:
                    self._record_decision(
                        task_id=tid,
                        action="delayed",
                        reason=ScheduleDecisionReason.WAITING_ON_DEPENDENCIES,
                        detail=f"Waiting on dependencies: {', '.join(incomplete_deps)}.",
                        blocking_task_ids=incomplete_deps,
                    )
                    continue

                ready_candidates.append(tid)

            # Critical-path-first ordering:
            # 1) Highest remaining critical-path weight (bottom-level duration)
            # 2) Highest explicit priority
            # 3) Lowest slack (zero-slack critical path first)
            # 4) Deterministic task_id tie-break
            ready_candidates.sort(
                key=lambda tid: (
                    -self._states[tid].critical_path_weight_ms,
                    -self._dag.tasks[tid].priority,
                    self._states[tid].slack_ms,
                    tid,
                )
            )

            dispatched: list[str] = []
            for tid in ready_candidates:
                spec = self._dag.tasks[tid]
                running_ids = self._running_task_ids()

                if len(running_ids) >= self.limits.max_concurrent_tasks:
                    self._record_decision(
                        task_id=tid,
                        action="delayed",
                        reason=ScheduleDecisionReason.CONCURRENCY_LIMIT_REACHED,
                        detail=(
                            f"Concurrency limit reached "
                            f"({len(running_ids)}/{self.limits.max_concurrent_tasks})."
                        ),
                        blocking_task_ids=running_ids,
                    )
                    continue

                fits, exceeded = self._fits_resources(spec)
                if not fits:
                    self._record_decision(
                        task_id=tid,
                        action="delayed",
                        reason=ScheduleDecisionReason.RESOURCE_CAPACITY_EXCEEDED,
                        detail=f"Insufficient pool resources: {', '.join(exceeded)}.",
                        blocking_task_ids=running_ids,
                        conflicting_resources=exceeded,
                    )
                    continue

                # Check file / schema / migration ownership against all running tasks
                conflict_found = False
                for active_id in running_ids:
                    active_spec = self._dag.tasks[active_id]
                    conflict = detect_ownership_conflict(spec.ownership, active_spec.ownership)
                    if conflict is not None:
                        reason, conflicting_res = conflict
                        self._record_decision(
                            task_id=tid,
                            action="delayed",
                            reason=reason,
                            detail=(
                                f"Serialized behind running task '{active_id}' due to "
                                f"{reason.value} on {', '.join(conflicting_res)}."
                            ),
                            blocking_task_ids=[active_id],
                            conflicting_resources=conflicting_res,
                        )
                        conflict_found = True
                        break
                if conflict_found:
                    continue

                # Dispatch task
                state = self._states[tid]
                state.status = TaskStatus.RUNNING
                state.started_at = datetime.now(UTC)
                dispatched.append(tid)

                dispatch_reason = (
                    ScheduleDecisionReason.CRITICAL_PATH_PRIORITY
                    if state.is_on_critical_path
                    else ScheduleDecisionReason.CONCURRENT_READY
                )
                self._record_decision(
                    task_id=tid,
                    action="scheduled",
                    reason=dispatch_reason,
                    detail=(
                        f"Dispatched '{tid}' (cp_weight={state.critical_path_weight_ms}ms, "
                        f"slack={state.slack_ms}ms, priority={spec.priority})."
                    ),
                )

            return dispatched

    def complete_task(
        self, task_id: str, result: dict[str, Any] | None = None
    ) -> TaskExecutionState:
        """Mark a running task completed and release its resources and ownership locks."""
        with self._lock:
            state = self._require_state(task_id)
            if state.status != TaskStatus.RUNNING:
                raise ValueError(
                    f"Cannot complete task '{task_id}' from status '{state.status.value}'."
                )
            state.status = TaskStatus.COMPLETED
            state.finished_at = datetime.now(UTC)
            state.result = dict(result or {})
            self._record_decision(
                task_id=task_id,
                action="completed",
                reason=ScheduleDecisionReason.TASK_COMPLETED,
                detail=f"Task '{task_id}' completed and released resources/ownership locks.",
            )
            return state

    def fail_task(
        self, task_id: str, error: str, *, cascade_cancel: bool = True
    ) -> list[str]:
        """Mark a running task failed and optionally cancel all downstream descendants."""
        with self._lock:
            state = self._require_state(task_id)
            if state.status in _TERMINAL_STATUSES:
                raise ValueError(
                    f"Cannot fail task '{task_id}' already in terminal status '{state.status.value}'."
                )
            state.status = TaskStatus.FAILED
            state.finished_at = datetime.now(UTC)
            state.error = error
            self._record_decision(
                task_id=task_id,
                action="failed",
                reason=ScheduleDecisionReason.TASK_FAILED,
                detail=f"Task '{task_id}' failed: {error}",
            )
            cascaded: list[str] = []
            if cascade_cancel:
                for desc_id in self._dag.descendants(task_id):
                    desc_state = self._states[desc_id]
                    if desc_state.status not in _TERMINAL_STATUSES:
                        desc_state.status = TaskStatus.CANCELLED
                        desc_state.finished_at = datetime.now(UTC)
                        desc_state.cancel_reason = f"Upstream task '{task_id}' failed."
                        self._record_decision(
                            task_id=desc_id,
                            action="cancelled",
                            reason=ScheduleDecisionReason.DEPENDENCY_FAILED,
                            detail=desc_state.cancel_reason,
                            blocking_task_ids=[task_id],
                        )
                        cascaded.append(desc_id)
            return cascaded

    def cancel_task(
        self, task_id: str, *, reason: str = "obsolete", cascade: bool = True
    ) -> list[str]:
        """Cancel an obsolete task and optionally cascade cancellation to all downstream work."""
        with self._lock:
            state = self._require_state(task_id)
            cancelled: list[str] = []
            if state.status not in _TERMINAL_STATUSES:
                state.status = TaskStatus.CANCELLED
                state.finished_at = datetime.now(UTC)
                state.cancel_reason = reason
                self._record_decision(
                    task_id=task_id,
                    action="cancelled",
                    reason=ScheduleDecisionReason.CANCELLED_OBSOLETE,
                    detail=f"Cancelled obsolete task '{task_id}': {reason}",
                )
                cancelled.append(task_id)

            if cascade:
                for desc_id in self._dag.descendants(task_id):
                    desc_state = self._states[desc_id]
                    if desc_state.status not in _TERMINAL_STATUSES:
                        desc_state.status = TaskStatus.CANCELLED
                        desc_state.finished_at = datetime.now(UTC)
                        desc_state.cancel_reason = (
                            f"Cancelled downstream of '{task_id}' ({reason})."
                        )
                        self._record_decision(
                            task_id=desc_id,
                            action="cancelled",
                            reason=ScheduleDecisionReason.CANCELLED_UPSTREAM_CASCADE,
                            detail=desc_state.cancel_reason,
                            blocking_task_ids=[task_id],
                        )
                        cancelled.append(desc_id)
            return cancelled

    def run_all(
        self,
        executor: Callable[[ScheduledTaskSpec], dict[str, Any]],
        *,
        on_before_dispatch: Callable[[DependencyAwareScheduler], None] | None = None,
    ) -> SchedulerSnapshot:
        """Execute all tasks in the DAG concurrently respecting every scheduler constraint."""
        max_workers = max(1, self.limits.max_concurrent_tasks)
        in_flight: dict[Future[dict[str, Any]], str] = {}

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            while True:
                if on_before_dispatch is not None:
                    on_before_dispatch(self)

                newly_dispatched = self.schedule_next()
                for tid in newly_dispatched:
                    spec = self._dag.tasks[tid]
                    fut = pool.submit(executor, spec)
                    in_flight[fut] = tid

                if not in_flight:
                    break

                done, _ = wait(in_flight.keys(), return_when=FIRST_COMPLETED)
                for fut in done:
                    tid = in_flight.pop(fut)
                    with self._lock:
                        # Task may have been cancelled while running
                        if self._states[tid].status == TaskStatus.CANCELLED:
                            continue
                    try:
                        result = fut.result()
                        self.complete_task(tid, result=result if isinstance(result, dict) else {})
                    except Exception as exc:  # noqa: BLE001
                        self.fail_task(tid, error=str(exc), cascade_cancel=True)

        return self.snapshot()

    def _require_state(self, task_id: str) -> TaskExecutionState:
        if task_id not in self._states:
            raise KeyError(f"Task '{task_id}' not found in scheduler plan '{self.plan_id}'.")
        return self._states[task_id]

    def get_decisions(
        self,
        *,
        task_id: str | None = None,
        action: str | None = None,
    ) -> list[SchedulingDecisionRecord]:
        with self._lock:
            records = list(self._decisions)
            if task_id is not None:
                records = [r for r in records if r.task_id == task_id]
            if action is not None:
                records = [r for r in records if r.action == action]
            return records

    def snapshot(self) -> SchedulerSnapshot:
        """Return a complete JSON-serializable snapshot of the scheduler state."""
        with self._lock:
            return SchedulerSnapshot(
                plan_id=self.plan_id,
                created_at=self.created_at,
                critical_path=self._critical_path.model_copy(deep=True),
                backpressure=self.backpressure_status(),
                active_resources=self._active_resources(),
                limits=self.limits.model_copy(deep=True),
                tasks={
                    tid: state.model_copy(deep=True) for tid, state in self._states.items()
                },
                decisions=[d.model_copy(deep=True) for d in self._decisions],
                l3_capabilities_reused=sorted(L3_VERIFIED_CAPABILITIES.keys()),
            )


class SchedulerRegistry:
    """In-memory registry of DependencyAwareScheduler plans for the Control Plane API."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._plans: dict[str, DependencyAwareScheduler] = {}

    def create_plan(
        self,
        *,
        plan_id: str | None = None,
        tasks: list[ScheduledTaskSpec] | None = None,
        limits: ResourcePoolLimits | None = None,
    ) -> DependencyAwareScheduler:
        with self._lock:
            scheduler = DependencyAwareScheduler(
                plan_id=plan_id,
                tasks=tasks,
                limits=limits,
            )
            if scheduler.plan_id in self._plans:
                raise ValueError(f"Scheduler plan '{scheduler.plan_id}' already exists.")
            self._plans[scheduler.plan_id] = scheduler
            return scheduler

    def get_plan(self, plan_id: str) -> DependencyAwareScheduler | None:
        with self._lock:
            return self._plans.get(plan_id)

    def list_plans(self) -> list[dict[str, Any]]:
        with self._lock:
            summaries: list[dict[str, Any]] = []
            for plan_id, sched in self._plans.items():
                snap = sched.snapshot()
                summaries.append(
                    {
                        "plan_id": plan_id,
                        "created_at": snap.created_at,
                        "task_count": len(snap.tasks),
                        "critical_path_duration_ms": snap.critical_path.critical_path_duration_ms,
                        "backpressure_active": snap.backpressure.active,
                        "queued_count": snap.backpressure.queued_count,
                        "running_count": snap.backpressure.running_count,
                    }
                )
            return summaries
