"""FastAPI routes for the Evidence Ledger (PR 1.7)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from packages.dscvrysrch.evidence_ledger import (
    CitationLocator,
    Claim,
    ClaimStatus,
    EvidenceItem,
    EvidenceLedgerStore,
    EvidenceStance,
)


class CreateClaimRequest(BaseModel):
    project_id: str
    statement: str
    created_by: str
    reason: str = "Initial claim creation"


class AddEvidenceRequest(BaseModel):
    source_id: str
    source_version: str
    stance: EvidenceStance
    summary: str
    locator: CitationLocator
    recorded_by: str
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    ingestion_job_id: str | None = None
    artifact_hash: str | None = None


class TransitionClaimRequest(BaseModel):
    to_status: ClaimStatus
    actor: str
    reason: str


def _get_store(request: Request) -> EvidenceLedgerStore:
    return request.app.state.evidence_ledger_store  # type: ignore[no-any-return]


def build_evidence_router() -> APIRouter:
    """Build the FastAPI router for evidence ledger endpoints."""
    router = APIRouter(prefix="/api/v1/evidence", tags=["evidence"])

    @router.post("/claims", response_model=Claim, status_code=status.HTTP_201_CREATED)
    def create_claim(payload: CreateClaimRequest, request: Request) -> Claim:
        store = _get_store(request)
        try:
            return store.create_claim(
                project_id=payload.project_id,
                statement=payload.statement,
                created_by=payload.created_by,
                reason=payload.reason,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @router.get("/claims", response_model=list[Claim])
    def list_claims(
        request: Request,
        project_id: str | None = None,
        claim_status: ClaimStatus | None = None,
    ) -> list[Claim]:
        return _get_store(request).list_claims(project_id=project_id, status=claim_status)

    @router.get("/claims/{claim_id}", response_model=Claim)
    def get_claim(claim_id: str, request: Request) -> Claim:
        try:
            return _get_store(request).get_claim(claim_id)
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/claims/{claim_id}/evidence",
        response_model=EvidenceItem,
        status_code=status.HTTP_201_CREATED,
    )
    def add_evidence(
        claim_id: str,
        payload: AddEvidenceRequest,
        request: Request,
    ) -> EvidenceItem:
        store = _get_store(request)
        try:
            return store.add_evidence(
                claim_id=claim_id,
                source_id=payload.source_id,
                source_version=payload.source_version,
                stance=payload.stance,
                summary=payload.summary,
                locator=payload.locator,
                recorded_by=payload.recorded_by,
                confidence=payload.confidence,
                ingestion_job_id=payload.ingestion_job_id,
                artifact_hash=payload.artifact_hash,
            )
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @router.get("/claims/{claim_id}/evidence", response_model=list[EvidenceItem])
    def list_evidence_for_claim(
        claim_id: str,
        request: Request,
        stance: EvidenceStance | None = None,
    ) -> list[EvidenceItem]:
        try:
            return _get_store(request).list_evidence_for_claim(claim_id, stance=stance)
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post("/claims/{claim_id}/transition", response_model=Claim)
    def transition_claim(
        claim_id: str,
        payload: TransitionClaimRequest,
        request: Request,
    ) -> Claim:
        try:
            return _get_store(request).transition_claim_status(
                claim_id=claim_id,
                to_status=payload.to_status,
                actor=payload.actor,
                reason=payload.reason,
            )
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @router.get("/claims/{claim_id}/traceability")
    def get_claim_traceability(claim_id: str, request: Request) -> dict[str, Any]:
        try:
            return _get_store(request).get_claim_traceability(claim_id)
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.get("/sources/{source_id}/claims", response_model=list[Claim])
    def list_claims_for_source(
        source_id: str,
        request: Request,
        source_version: str | None = None,
    ) -> list[Claim]:
        return _get_store(request).list_claims_for_source(source_id, source_version=source_version)

    return router
