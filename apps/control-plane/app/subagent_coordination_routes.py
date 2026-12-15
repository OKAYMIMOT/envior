"""FastAPI Control Plane API routes for LM-10 — Dynamic Subagent Coordination."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.agent_orchestration.agent_contracts import FileConflictError
from packages.agent_orchestration.subagent_coordination import (
    DynamicSubagentCoordinator,
    UnauthorizedProfileError,
)
from packages.agent_orchestration.subagent_delegation import DelegationError
from packages.agent_orchestration.task_assignment import ContractValidationError
from packages.common_models.subagent_coordination import CreateCoordinationPlanRequest
from packages.common_models.subagent_delegation import RecoverSubtaskRequest
from workers.foundry.dependency_scheduler import (
    CyclicDependencyError,
    UnknownDependencyError,
)

router = APIRouter(
    prefix="/api/v1/subagent-coordination",
    tags=["subagent-coordination"],
)

_COORDINATOR = DynamicSubagentCoordinator()


def get_subagent_coordinator() -> DynamicSubagentCoordinator:
    """Return the active in-process DynamicSubagentCoordinator."""
    return _COORDINATOR


def reset_subagent_coordinator() -> None:
    """Reset the in-process DynamicSubagentCoordinator (used in tests)."""
    global _COORDINATOR
    _COORDINATOR = DynamicSubagentCoordinator()


@router.get("/policies")
def list_agent_profile_policies() -> list[dict[str, Any]]:
    """List configured agent-to-specialist-profile policies."""
    return [p.model_dump(mode="json") for p in get_subagent_coordinator().list_policies()]


@router.post("/plans", status_code=status.HTTP_201_CREATED)
def create_coordination_plan(request: CreateCoordinationPlanRequest) -> dict[str, Any]:
    """Create a coordinated multi-agent plan with specialist profile and conflict checks."""
    try:
        plan = get_subagent_coordinator().create_coordination_plan(
            parent_task_id=request.parent_task_id,
            parent_workflow_id=request.parent_workflow_id,
            parent_objective=request.parent_objective,
            parent_context=request.parent_context,
            subtasks=request.subtasks,
            max_parallel=request.max_parallel,
        )
    except (
        UnauthorizedProfileError,
        DelegationError,
        ContractValidationError,
        CyclicDependencyError,
        UnknownDependencyError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except FileConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return plan.model_dump(mode="json")


@router.get("/plans")
def list_coordination_plans() -> list[dict[str, Any]]:
    """List all registered LM-10 coordination plans."""
    return [p.model_dump(mode="json") for p in get_subagent_coordinator().list_plans()]


@router.get("/plans/{plan_id}")
def get_coordination_plan(plan_id: str) -> dict[str, Any]:
    """Retrieve a single LM-10 coordination plan by plan_id."""
    plan = get_subagent_coordinator().get_plan(plan_id)
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown coordination plan '{plan_id}'.",
        )
    return plan.model_dump(mode="json")


@router.post("/plans/{plan_id}/execute")
def execute_coordination_plan(plan_id: str) -> dict[str, Any]:
    """Execute a coordination plan over shared model sessions and return aggregated report."""
    try:
        report = get_subagent_coordinator().execute_plan(plan_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return report.model_dump(mode="json")


@router.post("/plans/{plan_id}/subtasks/{subtask_id}/recover")
def recover_coordinated_subtask(
    plan_id: str,
    subtask_id: str,
    request: RecoverSubtaskRequest,
) -> dict[str, Any]:
    """Recover a failed or blocked subtask within a coordination plan."""
    try:
        return get_subagent_coordinator().recover_subtask(
            plan_id,
            subtask_id,
            action=request.action,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except DelegationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get("/sessions/summary")
def get_shared_session_summary() -> dict[str, Any]:
    """Inspect cumulative shared model session reuse across coordinated subagents."""
    return get_subagent_coordinator().get_shared_session_summary().model_dump(mode="json")
