"""FastAPI Control Plane routes for Blueprint and Product-Pattern Library (P3-08)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from packages.common_models.pattern_library import (
    PatternCategory,
    ProductPattern,
    TestEvidenceSpec,
)
from workers.foundry.pattern_library import (
    get_default_pattern_library,
    reset_default_pattern_library,
)

router = APIRouter(prefix="/api/v1/patterns", tags=["pattern-library"])


def reset_pattern_library_store() -> None:
    """Reset the in-process pattern library store (used in tests)."""
    reset_default_pattern_library()


class InstantiatePatternRequest(BaseModel):
    """Request payload to instantiate a parameterized product pattern for a project."""

    project_id: str = Field(..., min_length=1)
    project_name: str = Field(..., min_length=1)
    version: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    project_context: dict[str, Any] = Field(default_factory=dict)
    synthesize_blueprint: bool = False


class VerifyInstantiationRequest(BaseModel):
    """Project-specific verification evidence and assumption sign-off payload."""

    evidence: list[TestEvidenceSpec] = Field(default_factory=list)
    verified_assumptions: list[str] = Field(default_factory=list)


@router.get("")
def list_patterns(
    category: PatternCategory | None = Query(default=None),
    tag: str | None = Query(default=None),
    capability_id: str | None = Query(default=None),
    latest_only: bool = Query(default=True),
) -> list[dict[str, Any]]:
    """List registered product patterns with optional filtering."""
    lib = get_default_pattern_library()
    patterns = lib.list_patterns(
        category=category,
        tag=tag,
        capability_id=capability_id,
        latest_only=latest_only,
    )
    return [p.model_dump(mode="json") for p in patterns]


@router.post("", status_code=status.HTTP_201_CREATED)
def register_pattern(payload: ProductPattern) -> dict[str, Any]:
    """Register a new product pattern or a new semantic version of an existing pattern."""
    lib = get_default_pattern_library()
    try:
        stored = lib.register_pattern(payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return stored.model_dump(mode="json")


@router.get("/metrics")
def get_library_metrics() -> dict[str, Any]:
    """Return cross-project reuse metrics across the entire pattern library."""
    lib = get_default_pattern_library()
    return lib.get_library_reuse_summary().model_dump(mode="json")


@router.get("/instantiations/{instantiation_id}")
def get_instantiation(instantiation_id: str) -> dict[str, Any]:
    """Retrieve a specific pattern instantiation and its verification readiness status."""
    lib = get_default_pattern_library()
    try:
        inst = lib.get_instantiation(instantiation_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return inst.model_dump(mode="json")


@router.post("/instantiations/{instantiation_id}/verify")
def verify_instantiation(
    instantiation_id: str,
    payload: VerifyInstantiationRequest,
) -> dict[str, Any]:
    """Submit project-specific test evidence and verified assumptions for an instantiation."""
    lib = get_default_pattern_library()
    try:
        updated = lib.record_project_verification(
            instantiation_id=instantiation_id,
            evidence=payload.evidence,
            verified_assumptions=payload.verified_assumptions,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return updated.model_dump(mode="json")


@router.get("/{pattern_id}")
def get_pattern(
    pattern_id: str,
    version: str | None = Query(default=None),
) -> dict[str, Any]:
    """Retrieve a product pattern by ID and optional semantic version."""
    lib = get_default_pattern_library()
    try:
        pattern = lib.get_pattern(pattern_id, version=version)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return pattern.model_dump(mode="json")


@router.get("/{pattern_id}/versions")
def list_pattern_versions(pattern_id: str) -> dict[str, Any]:
    """List all registered semantic versions for a product pattern."""
    lib = get_default_pattern_library()
    try:
        versions = lib.list_versions(pattern_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {"pattern_id": pattern_id, "versions": versions}


@router.get("/{pattern_id}/metrics")
def get_pattern_metrics(pattern_id: str) -> dict[str, Any]:
    """Return cross-project reuse metrics for a single product pattern."""
    lib = get_default_pattern_library()
    try:
        metrics = lib.measure_pattern_reuse(pattern_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return metrics.model_dump(mode="json")


@router.post("/{pattern_id}/instantiate", status_code=status.HTTP_201_CREATED)
def instantiate_pattern(
    pattern_id: str,
    payload: InstantiatePatternRequest,
) -> dict[str, Any]:
    """Instantiate a parameterized pattern for a project (always starts unverified)."""
    lib = get_default_pattern_library()
    try:
        inst = lib.instantiate_pattern(
            pattern_id=pattern_id,
            project_id=payload.project_id,
            project_name=payload.project_name,
            parameters=payload.parameters,
            version=payload.version,
            project_context=payload.project_context,
            synthesize_blueprint=payload.synthesize_blueprint,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return inst.model_dump(mode="json")
