"""FastAPI Control Plane API routes for P7-05 Dependency-Aware Scheduler."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.dependency_scheduler import (
    ScheduledTaskSpec,
    SchedulerPlanRequest,
    TaskCancelRequest,
    TaskCompletionRequest,
    TaskFailureRequest,
)
from workers.foundry.dependency_scheduler import (
    L3_VERIFIED_CAPABILITIES,
    CyclicDependencyError,
    QueueLimitExceededError,
    SchedulerRegistry,
    UnknownDependencyError,
)

router = APIRouter(
    prefix="/api/v1/scheduler",
    tags=["dependency-scheduler"],
)

_REGISTRY = SchedulerRegistry()


def get_scheduler_registry() -> SchedulerRegistry:
    """Return the active in-process SchedulerRegistry."""
    return _REGISTRY


def reset_scheduler_registry() -> None:
    """Reset the in-process SchedulerRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = SchedulerRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P7-05."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/plans", status_code=status.HTTP_201_CREATED)
def create_schedule_plan(req: SchedulerPlanRequest) -> dict[str, Any]:
    """Create a new dependency-aware scheduler plan and compute its critical path."""
    try:
        scheduler = get_scheduler_registry().create_plan(
            plan_id=req.plan_id,
            tasks=req.tasks,
            limits=req.limits,
        )
    except QueueLimitExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc
    except (CyclicDependencyError, UnknownDependencyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return scheduler.snapshot().model_dump(mode="json")


@router.get("/plans")
def list_schedule_plans() -> list[dict[str, Any]]:
    """List summary records of all active scheduler plans."""
    return get_scheduler_registry().list_plans()


@router.get("/plans/{plan_id}")
def get_schedule_plan(plan_id: str) -> dict[str, Any]:
    """Retrieve the full snapshot for a scheduler plan."""
    scheduler = get_scheduler_registry().get_plan(plan_id)
    if scheduler is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scheduler plan '{plan_id}' not found.",
        )
    return scheduler.snapshot().model_dump(mode="json")


@router.post("/plans/{plan_id}/tasks", status_code=status.HTTP_201_CREATED)
def submit_task_to_plan(plan_id: str, task: ScheduledTaskSpec) -> dict[str, Any]:
    """Dynamically enqueue a task into an existing scheduler plan."""
    scheduler = get_scheduler_registry().get_plan(plan_id)
    if scheduler is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scheduler plan '{plan_id}' not found.",
        )
    try:
        state = scheduler.submit_task(task)
    except QueueLimitExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc
    except (CyclicDependencyError, UnknownDependencyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return {
        "task": state.model_dump(mode="json"),
        "backpressure": scheduler.backpressure_status().model_dump(mode="json"),
    }


@router.post("/plans/{plan_id}/dispatch")
def dispatch_ready_tasks(plan_id: str) -> dict[str, Any]:
    """Run one critical-path, resource- and ownership-safe scheduling pass."""
    scheduler = get_scheduler_registry().get_plan(plan_id)
    if scheduler is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scheduler plan '{plan_id}' not found.",
        )
    dispatched = scheduler.schedule_next()
    return {
        "plan_id": plan_id,
        "dispatched_task_ids": dispatched,
        "snapshot": scheduler.snapshot().model_dump(mode="json"),
    }


@router.post("/plans/{plan_id}/tasks/{task_id}/complete")
def complete_scheduled_task(
    plan_id: str, task_id: str, req: TaskCompletionRequest
) -> dict[str, Any]:
    """Mark a running task complete and release its resources and ownership locks."""
    scheduler = get_scheduler_registry().get_plan(plan_id)
    if scheduler is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scheduler plan '{plan_id}' not found.",
        )
    try:
        state = scheduler.complete_task(task_id, result=req.result)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return state.model_dump(mode="json")


@router.post("/plans/{plan_id}/tasks/{task_id}/fail")
def fail_scheduled_task(
    plan_id: str, task_id: str, req: TaskFailureRequest
) -> dict[str, Any]:
    """Mark a task failed and optionally cascade cancellation downstream."""
    scheduler = get_scheduler_registry().get_plan(plan_id)
    if scheduler is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scheduler plan '{plan_id}' not found.",
        )
    try:
        cascaded = scheduler.fail_task(
            task_id, error=req.error, cascade_cancel=req.cascade_cancel
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "task_id": task_id,
        "status": "failed",
        "cascaded_cancelled_task_ids": cascaded,
    }


@router.post("/plans/{plan_id}/tasks/{task_id}/cancel")
def cancel_scheduled_task(
    plan_id: str, task_id: str, req: TaskCancelRequest
) -> dict[str, Any]:
    """Cancel an obsolete task and optionally stop all downstream dependent work."""
    scheduler = get_scheduler_registry().get_plan(plan_id)
    if scheduler is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scheduler plan '{plan_id}' not found.",
        )
    try:
        cancelled = scheduler.cancel_task(
            task_id, reason=req.reason, cascade=req.cascade
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "plan_id": plan_id,
        "cancelled_task_ids": cancelled,
    }


@router.get("/plans/{plan_id}/decisions")
def list_scheduling_decisions(
    plan_id: str,
    task_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """Inspect auditable scheduling decisions explaining task ordering and delays."""
    scheduler = get_scheduler_registry().get_plan(plan_id)
    if scheduler is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scheduler plan '{plan_id}' not found.",
        )
    return [
        d.model_dump(mode="json")
        for d in scheduler.get_decisions(task_id=task_id, action=action)
    ]
