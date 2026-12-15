"""FastAPI Control Plane API routes for P5-03 Research Quality Evaluator."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.common_models.research_quality import (
    RegressionGateRequest,
    ResearchRunSubmission,
)
from workers.intelligence.research_quality_evaluator import (
    L3_VERIFIED_CAPABILITIES,
    RESEARCH_QUALITY_BENCHMARK_SPEC,
    ResearchQualityRegistry,
    build_human_labelled_evaluation_set,
)

router = APIRouter(
    prefix="/api/v1/discovery/research-quality",
    tags=["research-quality-evaluator"],
)

_REGISTRY = ResearchQualityRegistry()


def get_research_quality_registry() -> ResearchQualityRegistry:
    """Return the active in-process ResearchQualityRegistry."""
    return _REGISTRY


def reset_research_quality_registry() -> None:
    """Reset the in-process ResearchQualityRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = ResearchQualityRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P5-03."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/benchmark-spec")
def get_benchmark_spec() -> dict[str, Any]:
    """Return the P5-03 research quality benchmark specification."""
    return RESEARCH_QUALITY_BENCHMARK_SPEC.model_dump(mode="json")


@router.get("/dataset/default")
def get_default_evaluation_set() -> dict[str, Any]:
    """Return the human-labelled P5-03 evaluation set."""
    examples = build_human_labelled_evaluation_set()
    return {
        "dataset_id": RESEARCH_QUALITY_BENCHMARK_SPEC.dataset_fixture_id,
        "example_count": len(examples),
        "examples": [ex.model_dump(mode="json") for ex in examples],
    }


@router.post("/evaluate", status_code=status.HTTP_201_CREATED)
def evaluate_submission(submission: ResearchRunSubmission) -> dict[str, Any]:
    """Evaluate a Discovery research run against the P5-03 human-labelled benchmark."""
    report = get_research_quality_registry().evaluate_and_record(submission)
    return report.model_dump(mode="json")


@router.post("/regression-gate", status_code=status.HTTP_201_CREATED)
def run_regression_gate(payload: RegressionGateRequest) -> dict[str, Any]:
    """Run the P5-03 regression gate before promoting a research model or prompt change."""
    reg = get_research_quality_registry()

    if payload.baseline_report_id:
        baseline = reg.get_report(payload.baseline_report_id)
        if baseline is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Baseline report '{payload.baseline_report_id}' not found.",
            )
    elif payload.baseline_submission is not None:
        baseline = reg.evaluate_and_record(payload.baseline_submission)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either baseline_report_id or baseline_submission is required.",
        )

    if payload.candidate_report_id:
        candidate = reg.get_report(payload.candidate_report_id)
        if candidate is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Candidate report '{payload.candidate_report_id}' not found.",
            )
    elif payload.candidate_submission is not None:
        candidate = reg.evaluate_and_record(payload.candidate_submission)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either candidate_report_id or candidate_submission is required.",
        )

    decision = reg.run_regression_gate(
        baseline=baseline,
        candidate=candidate,
        thresholds=payload.thresholds,
    )
    return decision.model_dump(mode="json")


@router.get("/reports")
def list_reports() -> list[dict[str, Any]]:
    """List summary records of all P5-03 research quality evaluations."""
    return [
        {
            "report_id": r.report_id,
            "run_id": r.run_id,
            "model_id": r.model_id,
            "prompt_version": r.prompt_version,
            "overall_quality_score": r.overall_quality_score,
            "passed": r.passed,
            "hallucinated_source_rate": r.hallucination_audit.hallucinated_source_rate,
            "unsupported_claim_rate": r.hallucination_audit.unsupported_claim_rate,
            "expected_calibration_error": r.calibration.expected_calibration_error,
            "evaluated_at": r.evaluated_at,
        }
        for r in get_research_quality_registry().list_reports()
    ]


@router.get("/reports/{report_id}")
def get_report(report_id: str) -> dict[str, Any]:
    """Retrieve a full P5-03 research quality report by ID."""
    report = get_research_quality_registry().get_report(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Research quality report '{report_id}' not found.",
        )
    return report.model_dump(mode="json")


@router.get("/gates")
def list_gates() -> list[dict[str, Any]]:
    """List all recorded P5-03 regression gate decisions."""
    return [g.model_dump(mode="json") for g in get_research_quality_registry().list_gates()]
