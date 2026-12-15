"""FastAPI Control Plane API routes for P5-02 Claim and Evidence Graph."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from packages.common_models.claim_evidence_graph import (
    ClaimLifecycleStage,
    ClaimRecord,
    EvidenceEdge,
    FreshnessStatus,
    SourceNode,
)
from packages.evidence.claim_graph import (
    L3_VERIFIED_CAPABILITIES,
    ClaimEvidenceGraph,
    EntityNotFoundError,
    LifecycleTransitionError,
)

router = APIRouter(
    prefix="/api/v1/discovery/claim-graph",
    tags=["discovery-claim-graph"],
)

_GRAPH = ClaimEvidenceGraph()


def get_claim_graph() -> ClaimEvidenceGraph:
    """Return the active in-process ClaimEvidenceGraph."""
    return _GRAPH


def reset_claim_graph() -> None:
    """Reset the in-process ClaimEvidenceGraph (used in tests)."""
    global _GRAPH
    _GRAPH = ClaimEvidenceGraph()


class LifecycleTransitionRequest(BaseModel):
    target_stage: ClaimLifecycleStage
    actor: str = Field(default="api", min_length=1, max_length=128)
    reason: str = Field(default="", max_length=500)
    as_of: datetime | None = None


class DossierRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    research_question: str = Field(min_length=1, max_length=1000)
    claim_ids: list[str] | None = None
    as_of: datetime | None = None


class FreshnessSweepRequest(BaseModel):
    as_of: datetime | None = None


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P5-02 Claim and Evidence Graph."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/sources", status_code=status.HTTP_201_CREATED)
def register_source(source: SourceNode) -> dict[str, Any]:
    """Register a research source node with transparent 6-factor quality assessment."""
    stored = get_claim_graph().add_source(source)
    return stored.model_dump(mode="json")


@router.get("/sources")
def list_sources() -> list[dict[str, Any]]:
    """List all registered source nodes in the claim-evidence graph."""
    return [s.model_dump(mode="json") for s in get_claim_graph().list_sources()]


@router.post("/claims", status_code=status.HTTP_201_CREATED)
def create_claim(claim: ClaimRecord) -> dict[str, Any]:
    """Create a claim record in the graph (unsupported claims are marked as hypotheses)."""
    try:
        stored = get_claim_graph().add_claim(claim)
    except LifecycleTransitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "lifecycle_guard_violation", "message": str(exc)},
        ) from exc
    return stored.model_dump(mode="json")


@router.get("/claims")
def list_claims(
    lifecycle_stage: ClaimLifecycleStage | None = Query(default=None),
    freshness_status: FreshnessStatus | None = Query(default=None),
    only_hypotheses: bool = Query(default=False),
    only_contested: bool = Query(default=False),
) -> list[dict[str, Any]]:
    """List claim records with optional lifecycle, freshness, hypothesis, and contested filters."""
    claims = get_claim_graph().list_claims(
        lifecycle_stage=lifecycle_stage,
        freshness_status=freshness_status,
        only_hypotheses=only_hypotheses,
        only_contested=only_contested,
    )
    return [c.model_dump(mode="json") for c in claims]


@router.get("/claims/{claim_id}")
def evaluate_claim_endpoint(claim_id: str) -> dict[str, Any]:
    """Return full traceable evaluation of a claim (independence, confidence, contradictions, freshness)."""
    try:
        evaluation = get_claim_graph().evaluate_claim(claim_id)
    except EntityNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return evaluation.model_dump(mode="json")


@router.post("/claims/{claim_id}/transition")
def transition_claim_endpoint(
    claim_id: str,
    payload: LifecycleTransitionRequest,
) -> dict[str, Any]:
    """Transition a claim to a new lifecycle stage, enforcing evidence and freshness guards."""
    try:
        updated = get_claim_graph().transition_claim(
            claim_id,
            payload.target_stage,
            actor=payload.actor,
            reason=payload.reason,
            as_of=payload.as_of,
        )
    except EntityNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except LifecycleTransitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "lifecycle_guard_violation", "message": str(exc)},
        ) from exc
    return updated.model_dump(mode="json")


@router.post("/evidence", status_code=status.HTTP_201_CREATED)
def link_evidence_endpoint(edge: EvidenceEdge) -> dict[str, Any]:
    """Link a source-to-claim support/challenge/qualify evidence edge."""
    try:
        stored = get_claim_graph().link_evidence(edge)
    except EntityNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return stored.model_dump(mode="json")


@router.get("/contradictions")
def list_contradictions() -> list[dict[str, Any]]:
    """Detect and return all source-challenge and cross-claim contradictions."""
    return [c.model_dump(mode="json") for c in get_claim_graph().detect_contradictions()]


@router.post("/freshness/sweep")
def sweep_freshness_endpoint(payload: FreshnessSweepRequest | None = None) -> dict[str, Any]:
    """Evaluate freshness and expiry across all claims in the graph."""
    as_of = payload.as_of if payload else None
    report = get_claim_graph().sweep_freshness(as_of=as_of)
    return report.model_dump(mode="json")


@router.post("/dossiers", status_code=status.HTTP_201_CREATED)
def build_dossier_endpoint(payload: DossierRequest) -> dict[str, Any]:
    """Build a traceable ResearchDossier where unsupported claims are marked as hypotheses."""
    try:
        dossier = get_claim_graph().build_research_dossier(
            title=payload.title,
            research_question=payload.research_question,
            claim_ids=payload.claim_ids,
            as_of=payload.as_of,
        )
    except EntityNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return dossier.model_dump(mode="json")
