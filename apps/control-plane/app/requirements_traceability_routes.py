"""FastAPI Control Plane API routes for UI-08 — Requirements & Traceability."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from packages.common_models.project_contract import RequirementPriority
from packages.common_models.requirements_traceability import (
    RequirementCategory,
    RequirementCreateRequest,
    RequirementLifecycleStatus,
    RequirementUpdateRequest,
    TraceabilityLinks,
)
from packages.foundry_ui.requirements_traceability import (
    L3_VERIFIED_CAPABILITIES,
    RequirementAlreadyExistsError,
    RequirementNotFoundError,
    RequirementsTraceabilityService,
    VerificationEvidenceRequiredError,
)

router = APIRouter(
    prefix="/api/v1/ux/requirements",
    tags=["ux-requirements-traceability"],
)

_SERVICE = RequirementsTraceabilityService()


def get_requirements_traceability_service() -> RequirementsTraceabilityService:
    """Return the active in-process RequirementsTraceabilityService."""
    return _SERVICE


def reset_requirements_traceability_service() -> None:
    """Reset the in-process RequirementsTraceabilityService (used in tests)."""
    global _SERVICE
    _SERVICE = RequirementsTraceabilityService()


class ChangeImpactRequest(BaseModel):
    """Request payload for downstream requirement change-impact analysis."""

    proposed_change_summary: str = Field(
        default="Requirement specification updated",
        min_length=1,
    )


class AttachLinksRequest(BaseModel):
    """Request payload to attach traceability links to a requirement."""

    links: TraceabilityLinks
    actor: str = Field(default="engineer", min_length=1)


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-08 Requirements & Traceability."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/{project_id}")
def list_project_requirements(
    project_id: str,
    query: str | None = Query(
        default=None,
        description="Full-text filter across ID, title, description, rationale, owner, tags.",
    ),
    category: RequirementCategory | None = Query(default=None),
    req_status: RequirementLifecycleStatus | None = Query(default=None, alias="status"),
    priority: RequirementPriority | None = Query(default=None),
    owner: str | None = Query(default=None),
    unverified_only: bool = Query(default=False),
    blocked_only: bool = Query(default=False),
) -> dict[str, Any]:
    """Search and filter project requirements along with summary and traceability matrix."""
    resp = get_requirements_traceability_service().list_requirements(
        project_id,
        query=query,
        category=category,
        status=req_status,
        priority=priority,
        owner=owner,
        unverified_only=unverified_only,
        blocked_only=blocked_only,
    )
    return resp.model_dump(mode="json")


@router.post("/{project_id}", status_code=status.HTTP_201_CREATED)
def create_project_requirement(
    project_id: str,
    payload: RequirementCreateRequest,
) -> dict[str, Any]:
    """Create a structured requirement with acceptance criteria and traceability links."""
    try:
        record = get_requirements_traceability_service().create_requirement(project_id, payload)
    except RequirementAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except VerificationEvidenceRequiredError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return record.model_dump(mode="json")


@router.get("/{project_id}/traceability")
def get_project_traceability_matrix(project_id: str) -> dict[str, Any]:
    """Return the requirement-to-design-to-code-to-test-to-evidence traceability matrix."""
    service = get_requirements_traceability_service()
    summary = service.get_summary(project_id)
    matrix = service.get_traceability_matrix(project_id)
    return {
        "project_id": project_id,
        "summary": summary.model_dump(mode="json"),
        "rows": [row.model_dump(mode="json") for row in matrix],
    }


@router.get("/{project_id}/{requirement_id}")
def get_project_requirement(project_id: str, requirement_id: str) -> dict[str, Any]:
    """Inspect a single requirement including acceptance criteria, links, and change history."""
    try:
        record = get_requirements_traceability_service().get_requirement(project_id, requirement_id)
    except RequirementNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.patch("/{project_id}/{requirement_id}")
def update_project_requirement(
    project_id: str,
    requirement_id: str,
    payload: RequirementUpdateRequest,
) -> dict[str, Any]:
    """Update a requirement, enforcing evidence-backed verification and recording change history."""
    try:
        record = get_requirements_traceability_service().update_requirement(
            project_id, requirement_id, payload
        )
    except RequirementNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except VerificationEvidenceRequiredError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return record.model_dump(mode="json")


@router.post("/{project_id}/{requirement_id}/links")
def attach_requirement_traceability_links(
    project_id: str,
    requirement_id: str,
    payload: AttachLinksRequest,
) -> dict[str, Any]:
    """Attach design, blueprint, code, test, or evidence links to a requirement."""
    try:
        record = get_requirements_traceability_service().attach_traceability_links(
            project_id,
            requirement_id,
            payload.links,
            actor=payload.actor,
        )
    except RequirementNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/{project_id}/{requirement_id}/impact")
def analyze_requirement_change_impact(
    project_id: str,
    requirement_id: str,
    payload: ChangeImpactRequest,
) -> dict[str, Any]:
    """Compute downstream change-impact across dependent requirements, blueprint, code, tests, and evidence."""
    try:
        report = get_requirements_traceability_service().analyze_change_impact(
            project_id,
            requirement_id,
            proposed_change_summary=payload.proposed_change_summary,
        )
    except RequirementNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.delete("/{project_id}/{requirement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project_requirement(project_id: str, requirement_id: str) -> None:
    """Delete a requirement from the project."""
    try:
        get_requirements_traceability_service().delete_requirement(project_id, requirement_id)
    except RequirementNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
