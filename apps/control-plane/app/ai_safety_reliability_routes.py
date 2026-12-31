"""PR 1.17 — AI Safety and Reliability API Routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.ai_safety_reliability_engine import (
    AiSafetyPolicyError,
    ai_safety_engine,
)

router = APIRouter(prefix="/api/v1/ai-safety", tags=["ai-safety-reliability"])


class AiEvaluationRequest(BaseModel):
    organization_id: str = Field(default="org-harborlight-pilot", min_length=1)
    action_type: str = Field(
        ..., description="classify | extract | summarize | forecast | recommend"
    )
    domain: str = Field(
        ..., description="e.g. donation_intake, eligibility, acceptance, allocation, distribution"
    )
    input_text: str = Field(default="")
    provider: str = Field(default="ollama-local")
    model_id: str = Field(default="qwen2.5-coder:14b")
    model_version: str = Field(default="1.0")
    raw_output: dict[str, Any] | None = Field(default=None)
    provider_failed: bool = Field(default=False)
    autonomous_execute_requested: bool = Field(default=False)
    latency_ms: int = Field(default=0, ge=0)


class HumanApprovalRequest(BaseModel):
    approver_id: str = Field(..., min_length=1)
    approver_role: str = Field(..., min_length=1)
    actor_type: str = Field(default="human")
    decision: str = Field(default="APPROVED")
    reason: str = Field(default="")


@router.get("/summary")
def get_ai_safety_summary() -> dict[str, Any]:
    """Return AI safety & reliability policy rules and live governance metrics."""
    return ai_safety_engine.get_summary()


@router.get("/evaluations")
def list_ai_evaluations(
    organization_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List AI evaluations with optional tenant and status filters."""
    return ai_safety_engine.list_evaluations(organization_id=organization_id, status=status)


@router.post("/evaluate", status_code=201)
def evaluate_ai_action(payload: AiEvaluationRequest) -> dict[str, Any]:
    """Run an AI operation through schema validation, provenance logging, fallback, and approval gating."""
    try:
        record = ai_safety_engine.evaluate(
            organization_id=payload.organization_id,
            action_type=payload.action_type,
            domain=payload.domain,
            input_text=payload.input_text,
            provider=payload.provider,
            model_id=payload.model_id,
            model_version=payload.model_version,
            raw_output=payload.raw_output,
            provider_failed=payload.provider_failed,
            autonomous_execute_requested=payload.autonomous_execute_requested,
            latency_ms=payload.latency_ms,
        )
    except AiSafetyPolicyError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return record.to_dict()


@router.post("/evaluations/{evaluation_id}/approve")
def approve_ai_evaluation(evaluation_id: str, payload: HumanApprovalRequest) -> dict[str, Any]:
    """Approve or reject a sensitive AI recommendation as an authorized human."""
    try:
        record = ai_safety_engine.approve_decision(
            evaluation_id=evaluation_id,
            approver_id=payload.approver_id,
            approver_role=payload.approver_role,
            actor_type=payload.actor_type,
            decision=payload.decision,
            reason=payload.reason,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AiSafetyPolicyError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return record.to_dict()


@router.get("/provenance")
def list_ai_provenance(
    organization_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List immutable model/provider provenance records."""
    return ai_safety_engine.list_provenance(organization_id=organization_id)
