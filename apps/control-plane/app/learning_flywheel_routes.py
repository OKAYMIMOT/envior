"""FastAPI Control Plane API routes for P8-05 Outcome-Based Learning Flywheel."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.learning_flywheel import (
    L3_VERIFIED_CAPABILITIES,
    DownstreamTrialRequest,
    HeldOutCase,
    MemoryProposalRequest,
    OutcomeCaptureRequest,
    OutcomeStatus,
    ProposalStatus,
)
from workers.intelligence.learning_flywheel import OutcomeLearningFlywheel

router = APIRouter(
    prefix="/api/v1/self-improvement/learning-flywheel",
    tags=["learning-flywheel"],
)

_FLYWHEEL = OutcomeLearningFlywheel()


def get_learning_flywheel() -> OutcomeLearningFlywheel:
    """Return the active in-process OutcomeLearningFlywheel instance."""
    return _FLYWHEEL


def reset_learning_flywheel() -> None:
    """Reset the in-process OutcomeLearningFlywheel instance (used in tests)."""
    global _FLYWHEEL
    _FLYWHEEL = OutcomeLearningFlywheel()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P8-05."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/outcomes", status_code=status.HTTP_201_CREATED)
def capture_outcome(request: OutcomeCaptureRequest) -> dict[str, Any]:
    """Capture and retain a task outcome (success, failure, neutral, partial, or regression)."""
    record = get_learning_flywheel().capture_outcome(request)
    return record.model_dump(mode="json")


@router.get("/outcomes")
def list_outcomes(
    outcome_status: OutcomeStatus | None = Query(default=None, alias="status"),
    include_private: bool = Query(default=False),
) -> list[dict[str, Any]]:
    """List captured outcomes (including retained failed and neutral outcomes)."""
    records = get_learning_flywheel().list_outcomes(
        status=outcome_status,
        include_private=include_private,
    )
    return [record.model_dump(mode="json") for record in records]


@router.post("/proposals", status_code=status.HTTP_201_CREATED)
def propose_memory_update(request: MemoryProposalRequest) -> dict[str, Any]:
    """Propose a memory update from captured outcomes."""
    try:
        proposal = get_learning_flywheel().propose_memory_update(request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return proposal.model_dump(mode="json")


@router.get("/proposals")
def list_proposals(
    proposal_status: ProposalStatus | None = Query(default=None, alias="status"),
) -> list[dict[str, Any]]:
    """List memory update proposals."""
    proposals = get_learning_flywheel().list_proposals(status=proposal_status)
    return [proposal.model_dump(mode="json") for proposal in proposals]


@router.get("/proposals/{proposal_id}")
def get_proposal(proposal_id: str) -> dict[str, Any]:
    """Retrieve a single memory update proposal by ID."""
    proposal = get_learning_flywheel().get_proposal(proposal_id)
    if proposal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Proposal '{proposal_id}' not found.",
        )
    return proposal.model_dump(mode="json")


@router.post("/proposals/{proposal_id}/validate")
def validate_proposal(proposal_id: str) -> dict[str, Any]:
    """Run evidence, held-out contamination, and privacy validation on a proposal."""
    try:
        proposal = get_learning_flywheel().validate_proposal(proposal_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return proposal.model_dump(mode="json")


@router.post("/proposals/{proposal_id}/trials", status_code=status.HTTP_201_CREATED)
def record_downstream_trial(
    proposal_id: str,
    request: DownstreamTrialRequest,
) -> dict[str, Any]:
    """Record a downstream task trial to verify benefit and calibrate confidence."""
    try:
        proposal = get_learning_flywheel().record_downstream_trial(proposal_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return proposal.model_dump(mode="json")


@router.get("/calibration")
def get_calibration_report(num_bins: int = Query(default=5, ge=2, le=20)) -> dict[str, Any]:
    """Return Brier score, ECE, and reliability calibration buckets."""
    report = get_learning_flywheel().calibrate_confidence(num_bins=num_bins)
    return report.model_dump(mode="json")


@router.post("/held-out/cases", status_code=status.HTTP_201_CREATED)
def register_held_out_cases(cases: list[HeldOutCase]) -> list[dict[str, Any]]:
    """Register isolated held-out benchmark cases."""
    stored = get_learning_flywheel().register_held_out_cases(cases)
    return [case.model_dump(mode="json") for case in stored]


@router.post("/held-out/{benchmark_id}/evaluate")
def evaluate_held_out(benchmark_id: str) -> dict[str, Any]:
    """Run a read-only held-out evaluation with zero benchmark contamination."""
    try:
        report = get_learning_flywheel().evaluate_held_out(benchmark_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.post("/regressions/monitor")
def monitor_regressions(
    pass_rate_drop_threshold: float = Query(default=0.05, ge=0.0, le=1.0),
    max_unhelpful_trials: int = Query(default=2, ge=1, le=20),
    auto_rollback: bool = Query(default=True),
) -> dict[str, Any]:
    """Check active proposals for regressions and optionally roll back critical regressions."""
    report = get_learning_flywheel().monitor_regressions(
        pass_rate_drop_threshold=pass_rate_drop_threshold,
        max_unhelpful_trials=max_unhelpful_trials,
        auto_rollback=auto_rollback,
    )
    return report.model_dump(mode="json")


@router.get("/shared-knowledge")
def query_shared_knowledge(
    query: str = Query(min_length=2),
    top_k: int = Query(default=5, ge=1, le=25),
) -> list[dict[str, Any]]:
    """Query shared knowledge only (strictly excludes unauthorized private user data)."""
    entries = get_learning_flywheel().query_shared_knowledge(query=query, top_k=top_k)
    return [entry.model_dump(mode="json") for entry in entries]
