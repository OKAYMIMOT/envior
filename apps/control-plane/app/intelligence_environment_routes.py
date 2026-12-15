"""FastAPI Control Plane API routes for UI-14 Intelligence Environment."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse

from packages.common_models.intelligence_environment import (
    AttachCapabilityRequest,
    CapabilitySummary,
    DiscoverySummary,
    IntelligenceExperienceMode,
    IntelligenceSearchRequest,
    IntelligenceTab,
    MemorySummary,
    RepositorySummary,
)
from packages.foundry_ui.intelligence_environment import (
    L3_VERIFIED_CAPABILITIES,
    MATURITY_DEFINITIONS,
    IntelligenceEnvironmentEngine,
    IntelligenceNotFoundError,
    IntelligenceValidationError,
    render_intelligence_environment_html,
)

router = APIRouter(
    prefix="/api/v1/ux/intelligence",
    tags=["ux-intelligence-environment"],
)

_ENGINE = IntelligenceEnvironmentEngine()


def get_intelligence_engine() -> IntelligenceEnvironmentEngine:
    """Return the active in-process IntelligenceEnvironmentEngine."""
    return _ENGINE


def reset_intelligence_engine() -> None:
    """Reset the in-process IntelligenceEnvironmentEngine (used in tests)."""
    global _ENGINE
    _ENGINE = IntelligenceEnvironmentEngine()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-14 Intelligence Environment."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/maturity-definitions")
def list_maturity_definitions() -> list[dict[str, Any]]:
    """Return documented L0-L5 maturity definitions and required evidence gates."""
    return [d.model_dump(mode="json") for d in MATURITY_DEFINITIONS]


@router.get("/workspace")
def get_intelligence_workspace(
    tab: IntelligenceTab = Query(default=IntelligenceTab.OVERVIEW),
    mode: IntelligenceExperienceMode = Query(default=IntelligenceExperienceMode.BUILDER),
    project_id: str | None = Query(default=None, max_length=128),
    query: str = Query(default="", max_length=240),
    include_simulated: bool = Query(default=True),
) -> dict[str, Any]:
    """Return canonical UI-14 Intelligence Environment state preserving project context."""
    state = get_intelligence_engine().get_state(
        tab=tab,
        mode=mode,
        project_id=project_id,
        query=query,
        include_simulated=include_simulated,
    )
    return state.model_dump(mode="json")


@router.post("/repositories", status_code=201)
def upsert_repository(payload: RepositorySummary) -> dict[str, Any]:
    """Register or update a Repository Explorer record in the Intelligence Environment."""
    return get_intelligence_engine().upsert_repository(payload).model_dump(mode="json")


@router.post("/capabilities", status_code=201)
def upsert_capability(payload: CapabilitySummary) -> dict[str, Any]:
    """Register or update a Capability Explorer record with evidence-backed maturity."""
    try:
        cap = get_intelligence_engine().upsert_capability(payload)
    except IntelligenceValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return cap.model_dump(mode="json")


@router.post("/memory", status_code=201)
def upsert_memory(payload: MemorySummary) -> dict[str, Any]:
    """Register or update an Engineering Memory record with conflict visibility."""
    return get_intelligence_engine().upsert_memory(payload).model_dump(mode="json")


@router.post("/discovery", status_code=201)
def upsert_discovery(payload: DiscoverySummary) -> dict[str, Any]:
    """Register or update a Discovery Workbench opportunity record."""
    return get_intelligence_engine().upsert_discovery(payload).model_dump(mode="json")


@router.post("/search")
def search_intelligence(payload: IntelligenceSearchRequest) -> dict[str, Any]:
    """Run unified cross-catalog search across repositories, capabilities, memory, and discovery."""
    return get_intelligence_engine().search(payload).model_dump(mode="json")


@router.get("/provenance/{entity_id}")
def get_provenance_chain(entity_id: str) -> dict[str, Any]:
    """Resolve the shared provenance chain from an entity to source files and evidence."""
    try:
        chain = get_intelligence_engine().resolve_provenance_chain(entity_id)
    except IntelligenceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return chain.model_dump(mode="json")


@router.post("/provenance/attach", status_code=201)
def attach_capability_to_blueprint(payload: AttachCapabilityRequest) -> dict[str, Any]:
    """Attach a capability to a project's Blueprint with explicit provenance."""
    try:
        attachment = get_intelligence_engine().attach_capability_to_blueprint(payload)
    except IntelligenceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except IntelligenceValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return attachment.model_dump(mode="json")


@router.get("/ui", response_class=HTMLResponse)
def render_intelligence_ui(
    tab: IntelligenceTab = Query(default=IntelligenceTab.OVERVIEW),
    mode: IntelligenceExperienceMode = Query(default=IntelligenceExperienceMode.BUILDER),
    project_id: str | None = Query(default=None, max_length=128),
    include_simulated: bool = Query(default=True),
) -> HTMLResponse:
    """Serve the dark-first Intelligence Environment HTML view for Google Stitch Canvas."""
    state = get_intelligence_engine().get_state(
        tab=tab,
        mode=mode,
        project_id=project_id,
        include_simulated=include_simulated,
    )
    return HTMLResponse(content=render_intelligence_environment_html(state))
