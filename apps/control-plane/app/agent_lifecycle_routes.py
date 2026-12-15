"""FastAPI Control Plane API routes for PR IA-03 Agent Lifecycle and Execution Manager."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.agent_orchestration.agent_contracts import FileConflictError
from packages.agent_orchestration.agent_lifecycle import (
    L3_VERIFIED_CAPABILITIES,
    AgentLifecycleManager,
    InvalidStateTransitionError,
)
from packages.agent_orchestration.task_assignment import ContractValidationError
from packages.common_models.agent_lifecycle import (
    CancelExecutionRequest,
    ExecutionTaskState,
    InitializeAgentRequest,
    RecoverInterruptedRequest,
    SubmitExecutionTaskRequest,
    TransitionTaskStateRequest,
)
from packages.common_models.permission_boundaries import PermissionBoundaryError

router = APIRouter(
    prefix="/api/v1/agent-lifecycle",
    tags=["agent-lifecycle"],
)

_MANAGER = AgentLifecycleManager()


def get_agent_lifecycle_manager() -> AgentLifecycleManager:
    """Return the active in-process AgentLifecycleManager."""
    return _MANAGER


def reset_agent_lifecycle_manager(db_path: str | Path = ":memory:") -> AgentLifecycleManager:
    """Reset the in-process AgentLifecycleManager (used in tests)."""
    global _MANAGER
    _MANAGER = AgentLifecycleManager(db_path=db_path)
    return _MANAGER


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by PR IA-03."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/agents", status_code=status.HTTP_201_CREATED)
def initialize_agent(request: InitializeAgentRequest) -> dict[str, Any]:
    """Initialize and persist a logical specialist agent instance."""
    try:
        agent = get_agent_lifecycle_manager().initialize_agent(
            agent_id=request.agent_id,
            role=request.role,
            name=request.name,
            metadata=request.metadata,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return agent.model_dump(mode="json")


@router.get("/agents")
def list_agents() -> list[dict[str, Any]]:
    """List all initialized specialist agent instances."""
    return [a.model_dump(mode="json") for a in get_agent_lifecycle_manager().list_agents()]


@router.get("/agents/{agent_id}")
def get_agent(agent_id: str) -> dict[str, Any]:
    """Fetch a single initialized agent instance."""
    agent = get_agent_lifecycle_manager().get_agent(agent_id)
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent '{agent_id}' not found.",
        )
    return agent.model_dump(mode="json")


@router.post("/agents/{agent_id}/stop")
def stop_agent(agent_id: str) -> dict[str, Any]:
    """Stop an initialized agent so it no longer accepts new tasks."""
    try:
        agent = get_agent_lifecycle_manager().stop_agent(agent_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return agent.model_dump(mode="json")


@router.post("/tasks", status_code=status.HTTP_201_CREATED)
def assign_task(request: SubmitExecutionTaskRequest) -> dict[str, Any]:
    """Assign a contracted task to an agent and persist its execution record & reference."""
    try:
        record = get_agent_lifecycle_manager().assign_task(
            task_id=request.task_id,
            agent_id=request.agent_id,
            role=request.role,
            title=request.title,
            objective=request.objective,
            input_schema=request.input_schema,
            input_payload=request.input_payload,
            output_schema=request.output_schema,
            deadline=request.deadline,
            timeout_seconds=request.timeout_seconds,
            workflow_id=request.workflow_id,
            mds_stage=request.mds_stage,
            parent_task_id=request.parent_task_id,
            tool_scope=request.tool_scope,
            owned_paths=request.owned_paths,
            conflict_policy=request.conflict_policy,
            budget=request.budget,
            retry_policy=request.retry_policy,
            required_evidence=request.required_evidence,
            requires_independent_review=request.requires_independent_review,
            recoverable=request.recoverable,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ContractValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except PermissionBoundaryError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except FileConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return record.model_dump(mode="json")


@router.get("/tasks")
def list_tasks(
    workflow_id: str | None = Query(default=None),
    parent_task_id: str | None = Query(default=None),
    state: ExecutionTaskState | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List persisted execution records filtered by workflow, parent, or state."""
    records = get_agent_lifecycle_manager().list_executions(
        workflow_id=workflow_id,
        parent_task_id=parent_task_id,
        state=state,
    )
    return [r.model_dump(mode="json") for r in records]


@router.get("/tasks/{task_id}")
def get_task(task_id: str) -> dict[str, Any]:
    """Retrieve a persisted execution record by task_id."""
    record = get_agent_lifecycle_manager().get_execution(task_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution record for task '{task_id}' not found.",
        )
    return record.model_dump(mode="json")


@router.get("/tasks/{task_id}/children")
def list_child_tasks(task_id: str) -> list[dict[str, Any]]:
    """List child tasks linked to a parent task."""
    manager = get_agent_lifecycle_manager()
    if manager.get_execution(task_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution record for task '{task_id}' not found.",
        )
    return [c.model_dump(mode="json") for c in manager.get_children(task_id)]


@router.get("/tasks/{task_id}/reference")
def get_execution_reference(task_id: str) -> dict[str, Any]:
    """Retrieve the persistent execution reference for a task."""
    ref = get_agent_lifecycle_manager().get_execution_reference(task_id)
    if ref is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution reference for task '{task_id}' not found.",
        )
    return ref.model_dump(mode="json")


@router.get("/tasks/{task_id}/events")
def get_execution_events(task_id: str) -> list[dict[str, Any]]:
    """Retrieve the ordered persisted lifecycle event trail for a task."""
    manager = get_agent_lifecycle_manager()
    if manager.get_execution(task_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution record for task '{task_id}' not found.",
        )
    return [e.model_dump(mode="json") for e in manager.get_events(task_id)]


@router.post("/tasks/{task_id}/transition")
def transition_task_state(task_id: str, request: TransitionTaskStateRequest) -> dict[str, Any]:
    """Perform a validated task state transition."""
    try:
        updated = get_agent_lifecycle_manager().transition_state(
            task_id,
            request.target_state,
            detail=request.detail,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return updated.model_dump(mode="json")


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: str, request: CancelExecutionRequest) -> dict[str, Any]:
    """Cancel a task and optionally cascade cancellation to active child tasks."""
    try:
        cancelled = get_agent_lifecycle_manager().cancel_task(
            task_id,
            reason=request.reason,
            cascade_children=request.cascade_children,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "cancelled_count": len(cancelled),
        "tasks": [r.model_dump(mode="json") for r in cancelled],
    }


@router.post("/recover")
def recover_interrupted(request: RecoverInterruptedRequest) -> dict[str, Any]:
    """Recover tasks left in RUNNING state after an interruption or restart."""
    recovered = get_agent_lifecycle_manager().recover_interrupted_tasks(strategy=request.strategy)
    return {
        "recovered_count": len(recovered),
        "tasks": [r.model_dump(mode="json") for r in recovered],
    }
