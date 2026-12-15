"""FastAPI Control Plane API routes for P8-04 Self-Improvement Evaluation & Release Gate."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.common_models.self_improvement_release_gate import (
    P8_04_CAPABILITY_ROLES,
    EvaluationGateRequest,
    HumanApprovalDecisionRequest,
    RolloutAdvanceRequest,
    RolloutRollbackRequest,
)
from workers.intelligence.self_improvement_release_gate import ReleaseGateRegistry

router = APIRouter(
    prefix="/api/v1/self-improvement/release-gate",
    tags=["self-improvement-release-gate"],
)

_REGISTRY = ReleaseGateRegistry()


def get_release_gate_registry() -> ReleaseGateRegistry:
    """Return the active in-process ReleaseGateRegistry."""
    return _REGISTRY


def reset_release_gate_registry() -> None:
    """Reset the in-process ReleaseGateRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = ReleaseGateRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P8-04."""
    return P8_04_CAPABILITY_ROLES


@router.post("/evaluate", status_code=status.HTTP_201_CREATED)
def evaluate_candidate(request: EvaluationGateRequest) -> dict[str, Any]:
    """Evaluate a self-improvement candidate against all P8-04 release gate criteria."""
    report = get_release_gate_registry().evaluate_and_store(request)
    return report.model_dump(mode="json")


@router.get("/evaluations")
def list_evaluations() -> list[dict[str, Any]]:
    """List summaries of all stored P8-04 release gate evaluations."""
    return get_release_gate_registry().list_evaluations()


@router.get("/evaluations/{evaluation_id}")
def get_evaluation(evaluation_id: str) -> dict[str, Any]:
    """Retrieve a full P8-04 release gate evaluation report by ID."""
    report = get_release_gate_registry().get_evaluation(evaluation_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Evaluation '{evaluation_id}' not found.",
        )
    return report.model_dump(mode="json")


@router.post("/evaluations/{evaluation_id}/approval")
def decide_human_approval(
    evaluation_id: str, decision: HumanApprovalDecisionRequest
) -> dict[str, Any]:
    """Record a human approval or rejection decision for a pending release gate."""
    try:
        report = get_release_gate_registry().record_human_approval(evaluation_id, decision)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.post("/evaluations/{evaluation_id}/rollout/advance")
def advance_rollout(
    evaluation_id: str, request: RolloutAdvanceRequest
) -> dict[str, Any]:
    """Advance an approved candidate to the next gradual rollout stage (or auto-rollback)."""
    try:
        report = get_release_gate_registry().advance_rollout(evaluation_id, request)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.post("/evaluations/{evaluation_id}/rollout/rollback")
def rollback_rollout(
    evaluation_id: str, request: RolloutRollbackRequest
) -> dict[str, Any]:
    """Explicitly roll back an active or completed production rollout."""
    try:
        report = get_release_gate_registry().rollback_release(evaluation_id, request)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.get("/learning-records")
def list_learning_records() -> list[dict[str, Any]]:
    """List retained learning records from rejected candidates and rolled-back releases."""
    return [
        record.model_dump(mode="json")
        for record in get_release_gate_registry().list_learning_records()
    ]
