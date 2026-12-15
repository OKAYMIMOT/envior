"""FastAPI Control Plane API routes for P10-06 Continuous Engineering Research."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.continuous_research import (
    L3_VERIFIED_CAPABILITIES,
    AdoptionDecisionStatus,
    ApplyProposalRequest,
    IngestTechnicalChangeRequest,
    RecordAdoptionDecisionRequest,
    RegisterTrackedCapabilityRequest,
    ResearchDomain,
)
from workers.intelligence.continuous_research import (
    ContinuousResearchConflictError,
    ContinuousResearchEngine,
    ContinuousResearchNotFoundError,
    ContinuousResearchValidationError,
)

router = APIRouter(
    prefix="/api/v1/continuous-research",
    tags=["continuous-research"],
)

_ENGINE = ContinuousResearchEngine()


def get_continuous_research_engine() -> ContinuousResearchEngine:
    """Return the active in-process ContinuousResearchEngine."""
    return _ENGINE


def reset_continuous_research_engine() -> ContinuousResearchEngine:
    """Reset the in-process ContinuousResearchEngine (used in tests)."""
    global _ENGINE
    _ENGINE = ContinuousResearchEngine()
    return _ENGINE


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P10-06."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/capabilities", status_code=status.HTTP_201_CREATED)
def register_tracked_capability(
    request: RegisterTrackedCapabilityRequest,
) -> dict[str, Any]:
    """Enroll a catalog capability into continuous engineering research tracking."""
    try:
        profile = get_continuous_research_engine().register_capability(request)
    except ContinuousResearchConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return profile.model_dump(mode="json")


@router.get("/capabilities")
def list_tracked_capabilities() -> list[dict[str, Any]]:
    """List all catalog capabilities tracked by continuous engineering research."""
    return [
        p.model_dump(mode="json")
        for p in get_continuous_research_engine().list_capabilities()
    ]


@router.get("/capabilities/{capability_id}")
def get_tracked_capability(capability_id: str) -> dict[str, Any]:
    """Retrieve a tracked capability profile by ID."""
    try:
        profile = get_continuous_research_engine().get_capability(capability_id)
    except ContinuousResearchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return profile.model_dump(mode="json")


@router.post("/changes", status_code=status.HTTP_201_CREATED)
def ingest_technical_change(
    request: IngestTechnicalChangeRequest,
) -> dict[str, Any]:
    """Ingest a technical change event and generate evidence-backed catalog proposals."""
    try:
        change, proposals = get_continuous_research_engine().ingest_technical_change(request)
    except ContinuousResearchConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ContinuousResearchValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return {
        "change": change.model_dump(mode="json"),
        "proposals": [p.model_dump(mode="json") for p in proposals],
    }


@router.get("/changes")
def list_technical_changes(
    domain: ResearchDomain | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List recorded technical change events, optionally filtered by domain."""
    changes = get_continuous_research_engine().list_changes(domain=domain)
    return [c.model_dump(mode="json") for c in changes]


@router.get("/changes/{change_id}")
def get_technical_change(change_id: str) -> dict[str, Any]:
    """Retrieve a technical change event by ID."""
    try:
        change = get_continuous_research_engine().get_change(change_id)
    except ContinuousResearchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return change.model_dump(mode="json")


@router.get("/proposals")
def list_proposals(
    adoption_status: AdoptionDecisionStatus | None = Query(default=None, alias="status"),
    capability_id: str | None = Query(default=None),
    domain: ResearchDomain | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List catalog update proposals with optional status, capability, or domain filter."""
    proposals = get_continuous_research_engine().list_proposals(
        status=adoption_status,
        capability_id=capability_id,
        domain=domain,
    )
    return [p.model_dump(mode="json") for p in proposals]


@router.get("/proposals/{proposal_id}")
def get_proposal(proposal_id: str) -> dict[str, Any]:
    """Retrieve a single catalog update proposal by ID."""
    try:
        proposal = get_continuous_research_engine().get_proposal(proposal_id)
    except ContinuousResearchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return proposal.model_dump(mode="json")


@router.post("/proposals/{proposal_id}/decision")
def record_adoption_decision(
    proposal_id: str,
    request: RecordAdoptionDecisionRequest,
) -> dict[str, Any]:
    """Record a human-controlled adoption decision for a catalog update proposal."""
    try:
        proposal = get_continuous_research_engine().record_adoption_decision(
            proposal_id, request
        )
    except ContinuousResearchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ContinuousResearchConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ContinuousResearchValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return proposal.model_dump(mode="json")


@router.post("/proposals/{proposal_id}/apply")
def apply_approved_proposal(
    proposal_id: str,
    request: ApplyProposalRequest,
) -> dict[str, Any]:
    """Apply an explicitly human-approved proposal to the tracked catalog capability."""
    try:
        proposal = get_continuous_research_engine().apply_approved_proposal(
            proposal_id, request.applied_by
        )
    except ContinuousResearchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ContinuousResearchConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ContinuousResearchValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return proposal.model_dump(mode="json")


@router.get("/summary")
def get_research_summary() -> dict[str, Any]:
    """Return operational digest summary for continuous engineering research."""
    return get_continuous_research_engine().get_digest_summary().model_dump(mode="json")
