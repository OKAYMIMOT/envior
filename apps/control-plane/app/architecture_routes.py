"""FastAPI Control Plane routes for Architecture Option Generator (P3-01)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from packages.common_models.architecture_options import ArchitectureOptionSet
from packages.common_models.project_contract import ProjectContract
from workers.foundry.architecture_option_generator import (
    approve_architecture_option,
    compare_architecture_options,
    generate_architecture_options,
)

router = APIRouter(prefix="/api/v1/architecture/options", tags=["architecture-options"])

_OPTION_SETS: dict[str, ArchitectureOptionSet] = {}


def reset_architecture_option_store() -> None:
    """Clear the in-process architecture option store (used in tests)."""
    _OPTION_SETS.clear()


class GenerateArchitectureOptionsRequest(BaseModel):
    """Request payload accepting either a canonical ProjectContract or lightweight spec."""

    contract: ProjectContract | None = None
    project_id: str = Field(default="proj-default", min_length=1)
    project_name: str = Field(default="Untitled Project", min_length=1)
    requirements: list[str] = Field(default_factory=list)
    constraints: dict[str, Any] = Field(default_factory=dict)
    data_entities: list[Any] = Field(default_factory=list)
    integrations: list[dict[str, Any]] = Field(default_factory=list)
    security_compliance: dict[str, Any] = Field(default_factory=dict)
    min_maturity: str = Field(default="L3")


class ApproveArchitectureOptionRequest(BaseModel):
    """User approval request for a generated architecture option."""

    option_id: str = Field(..., min_length=1)
    approver: str = Field(..., min_length=1)
    notes: str = Field(default="")
    allow_non_viable_override: bool = False


@router.post("/generate", status_code=status.HTTP_201_CREATED)
def generate_options(payload: GenerateArchitectureOptionsRequest) -> dict[str, Any]:
    """Generate multiple viable project architecture options, comparison matrix, and ADRs."""
    source: ProjectContract | dict[str, Any]
    if payload.contract is not None:
        source = payload.contract
    else:
        source = {
            "project_id": payload.project_id,
            "project_name": payload.project_name,
            "requirements": payload.requirements,
            "constraints": payload.constraints,
            "data_entities": payload.data_entities,
            "integrations": payload.integrations,
            "security_compliance": payload.security_compliance,
        }

    option_set = generate_architecture_options(source, min_maturity=payload.min_maturity)
    _OPTION_SETS[option_set.option_set_id] = option_set
    return option_set.model_dump(mode="json")


@router.get("/{option_set_id}")
def get_option_set(option_set_id: str) -> dict[str, Any]:
    """Retrieve a previously generated architecture option set."""
    option_set = _OPTION_SETS.get(option_set_id)
    if option_set is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Architecture option set {option_set_id!r} not found",
        )
    return option_set.model_dump(mode="json")


@router.get("/{option_set_id}/compare")
def compare_options(option_set_id: str) -> dict[str, Any]:
    """Return the side-by-side comparison matrix for an architecture option set."""
    option_set = _OPTION_SETS.get(option_set_id)
    if option_set is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Architecture option set {option_set_id!r} not found",
        )
    matrix = compare_architecture_options(option_set)
    return matrix.model_dump(mode="json")


@router.post("/{option_set_id}/approve")
def approve_option(
    option_set_id: str,
    payload: ApproveArchitectureOptionRequest,
) -> dict[str, Any]:
    """Approve an architecture option and record an accepted ADR."""
    option_set = _OPTION_SETS.get(option_set_id)
    if option_set is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Architecture option set {option_set_id!r} not found",
        )
    try:
        updated = approve_architecture_option(
            option_set,
            payload.option_id,
            approver=payload.approver,
            notes=payload.notes,
            allow_non_viable_override=payload.allow_non_viable_override,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return updated.model_dump(mode="json")


@router.get("/{option_set_id}/adrs")
def list_option_adrs(option_set_id: str) -> list[dict[str, Any]]:
    """List Architecture Decision Records (ADRs) recorded for an option set."""
    option_set = _OPTION_SETS.get(option_set_id)
    if option_set is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Architecture option set {option_set_id!r} not found",
        )
    return [adr.model_dump(mode="json") for adr in option_set.adrs]
