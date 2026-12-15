"""FastAPI Control Plane API routes for P7-01 Engineering Task Benchmark Suite."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.engineering_task_benchmark import (
    BenchmarkSuiteSubmission,
    PromotionGateRequest,
)
from workers.intelligence.engineering_task_benchmark import (
    DEFAULT_DATASET_VERSION,
    L3_VERIFIED_CAPABILITIES,
    EngineeringTaskBenchmarkRegistry,
)

router = APIRouter(
    prefix="/api/v1/benchmarks/engineering-tasks",
    tags=["engineering-task-benchmark"],
)

_REGISTRY = EngineeringTaskBenchmarkRegistry()


def get_engineering_benchmark_registry() -> EngineeringTaskBenchmarkRegistry:
    """Return the active in-process EngineeringTaskBenchmarkRegistry."""
    return _REGISTRY


def reset_engineering_benchmark_registry() -> None:
    """Reset the in-process EngineeringTaskBenchmarkRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = EngineeringTaskBenchmarkRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P7-01."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/datasets")
def list_datasets() -> list[dict[str, Any]]:
    """List registered versioned benchmark datasets with SHA-256 checksums."""
    return get_engineering_benchmark_registry().list_datasets()


@router.get("/datasets/{dataset_id}")
def get_dataset(
    dataset_id: str,
    version: str = Query(default=DEFAULT_DATASET_VERSION),
    include_held_out: bool = Query(default=False),
) -> dict[str, Any]:
    """Inspect a versioned benchmark dataset (held-out prompts redacted by default)."""
    view = get_engineering_benchmark_registry().get_dataset_public_view(
        dataset_id, version, include_held_out=include_held_out
    )
    if view is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dataset '{dataset_id}' version '{version}' not found.",
        )
    return view


@router.post("/evaluate", status_code=status.HTTP_201_CREATED)
def evaluate_submission(submission: BenchmarkSuiteSubmission) -> dict[str, Any]:
    """Evaluate a model/workflow run against a fixed versioned engineering dataset."""
    try:
        report = get_engineering_benchmark_registry().evaluate_and_record(submission)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.get("/reports")
def list_reports(
    model_id: str | None = Query(default=None),
    provider: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List summary records of evaluated P7-01 engineering benchmark runs."""
    return [
        {
            "report_id": r.report_id,
            "run_id": r.run_id,
            "dataset_id": r.dataset_id,
            "dataset_version": r.dataset_version,
            "model_id": r.metadata.model_id,
            "model_version": r.metadata.model_version,
            "provider": r.metadata.provider,
            "prompt_version": r.metadata.prompt_version,
            "overall_quality_score": r.overall_quality_score,
            "held_out_quality_score": r.held_out_quality_score,
            "pass_rate": r.pass_rate,
            "avg_latency_ms": r.avg_latency_ms,
            "p95_latency_ms": r.p95_latency_ms,
            "total_cost_usd": r.total_cost_usd,
            "intervention_rate": r.intervention_rate,
            "passed": r.passed,
            "evaluated_at": r.evaluated_at,
        }
        for r in get_engineering_benchmark_registry().list_reports(
            model_id=model_id, provider=provider
        )
    ]


@router.get("/reports/{report_id}")
def get_report(report_id: str) -> dict[str, Any]:
    """Retrieve a full P7-01 engineering benchmark report by ID."""
    report = get_engineering_benchmark_registry().get_report(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Benchmark report '{report_id}' not found.",
        )
    return report.model_dump(mode="json")


@router.post("/promotion-gate", status_code=status.HTTP_201_CREATED)
def run_promotion_gate(payload: PromotionGateRequest) -> dict[str, Any]:
    """Generate a pre-promotion regression report comparing baseline vs candidate."""
    reg = get_engineering_benchmark_registry()

    if payload.baseline_report_id:
        baseline = reg.get_report(payload.baseline_report_id)
        if baseline is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Baseline report '{payload.baseline_report_id}' not found.",
            )
    elif payload.baseline_submission is not None:
        try:
            baseline = reg.evaluate_and_record(payload.baseline_submission)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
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
        try:
            candidate = reg.evaluate_and_record(payload.candidate_submission)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either candidate_report_id or candidate_submission is required.",
        )

    decision = reg.run_promotion_gate(
        baseline=baseline,
        candidate=candidate,
        thresholds=payload.thresholds,
    )
    return decision.model_dump(mode="json")


@router.get("/promotion-gates")
def list_promotion_gates() -> list[dict[str, Any]]:
    """List all recorded P7-01 pre-promotion regression reports."""
    return [g.model_dump(mode="json") for g in get_engineering_benchmark_registry().list_gates()]
