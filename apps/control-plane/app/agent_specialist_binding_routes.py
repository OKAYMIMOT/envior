"""FastAPI Control Plane API routes for LM-08 — Agent-to-Specialist Binding."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.agent_specialist_binding import (
    AgentSpecialistBindingContract,
    AgentStageResolutionRequest,
)
from workers.intelligence.agent_specialist_binding import AgentSpecialistBindingEngine

router = APIRouter(
    prefix="/api/v1/agent-specialist-bindings",
    tags=["agent-specialist-bindings"],
)

_ENGINE = AgentSpecialistBindingEngine()


def get_agent_specialist_binding_engine() -> AgentSpecialistBindingEngine:
    """Return the active in-process AgentSpecialistBindingEngine."""
    return _ENGINE


def reset_agent_specialist_binding_engine(
    engine: AgentSpecialistBindingEngine | None = None,
) -> None:
    """Reset the in-process AgentSpecialistBindingEngine (used in tests)."""
    global _ENGINE
    _ENGINE = engine or AgentSpecialistBindingEngine()


@router.get("/summary")
def get_binding_summary() -> dict[str, Any]:
    """Return summary metrics for agent-to-specialist bindings and profile switches."""
    return get_agent_specialist_binding_engine().summary()


@router.get("")
def list_bindings(enabled_only: bool = Query(default=False)) -> list[dict[str, Any]]:
    """List all registered agent-to-specialist binding contracts."""
    return [
        b.model_dump(mode="json")
        for b in get_agent_specialist_binding_engine().list_bindings(enabled_only=enabled_only)
    ]


@router.get("/{agent_id}")
def get_binding(agent_id: str) -> dict[str, Any]:
    """Retrieve a single agent-to-specialist binding contract."""
    binding = get_agent_specialist_binding_engine().get_binding(agent_id)
    if binding is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent specialist binding '{agent_id}' not found.",
        )
    return binding.model_dump(mode="json")


@router.post("", status_code=status.HTTP_201_CREATED)
def register_binding(contract: AgentSpecialistBindingContract) -> dict[str, Any]:
    """Register or update an agent-to-specialist binding contract."""
    try:
        stored = get_agent_specialist_binding_engine().register_binding(contract)
        return stored.model_dump(mode="json")
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@router.post("/resolve")
def resolve_stage(request: AgentStageResolutionRequest) -> dict[str, Any]:
    """Resolve a specialist profile for an agent stage while preserving agent contracts."""
    try:
        result = get_agent_specialist_binding_engine().resolve_stage(request)
        return result.model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@router.get("/traces/list")
def list_traces(
    agent_id: str | None = Query(default=None),
    workflow_id: str | None = Query(default=None),
    switches_only: bool = Query(default=False),
) -> list[dict[str, Any]]:
    """List agent-to-specialist resolution traces and profile switches."""
    return [
        t.model_dump(mode="json")
        for t in get_agent_specialist_binding_engine().get_traces(
            agent_id=agent_id,
            workflow_id=workflow_id,
            switches_only=switches_only,
        )
    ]
