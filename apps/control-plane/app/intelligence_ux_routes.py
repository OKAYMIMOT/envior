"""PR 1.6 — Phase 6: Intelligence & User Experience Control Plane Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from workers.intelligence.harborlight_intelligence_ux import (
    WorkspaceRole,
    get_intelligence_ux_engine,
)

router = APIRouter(prefix="/api/v1/intelligence-ux", tags=["intelligence-ux"])


class ClassifyDonationRequest(BaseModel):
    org_id: str = Field(default="org-harborlight-pilot")
    description: str = Field(..., min_length=3)
    donor_name: str = Field(default="Fictional Donor")


class ExtractItemsRequest(BaseModel):
    org_id: str = Field(default="org-harborlight-pilot")
    raw_text: str = Field(..., min_length=3)


class DuplicateCheckRequest(BaseModel):
    org_id: str = Field(default="org-harborlight-pilot")
    description: str = Field(..., min_length=3)
    donor_name: str = Field(default="")


class ResourceMatchRequest(BaseModel):
    org_id: str = Field(default="org-harborlight-pilot")
    need_category: str = Field(..., min_length=2)
    quantity_needed: int = Field(..., ge=1)
    available_lots: list[dict[str, Any]] = Field(default_factory=list)


class ForecastDemandRequest(BaseModel):
    org_id: str = Field(default="org-harborlight-pilot")
    category: str = Field(..., min_length=2)
    current_stock: int = Field(..., ge=0)
    weekly_burn_rate: int = Field(..., ge=0)


class StaffQARequest(BaseModel):
    org_id: str = Field(default="org-harborlight-pilot")
    question: str = Field(..., min_length=3)


class HumanDecisionRequest(BaseModel):
    actor: str = Field(..., min_length=2)
    decision: str = Field(..., description="APPROVED or REJECTED")
    rationale: str = Field(..., min_length=3)


@router.get("/command-center")
def get_command_center(
    org_id: str = Query(default="org-harborlight-pilot"),
    role: WorkspaceRole = Query(default=WorkspaceRole.OPERATIONS_STAFF),
) -> dict[str, Any]:
    """Return role-aware Operational Command Center snapshot (PR 32 & PR 34)."""
    engine = get_intelligence_ux_engine()
    return engine.build_command_center_snapshot(org_id=org_id, role=role)


@router.post("/classify-donation")
def classify_donation(payload: ClassifyDonationRequest) -> dict[str, Any]:
    """Classify a donation into a Harborlight resource category (requires human approval)."""
    engine = get_intelligence_ux_engine()
    rec = engine.classify_donation(
        org_id=payload.org_id,
        description=payload.description,
        donor_name=payload.donor_name,
    )
    return rec.to_dict()


@router.post("/extract-items")
def extract_items(payload: ExtractItemsRequest) -> dict[str, Any]:
    """Extract structured item records from free-text intake notes."""
    engine = get_intelligence_ux_engine()
    rec = engine.extract_items(org_id=payload.org_id, raw_text=payload.raw_text)
    return rec.to_dict()


@router.post("/detect-duplicates")
def detect_duplicates(payload: DuplicateCheckRequest) -> dict[str, Any]:
    """Check for potential duplicate donation submissions within the tenant."""
    engine = get_intelligence_ux_engine()
    return engine.detect_duplicates(
        org_id=payload.org_id,
        description=payload.description,
        donor_name=payload.donor_name,
    )


@router.post("/match-resources")
def match_resources(payload: ResourceMatchRequest) -> dict[str, Any]:
    """Recommend inventory lots for a beneficiary need (requires human approval)."""
    engine = get_intelligence_ux_engine()
    rec = engine.recommend_resource_match(
        org_id=payload.org_id,
        need_category=payload.need_category,
        quantity_needed=payload.quantity_needed,
        available_lots=payload.available_lots,
    )
    return rec.to_dict()


@router.post("/forecast-demand")
def forecast_demand(payload: ForecastDemandRequest) -> dict[str, Any]:
    """Forecast 30-day inventory demand and identify reorder/shortfall risk."""
    engine = get_intelligence_ux_engine()
    return engine.forecast_demand(
        org_id=payload.org_id,
        category=payload.category,
        current_stock=payload.current_stock,
        weekly_burn_rate=payload.weekly_burn_rate,
    )


@router.post("/staff-qa")
def staff_qa(payload: StaffQARequest) -> dict[str, Any]:
    """Answer operational staff questions with grounded policy citations."""
    engine = get_intelligence_ux_engine()
    return engine.staff_qa(org_id=payload.org_id, question=payload.question)


@router.post("/recommendations/{recommendation_id}/decision")
def decide_recommendation(
    recommendation_id: str,
    payload: HumanDecisionRequest,
) -> dict[str, Any]:
    """Record an authorized human's approval or rejection for a sensitive AI recommendation."""
    engine = get_intelligence_ux_engine()
    try:
        rec = engine.record_human_decision(
            recommendation_id=recommendation_id,
            actor=payload.actor,
            decision=payload.decision,
            rationale=payload.rationale,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return rec.to_dict()


@router.get("/accessibility-audit")
def get_accessibility_audit() -> dict[str, Any]:
    """Return WCAG 2.1 AA and browser compatibility verification status."""
    engine = get_intelligence_ux_engine()
    return engine.get_accessibility_audit()
