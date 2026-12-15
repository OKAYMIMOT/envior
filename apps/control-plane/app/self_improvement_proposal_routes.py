"""FastAPI Control Plane API routes for P8-02 Self-Improvement Proposal & Prioritization Engine."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.self_improvement_proposals import (
    ApprovalRecord,
    ApprovalStatus,
    ProposalGenerationRequest,
)
from packages.common_models.self_improvement_signals import L3_VERIFIED_CAPABILITIES
from workers.intelligence.self_improvement_proposal_engine import (
    ProposalEngineRegistry,
)

router = APIRouter(
    prefix="/api/v1/self-improvement/proposals",
    tags=["self-improvement-proposals"],
)

_REGISTRY = ProposalEngineRegistry()


def get_proposal_engine_registry() -> ProposalEngineRegistry:
    """Return the active in-process ProposalEngineRegistry."""
    return _REGISTRY


def reset_proposal_engine_registry() -> ProposalEngineRegistry:
    """Reset the in-process ProposalEngineRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = ProposalEngineRegistry()
    return _REGISTRY


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P8-02."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/generate", status_code=status.HTTP_201_CREATED)
def generate_work_packages(request: ProposalGenerationRequest) -> dict[str, Any]:
    """Turn P8-01 detected weaknesses into prioritized bounded work packages."""
    result = get_proposal_engine_registry().generate_and_store(request)
    return result.model_dump(mode="json")


@router.get("/plans")
def list_prioritization_plans() -> list[dict[str, Any]]:
    """List all stored P8-02 prioritization plans."""
    return get_proposal_engine_registry().list_plans()


@router.get("/plans/{plan_id}")
def get_prioritization_plan(plan_id: str) -> dict[str, Any]:
    """Retrieve a full P8-02 prioritization plan by ID."""
    plan = get_proposal_engine_registry().get_plan(plan_id)
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Prioritization plan '{plan_id}' not found.",
        )
    return plan.model_dump(mode="json")


@router.get("/packages")
def list_work_packages(
    approval_status: ApprovalStatus | None = Query(default=None),
    requires_approval: bool | None = Query(default=None),
    protected_only: bool = Query(default=False),
) -> list[dict[str, Any]]:
    """List bounded work packages with optional approval and protected-control filters."""
    packages = get_proposal_engine_registry().list_packages(
        status=approval_status,
        requires_approval=requires_approval,
        protected_only=protected_only,
    )
    return [pkg.model_dump(mode="json") for pkg in packages]


@router.get("/packages/{package_id}")
def get_work_package(package_id: str) -> dict[str, Any]:
    """Retrieve a single bounded work package by ID."""
    pkg = get_proposal_engine_registry().get_package(package_id)
    if pkg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bounded work package '{package_id}' not found.",
        )
    return pkg.model_dump(mode="json")


@router.post("/packages/{package_id}/approve")
def record_package_approval(
    package_id: str,
    record: ApprovalRecord,
) -> dict[str, Any]:
    """Record a human reviewer's approval or rejection for a bounded work package."""
    try:
        updated = get_proposal_engine_registry().record_approval(package_id, record)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return updated.model_dump(mode="json")


@router.get("/packages/{package_id}/execution-check")
def check_package_execution_clearance(package_id: str) -> dict[str, Any]:
    """Verify whether a bounded work package is cleared to execute."""
    try:
        pkg = get_proposal_engine_registry().assert_executable(package_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    return {
        "package_id": pkg.package_id,
        "can_execute": True,
        "status": pkg.approval_gate.status.value,
        "protected_control_review_required": pkg.approval_gate.protected_control_review_required,
    }
