"""FastAPI Control Plane routes for P3-06 Real Multi-Architecture Factory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from workers.foundry.multi_arch_factory import (
    ArchitectureClass,
    FactoryProjectSpec,
    build_multi_arch_project,
    select_architecture_class,
    verify_generated_workspace,
)

router = APIRouter(prefix="/api/v1/factory/multi-arch", tags=["multi-arch-factory"])

_DEFAULT_OUTPUT_ROOT = (Path.cwd() / "workspaces" / "multi-arch").resolve()


class MultiArchBuildRequest(BaseModel):
    """Request body for building a requirement-driven multi-architecture project."""

    project_name: str = Field(..., min_length=1)
    description: str = Field(default="")
    requirements: list[str] = Field(default_factory=list)
    constraints: dict[str, Any] = Field(default_factory=dict)
    preferred_architecture: ArchitectureClass | None = None
    min_maturity: str = Field(default="L3")
    run_verification: bool = Field(default=True)


class MultiArchVerifyRequest(BaseModel):
    """Request body for independently verifying a generated workspace."""

    project_slug: str = Field(..., min_length=1, pattern=r"^[a-z0-9][a-z0-9\-]*$")
    expected_architecture: ArchitectureClass | None = None
    execute_tests: bool = Field(default=True)


def _safe_workspace_path(output_root: Path, slug: str) -> Path:
    candidate = (output_root / slug).resolve()
    root_resolved = output_root.resolve()
    if root_resolved not in candidate.parents:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid project_slug path traversal attempt.",
        )
    return candidate


@router.post("/select", status_code=status.HTTP_200_OK)
def select_multi_arch(payload: FactoryProjectSpec) -> dict[str, Any]:
    """Select the best architecture class from project requirements."""
    arch_class, selection = select_architecture_class(payload)
    return {
        "architecture_class": arch_class.value,
        "selection_result": selection.model_dump(),
    }


@router.post("/build", status_code=status.HTTP_201_CREATED)
def build_multi_arch(payload: MultiArchBuildRequest) -> dict[str, Any]:
    """Build a multi-architecture project workspace and optionally run verification."""
    spec = FactoryProjectSpec(
        project_name=payload.project_name,
        description=payload.description,
        requirements=payload.requirements,
        constraints=payload.constraints,
        preferred_architecture=payload.preferred_architecture,
        min_maturity=payload.min_maturity,
    )
    report = build_multi_arch_project(
        spec,
        output_root=_DEFAULT_OUTPUT_ROOT,
        run_verification=payload.run_verification,
    )
    return report.model_dump(mode="json")


@router.post("/verify", status_code=status.HTTP_200_OK)
def verify_multi_arch(payload: MultiArchVerifyRequest) -> dict[str, Any]:
    """Independently verify a generated workspace under the factory root."""
    ws_path = _safe_workspace_path(_DEFAULT_OUTPUT_ROOT, payload.project_slug)
    if not ws_path.is_dir():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workspace not found for slug '{payload.project_slug}'",
        )
    report = verify_generated_workspace(
        ws_path,
        expected_architecture=payload.expected_architecture,
        execute_tests=payload.execute_tests,
    )
    return report.model_dump(mode="json")
