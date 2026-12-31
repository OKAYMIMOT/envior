"""FastAPI Control Plane API routes for PR IA-04 Dynamic Subagent Delegation."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.agent_orchestration.agent_contracts import (
    L3_VERIFIED_CAPABILITIES,
    FileConflictError,
)
from packages.agent_orchestration.subagent_delegation import (
    DelegationError,
    DynamicSubagentDelegator,
)
from packages.agent_orchestration.task_assignment import ContractValidationError
from packages.common_models.subagent_delegation import (
    CancelSubagentRequest,
    CreateDelegationPlanRequest,
    RecoverSubtaskRequest,
    ReportBlockerRequest,
)
from workers.foundry.dependency_scheduler import (
    CyclicDependencyError,
    UnknownDependencyError,
)

router = APIRouter(
    prefix="/api/v1/subagent-delegation",
    tags=["subagent-delegation"],
)

_DELEGATOR = DynamicSubagentDelegator()


def get_subagent_delegator() -> DynamicSubagentDelegator:
    """Return the active in-process DynamicSubagentDelegator."""
    return _DELEGATOR


def reset_subagent_delegator() -> None:
    """Reset the in-process DynamicSubagentDelegator (used in tests)."""
    global _DELEGATOR
    _DELEGATOR = DynamicSubagentDelegator()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by PR IA-04."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/plans", status_code=status.HTTP_201_CREATED)
def create_delegation_plan(request: CreateDelegationPlanRequest) -> dict[str, Any]:
    """Create a parent-child delegation plan with specialist selection and DAG checks."""
    try:
        plan = get_subagent_delegator().create_delegation_plan(
            parent_task_id=request.parent_task_id,
            parent_workflow_id=request.parent_workflow_id,
            parent_objective=request.parent_objective,
            parent_context=request.parent_context,
            subtasks=request.subtasks,
            auto_decompose_roles=request.auto_decompose_roles,
            max_parallel=request.max_parallel,
        )
    except (
        DelegationError,
        ContractValidationError,
        CyclicDependencyError,
        UnknownDependencyError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except FileConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return plan.model_dump(mode="json")


@router.get("/plans")
def list_delegation_plans() -> list[dict[str, Any]]:
    """List all registered subagent delegation plans."""
    return [p.model_dump(mode="json") for p in get_subagent_delegator().list_plans()]


@router.get("/plans/{plan_id}")
def get_delegation_plan(plan_id: str) -> dict[str, Any]:
    """Retrieve a single delegation plan by plan_id."""
    plan = get_subagent_delegator().get_plan(plan_id)
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown delegation plan '{plan_id}'.",
        )
    return plan.model_dump(mode="json")


@router.post("/plans/{plan_id}/execute")
def execute_delegation_plan(plan_id: str) -> dict[str, Any]:
    """Execute all runnable subtasks in a delegation plan and return aggregated results."""
    try:
        result = get_subagent_delegator().execute_plan(plan_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.post("/plans/{plan_id}/subtasks/{subtask_id}/blocker")
def report_subagent_blocker(
    plan_id: str,
    subtask_id: str,
    request: ReportBlockerRequest,
) -> dict[str, Any]:
    """Record a structured blocker and uncertainty report for a subagent."""
    try:
        blocker = get_subagent_delegator().report_blocker(
            plan_id,
            subtask_id,
            summary=request.summary,
            severity=request.severity,
            details=request.details,
            uncertainty_score=request.uncertainty_score,
            suggested_resolution=request.suggested_resolution,
            blocking_downstream=request.blocking_downstream,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return blocker.model_dump(mode="json")


@router.post("/plans/{plan_id}/subtasks/{subtask_id}/cancel")
def cancel_subagent(
    plan_id: str,
    subtask_id: str,
    request: CancelSubagentRequest,
) -> dict[str, Any]:
    """Cancel a subagent and optionally cascade cancellation to downstream dependents."""
    try:
        cancelled = get_subagent_delegator().cancel_subagent(
            plan_id,
            subtask_id,
            reason=request.reason,
            cascade=request.cascade,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {"plan_id": plan_id, "cancelled_subtasks": cancelled}


@router.post("/plans/{plan_id}/subtasks/{subtask_id}/recover")
def recover_subtask(
    plan_id: str,
    subtask_id: str,
    request: RecoverSubtaskRequest,
) -> dict[str, Any]:
    """Recover a failed, escalated, timed-out, or blocked subtask for parent resumption."""
    try:
        record = get_subagent_delegator().recover_subtask(
            plan_id,
            subtask_id,
            strategy=request.strategy,
            new_role=request.new_role,
            updated_context=request.updated_context,
            resolution_note=request.resolution_note,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DelegationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return record.model_dump(mode="json")


@router.get("/plans/{plan_id}/results")
def get_delegation_results(plan_id: str) -> dict[str, Any]:
    """Return aggregated validated outputs, artifacts, evidence, blockers, and handoffs."""
    try:
        result = get_subagent_delegator().aggregate_results(plan_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return result.model_dump(mode="json")
