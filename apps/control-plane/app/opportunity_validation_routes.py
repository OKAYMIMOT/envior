"""FastAPI Control Plane API routes for P5-04 Opportunity Validation & Outcome Tracking."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from packages.common_models.opportunity_validation import (
    CompetingSolution,
    ExperimentPlan,
    FeasibilityAssessment,
    FindingStatus,
    OutcomeRecord,
    UserProblemEvidence,
)
from workers.intelligence.opportunity_validation import (
    L3_VERIFIED_CAPABILITIES,
    HypothesisNotFoundError,
    OpportunityValidationTracker,
    ValidationGateError,
)

router = APIRouter(
    prefix="/api/v1/discovery/opportunities",
    tags=["opportunity-validation"],
)

_TRACKER = OpportunityValidationTracker()


def get_opportunity_tracker() -> OpportunityValidationTracker:
    """Return the active in-process OpportunityValidationTracker."""
    return _TRACKER


def reset_opportunity_tracker() -> None:
    """Reset the in-process OpportunityValidationTracker (used in tests)."""
    global _TRACKER
    _TRACKER = OpportunityValidationTracker()


class HypothesisCreateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    problem_statement: str = Field(min_length=10, max_length=2000)
    opportunity_statement: str = Field(min_length=10, max_length=2000)
    affected_stakeholders: list[str] = Field(min_length=1)
    requires_real_world_validation: bool = True
    initial_confidence: float = Field(default=0.35, ge=0.0, le=1.0)
    hypothesis_id: str | None = None


class VerifyFindingRequest(BaseModel):
    revised_by: str = Field(min_length=1)
    rationale: str = Field(min_length=3)


class ReviseFindingRequest(BaseModel):
    revised_by: str = Field(min_length=1)
    rationale: str = Field(min_length=3)
    new_problem_statement: str | None = None
    new_opportunity_statement: str | None = None
    new_status: FindingStatus | None = None
    new_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    evidence_ids: list[str] | None = None


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P5-04."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/hypotheses", status_code=status.HTTP_201_CREATED)
def create_hypothesis(payload: HypothesisCreateRequest) -> dict[str, Any]:
    """Create a problem/opportunity hypothesis record."""
    record = get_opportunity_tracker().create_hypothesis(
        title=payload.title,
        problem_statement=payload.problem_statement,
        opportunity_statement=payload.opportunity_statement,
        affected_stakeholders=payload.affected_stakeholders,
        requires_real_world_validation=payload.requires_real_world_validation,
        initial_confidence=payload.initial_confidence,
        hypothesis_id=payload.hypothesis_id,
    )
    return record.model_dump(mode="json")


@router.get("/hypotheses")
def list_hypotheses() -> list[dict[str, Any]]:
    """List summary records of all opportunity hypotheses."""
    return [
        {
            "hypothesis_id": r.hypothesis_id,
            "title": r.title,
            "status": r.status.value,
            "confidence": r.confidence,
            "version": r.version,
            "requires_real_world_validation": r.requires_real_world_validation,
            "evidence_count": len(r.evidence),
            "experiment_count": len(r.experiment_plans),
            "outcome_count": len(r.outcomes),
            "revision_count": len(r.revision_history),
            "updated_at": r.updated_at.isoformat(),
        }
        for r in get_opportunity_tracker().list_all()
    ]


@router.get("/hypotheses/{hypothesis_id}")
def get_hypothesis(hypothesis_id: str) -> dict[str, Any]:
    """Retrieve a full opportunity hypothesis record by ID."""
    try:
        record = get_opportunity_tracker().get(hypothesis_id)
    except HypothesisNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/hypotheses/{hypothesis_id}/evidence", status_code=status.HTTP_201_CREATED)
def add_evidence(hypothesis_id: str, evidence: UserProblemEvidence) -> dict[str, Any]:
    """Append typed user/problem evidence and update confidence."""
    try:
        record = get_opportunity_tracker().add_evidence(hypothesis_id, evidence)
    except HypothesisNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.put("/hypotheses/{hypothesis_id}/feasibility")
def set_feasibility(hypothesis_id: str, feasibility: FeasibilityAssessment) -> dict[str, Any]:
    """Record or update market and technical feasibility."""
    try:
        record = get_opportunity_tracker().set_feasibility(hypothesis_id, feasibility)
    except HypothesisNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/hypotheses/{hypothesis_id}/competitors", status_code=status.HTTP_201_CREATED)
def add_competing_solution(hypothesis_id: str, solution: CompetingSolution) -> dict[str, Any]:
    """Record a competing solution against the opportunity hypothesis."""
    try:
        record = get_opportunity_tracker().add_competing_solution(hypothesis_id, solution)
    except HypothesisNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/hypotheses/{hypothesis_id}/experiments", status_code=status.HTTP_201_CREATED)
def add_experiment_plan(hypothesis_id: str, plan: ExperimentPlan) -> dict[str, Any]:
    """Attach a structured experiment plan to the hypothesis."""
    try:
        record = get_opportunity_tracker().add_experiment_plan(hypothesis_id, plan)
    except HypothesisNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/hypotheses/{hypothesis_id}/outcomes", status_code=status.HTTP_201_CREATED)
def record_outcome(hypothesis_id: str, outcome: OutcomeRecord) -> dict[str, Any]:
    """Capture an outcome and recalibrate confidence."""
    try:
        record = get_opportunity_tracker().record_outcome(hypothesis_id, outcome)
    except HypothesisNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.get("/hypotheses/{hypothesis_id}/verification-readiness")
def get_verification_readiness(hypothesis_id: str) -> dict[str, Any]:
    """Evaluate whether a hypothesis passes all gates to become a verified finding."""
    try:
        gate = get_opportunity_tracker().evaluate_verification_readiness(hypothesis_id)
    except HypothesisNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return gate.model_dump(mode="json")


@router.post("/hypotheses/{hypothesis_id}/verify")
def promote_to_verified(hypothesis_id: str, payload: VerifyFindingRequest) -> dict[str, Any]:
    """Promote a hypothesis to VERIFIED_FINDING (blocked if desk research only)."""
    try:
        record = get_opportunity_tracker().promote_to_verified(
            hypothesis_id,
            revised_by=payload.revised_by,
            rationale=payload.rationale,
        )
    except HypothesisNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValidationGateError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error": "verification_gate_blocked",
                "message": str(exc),
                "gate_result": exc.gate_result.model_dump(mode="json"),
            },
        ) from exc
    return record.model_dump(mode="json")


@router.post("/hypotheses/{hypothesis_id}/revise")
def revise_finding(hypothesis_id: str, payload: ReviseFindingRequest) -> dict[str, Any]:
    """Revise a finding without erasing revision or confidence history."""
    try:
        record = get_opportunity_tracker().revise_finding(
            hypothesis_id,
            rationale=payload.rationale,
            revised_by=payload.revised_by,
            new_problem_statement=payload.new_problem_statement,
            new_opportunity_statement=payload.new_opportunity_statement,
            new_status=payload.new_status,
            new_confidence=payload.new_confidence,
            evidence_ids=payload.evidence_ids,
        )
    except HypothesisNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValidationGateError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error": "verification_gate_blocked",
                "message": str(exc),
                "gate_result": exc.gate_result.model_dump(mode="json"),
            },
        ) from exc
    return record.model_dump(mode="json")


@router.get("/hypotheses/{hypothesis_id}/history")
def get_history(hypothesis_id: str) -> dict[str, Any]:
    """Retrieve append-only revision history and confidence update history."""
    try:
        record = get_opportunity_tracker().get(hypothesis_id)
    except HypothesisNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "hypothesis_id": record.hypothesis_id,
        "version": record.version,
        "status": record.status.value,
        "confidence": record.confidence,
        "revision_history": [r.model_dump(mode="json") for r in record.revision_history],
        "confidence_history": [c.model_dump(mode="json") for c in record.confidence_history],
    }


@router.post("/hypotheses/{hypothesis_id}/frontier-precheck")
def run_frontier_precheck(hypothesis_id: str) -> dict[str, Any]:
    """Run reused `packages.frontier.opportunity_validation.OpportunityValidator` precheck."""
    try:
        report = get_opportunity_tracker().run_frontier_precheck(hypothesis_id)
    except HypothesisNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return report.model_dump(mode="json")
