"""FastAPI Control Plane API routes for UI-18 — Discovery Workbench."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import HTMLResponse

from app.intelligence_environment_routes import get_intelligence_engine
from app.project_brief_studio_routes import get_brief_studio_engine
from packages.common_models.discovery_workbench import (
    AddClaimRequest,
    AddDiscoverySourceRequest,
    AddResearchQuestionRequest,
    AddUnknownRequest,
    BriefHandoffRequest,
    CreateOpportunityRequest,
    MapEvidenceRequest,
    UpdateFeasibilityRequest,
)
from packages.common_models.intelligence_environment import IntelligenceExperienceMode
from packages.foundry_ui.discovery_workbench import (
    L3_VERIFIED_CAPABILITIES,
    DiscoveryWorkbenchEngine,
    DiscoveryWorkbenchNotFoundError,
    DiscoveryWorkbenchValidationError,
    render_discovery_workbench_html,
)

router = APIRouter(
    prefix="/api/v1/ux/discovery-workbench",
    tags=["ux-discovery-workbench"],
)

_ENGINE = DiscoveryWorkbenchEngine()


def get_discovery_workbench_engine() -> DiscoveryWorkbenchEngine:
    """Return the active in-process DiscoveryWorkbenchEngine."""
    return _ENGINE


def reset_discovery_workbench_engine() -> None:
    """Reset the in-process DiscoveryWorkbenchEngine (used in tests)."""
    global _ENGINE
    _ENGINE = DiscoveryWorkbenchEngine()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-18 Discovery Workbench."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/workspace")
def get_workbench_state(
    mode: IntelligenceExperienceMode = Query(default=IntelligenceExperienceMode.BUILDER),
    project_id: str | None = Query(default=None, max_length=128),
    include_simulated: bool = Query(default=True),
    query: str = Query(default="", max_length=240),
    opportunity_id: str | None = Query(default=None, max_length=128),
) -> dict[str, Any]:
    """Return canonical UI-18 Discovery Workbench state."""
    state = get_discovery_workbench_engine().get_state(
        mode=mode,
        project_id=project_id,
        include_simulated=include_simulated,
        query=query,
        selected_opportunity_id=opportunity_id,
    )
    return state.model_dump(mode="json")


@router.get("/opportunities")
def list_opportunities(
    project_id: str | None = Query(default=None, max_length=128),
    include_simulated: bool = Query(default=True),
    query: str = Query(default="", max_length=240),
) -> dict[str, Any]:
    """List Discovery Workbench opportunities with live vs simulated filtering."""
    items = get_discovery_workbench_engine().list_opportunities(
        project_id=project_id,
        include_simulated=include_simulated,
        query=query,
    )
    return {
        "count": len(items),
        "items": [item.model_dump(mode="json") for item in items],
    }


@router.post("/opportunities", status_code=status.HTTP_201_CREATED)
def create_opportunity(payload: CreateOpportunityRequest) -> dict[str, Any]:
    """Create a new Discovery Workbench opportunity."""
    opp = get_discovery_workbench_engine().create_opportunity(payload)
    return opp.model_dump(mode="json")


@router.get("/opportunities/{opportunity_id}")
def get_opportunity(opportunity_id: str) -> dict[str, Any]:
    """Retrieve a single Discovery Workbench opportunity with full provenance and history."""
    try:
        return (
            get_discovery_workbench_engine().get_opportunity(opportunity_id).model_dump(mode="json")
        )
    except DiscoveryWorkbenchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/opportunities/{opportunity_id}/questions", status_code=status.HTTP_201_CREATED)
def add_research_question(
    opportunity_id: str, payload: AddResearchQuestionRequest
) -> dict[str, Any]:
    """Add a research question and falsifiable hypothesis."""
    try:
        rq = get_discovery_workbench_engine().add_research_question(opportunity_id, payload)
    except DiscoveryWorkbenchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return rq.model_dump(mode="json")


@router.post("/opportunities/{opportunity_id}/sources", status_code=status.HTTP_201_CREATED)
def add_source(opportunity_id: str, payload: AddDiscoverySourceRequest) -> dict[str, Any]:
    """Attach a source with freshness, credibility, and anti-fabrication validation."""
    try:
        src = get_discovery_workbench_engine().add_source(opportunity_id, payload)
    except DiscoveryWorkbenchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DiscoveryWorkbenchValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return src.model_dump(mode="json")


@router.post("/opportunities/{opportunity_id}/claims", status_code=status.HTTP_201_CREATED)
def add_claim(opportunity_id: str, payload: AddClaimRequest) -> dict[str, Any]:
    """Create a structured claim optionally linked to a research question."""
    try:
        claim = get_discovery_workbench_engine().add_claim(opportunity_id, payload)
    except DiscoveryWorkbenchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return claim.model_dump(mode="json")


@router.post(
    "/opportunities/{opportunity_id}/claims/{claim_id}/evidence",
    status_code=status.HTTP_201_CREATED,
)
def map_evidence_to_claim(
    opportunity_id: str, claim_id: str, payload: MapEvidenceRequest
) -> dict[str, Any]:
    """Map extracted evidence from a recorded source to a claim."""
    try:
        claim = get_discovery_workbench_engine().map_evidence_to_claim(
            opportunity_id, claim_id, payload
        )
    except DiscoveryWorkbenchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return claim.model_dump(mode="json")


@router.patch("/opportunities/{opportunity_id}/feasibility")
def update_feasibility(opportunity_id: str, payload: UpdateFeasibilityRequest) -> dict[str, Any]:
    """Update market/technical feasibility grounded strictly in recorded source IDs."""
    try:
        opp = get_discovery_workbench_engine().update_feasibility(opportunity_id, payload)
    except DiscoveryWorkbenchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DiscoveryWorkbenchValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return opp.model_dump(mode="json")


@router.post("/opportunities/{opportunity_id}/unknowns", status_code=status.HTTP_201_CREATED)
def add_unknown(opportunity_id: str, payload: AddUnknownRequest) -> dict[str, Any]:
    """Record an explicit open unknown or uncertainty."""
    try:
        opp = get_discovery_workbench_engine().add_unknown(opportunity_id, payload)
    except DiscoveryWorkbenchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return opp.model_dump(mode="json")


@router.get("/opportunities/{opportunity_id}/report")
def export_report(opportunity_id: str) -> dict[str, Any]:
    """Export an opportunity's structured JSON and Markdown research report."""
    try:
        report = get_discovery_workbench_engine().export_report(opportunity_id)
    except DiscoveryWorkbenchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.post(
    "/opportunities/{opportunity_id}/handoff-brief",
    status_code=status.HTTP_201_CREATED,
)
def handoff_to_brief_studio(opportunity_id: str, payload: BriefHandoffRequest) -> dict[str, Any]:
    """Hand off a validated opportunity into Project Brief Studio (UI-07)."""
    try:
        result = get_discovery_workbench_engine().handoff_to_brief_studio(
            opportunity_id,
            payload,
            brief_studio_engine=get_brief_studio_engine(),
            intelligence_engine=get_intelligence_engine(),
        )
    except DiscoveryWorkbenchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DiscoveryWorkbenchValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.get("/ui", response_class=HTMLResponse)
def render_workbench_ui(
    mode: IntelligenceExperienceMode = Query(default=IntelligenceExperienceMode.BUILDER),
    project_id: str | None = Query(default=None, max_length=128),
    include_simulated: bool = Query(default=True),
    opportunity_id: str | None = Query(default=None, max_length=128),
) -> HTMLResponse:
    """Serve the dark-first Discovery Workbench HTML view for Google Stitch Canvas."""
    state = get_discovery_workbench_engine().get_state(
        mode=mode,
        project_id=project_id,
        include_simulated=include_simulated,
        selected_opportunity_id=opportunity_id,
    )
    return HTMLResponse(content=render_discovery_workbench_html(state))
