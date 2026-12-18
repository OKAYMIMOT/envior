"""PR 1.11 — Evidence over optimism API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.evidence_over_optimism_engine import evidence_over_optimism_engine

router = APIRouter(
    prefix="/api/v1/evidence-over-optimism",
    tags=["evidence-over-optimism"],
)


class ClaimEvaluationRequest(BaseModel):
    feature: str = Field(..., description="Feature or workflow being evaluated.")
    claim_domain: str = Field(
        ...,
        description="Domain: e2e_workflow, service_delivery, disaster_recovery, audit_replication, ui_action, or custom.",
    )
    claimed_status: str = Field(
        ...,
        description="Claimed status: not_implemented, implemented, simulated, tested, verified, blocked, production_ready.",
    )
    provided_proofs: list[str] = Field(
        default_factory=list,
        description="Proof artifacts actually executed/observed.",
    )
    what_was_tested: str = Field(..., description="Exact description of what was tested.")
    where_it_ran: str = Field(..., description="Exact environment where it ran.")
    unverified_gaps: list[str] = Field(
        default_factory=list,
        description="Explicit list of what remains unverified.",
    )
    recorded_by: str = "engineer"


@router.get("/summary")
def get_evidence_over_optimism_summary() -> dict[str, Any]:
    return evidence_over_optimism_engine.summary()


@router.get("/rules")
def list_anti_optimism_rules() -> dict[str, Any]:
    rules = evidence_over_optimism_engine.list_rules()
    return {"rules": rules, "count": len(rules)}


@router.get("/records")
def list_evidence_records() -> dict[str, Any]:
    records = evidence_over_optimism_engine.list_records()
    return {"records": records, "count": len(records)}


@router.post("/evaluate-claim")
def evaluate_evidence_claim(req: ClaimEvaluationRequest) -> dict[str, Any]:
    try:
        return evidence_over_optimism_engine.evaluate_claim(
            feature=req.feature,
            claim_domain=req.claim_domain,
            claimed_status=req.claimed_status,
            provided_proofs=req.provided_proofs,
            what_was_tested=req.what_was_tested,
            where_it_ran=req.where_it_ran,
            unverified_gaps=req.unverified_gaps,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/records")
def record_evidence_entry(req: ClaimEvaluationRequest) -> dict[str, Any]:
    try:
        return evidence_over_optimism_engine.record_evidence(
            feature=req.feature,
            claim_domain=req.claim_domain,
            claimed_status=req.claimed_status,
            provided_proofs=req.provided_proofs,
            what_was_tested=req.what_was_tested,
            where_it_ran=req.where_it_ran,
            unverified_gaps=req.unverified_gaps,
            recorded_by=req.recorded_by,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
