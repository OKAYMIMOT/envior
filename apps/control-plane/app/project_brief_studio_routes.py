"""FastAPI Control Plane API routes for UI-07 — Project Brief Studio."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.project_brief_studio import (
    BriefActionKind,
    CreateBriefRequest,
    CreateRequirementRequest,
    ExtractFreeformRequest,
    ReviewAssumptionRequest,
    UpdateBriefRequest,
    UpdateRequirementRequest,
)
from packages.foundry_ui.project_brief_studio import (
    L3_VERIFIED_CAPABILITIES,
    BriefNotFoundError,
    BriefValidationError,
    ProjectBriefStudioEngine,
)

router = APIRouter(
    prefix="/api/v1/ux/brief-studio",
    tags=["ux-brief-studio"],
)

_ENGINE = ProjectBriefStudioEngine()


def get_brief_studio_engine() -> ProjectBriefStudioEngine:
    """Return the active in-process ProjectBriefStudioEngine."""
    return _ENGINE


def reset_brief_studio_engine() -> None:
    """Reset the in-process ProjectBriefStudioEngine (used in tests)."""
    global _ENGINE
    _ENGINE = ProjectBriefStudioEngine()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-07 Project Brief Studio."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/briefs")
def list_briefs(
    project_id: str | None = Query(default=None, max_length=120),
) -> dict[str, Any]:
    """List project briefs, optionally filtered by project_id."""
    items = get_brief_studio_engine().list_briefs(project_id=project_id)
    return {
        "count": len(items),
        "items": [item.model_dump(mode="json") for item in items],
    }


@router.post("/briefs", status_code=status.HTTP_201_CREATED)
def create_brief(payload: CreateBriefRequest) -> dict[str, Any]:
    """Create a new guided Project Brief draft."""
    brief = get_brief_studio_engine().create_brief(payload)
    return brief.model_dump(mode="json")


@router.get("/briefs/{brief_id}")
def get_brief(brief_id: str) -> dict[str, Any]:
    """Retrieve a Project Brief by ID."""
    try:
        return get_brief_studio_engine().get_brief(brief_id).model_dump(mode="json")
    except BriefNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/briefs/{brief_id}")
def update_brief(brief_id: str, payload: UpdateBriefRequest) -> dict[str, Any]:
    """Auto-save or update a Project Brief draft and append a version snapshot."""
    try:
        return get_brief_studio_engine().update_brief(brief_id, payload).model_dump(mode="json")
    except BriefNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/briefs/{brief_id}/versions")
def list_brief_versions(brief_id: str) -> dict[str, Any]:
    """Return immutable draft version history for a Project Brief."""
    try:
        versions = get_brief_studio_engine().list_versions(brief_id)
        return {
            "brief_id": brief_id,
            "count": len(versions),
            "versions": [v.model_dump(mode="json") for v in versions],
        }
    except BriefNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/briefs/{brief_id}/extract")
def extract_brief_requirements(
    brief_id: str,
    payload: ExtractFreeformRequest,
) -> dict[str, Any]:
    """Extract proposed requirements and inferred assumptions from free-form text."""
    try:
        brief = get_brief_studio_engine().extract_from_freeform(
            brief_id, payload.freeform_text
        )
        return brief.model_dump(mode="json")
    except BriefNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BriefValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/briefs/{brief_id}/assumptions/{assumption_id}")
def review_assumption(
    brief_id: str,
    assumption_id: str,
    payload: ReviewAssumptionRequest,
) -> dict[str, Any]:
    """Accept, edit, or reject an inferred assumption."""
    try:
        brief = get_brief_studio_engine().review_assumption(
            brief_id, assumption_id, payload
        )
        return brief.model_dump(mode="json")
    except BriefNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BriefValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/briefs/{brief_id}/requirements",
    status_code=status.HTTP_201_CREATED,
)
def add_requirement(
    brief_id: str,
    payload: CreateRequirementRequest,
) -> dict[str, Any]:
    """Add a structured requirement to a Project Brief."""
    try:
        req = get_brief_studio_engine().add_requirement(brief_id, payload)
        return req.model_dump(mode="json")
    except BriefNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BriefValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch("/briefs/{brief_id}/requirements/{req_id}")
def update_requirement(
    brief_id: str,
    req_id: str,
    payload: UpdateRequirementRequest,
) -> dict[str, Any]:
    """Update a requirement (enforces evidence gate before marking verified)."""
    try:
        req = get_brief_studio_engine().update_requirement(brief_id, req_id, payload)
        return req.model_dump(mode="json")
    except BriefNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BriefValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/briefs/{brief_id}/actions/{action}")
def trigger_brief_action(
    brief_id: str,
    action: BriefActionKind,
) -> dict[str, Any]:
    """Trigger Research, Create Blueprint, or Start Build when prerequisites pass."""
    try:
        return get_brief_studio_engine().trigger_action(brief_id, action)
    except BriefNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BriefValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
