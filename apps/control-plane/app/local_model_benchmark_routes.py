"""FastAPI Control Plane API routes for PR IA-07 — Local Model Benchmark Harness."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.benchmarks.local_model_benchmark import LocalModelBenchmarkHarness
from packages.common_models.local_model_benchmark import (
    L3_VERIFIED_CAPABILITIES,
    BenchmarkRunRequest,
)

router = APIRouter(
    prefix="/api/v1/benchmarks/local-models",
    tags=["local-model-benchmark"],
)

_DEFAULT_PERSIST_DIR = Path("data") / "benchmarks" / "local_models"
_HARNESS: LocalModelBenchmarkHarness = LocalModelBenchmarkHarness(
    persist_dir=_DEFAULT_PERSIST_DIR,
)


def get_local_model_benchmark_harness() -> LocalModelBenchmarkHarness:
    """Return the active in-process LocalModelBenchmarkHarness."""
    return _HARNESS


def reset_local_model_benchmark_harness(
    instance: LocalModelBenchmarkHarness | None = None,
) -> None:
    """Reset the in-process LocalModelBenchmarkHarness (used in tests)."""
    global _HARNESS
    _HARNESS = instance or LocalModelBenchmarkHarness(persist_dir=_DEFAULT_PERSIST_DIR)


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by PR IA-07."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/tasks")
def list_benchmark_tasks() -> list[dict[str, Any]]:
    """List all repeatable benchmark tasks in the IA-07 suite."""
    return [t.model_dump(mode="json") for t in get_local_model_benchmark_harness().tasks]


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def run_local_model_benchmark(request: BenchmarkRunRequest) -> dict[str, Any]:
    """Execute a repeatable benchmark run across one or more local Qwen model configs."""
    try:
        report = get_local_model_benchmark_harness().run(
            models=request.models,
            categories=request.categories,
            hardware_profile=request.hardware_profile,
            persist=request.persist,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.get("/runs")
def list_benchmark_runs() -> list[dict[str, Any]]:
    """List persisted benchmark run reports."""
    reports = get_local_model_benchmark_harness().list_reports()
    return [
        {
            "run_id": r.run_id,
            "suite_version": r.suite_version,
            "created_at": r.created_at.isoformat(),
            "task_count": r.task_count,
            "models_tested": [m.config_key for m in r.models_tested],
            "recommendation": r.recommendation.model_dump(mode="json")
            if r.recommendation
            else None,
        }
        for r in reports
    ]


@router.get("/runs/{run_id}")
def get_benchmark_run(run_id: str) -> dict[str, Any]:
    """Retrieve a persisted benchmark run report by run_id."""
    report = get_local_model_benchmark_harness().load_report(run_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Benchmark run '{run_id}' not found.",
        )
    return report.model_dump(mode="json")


@router.get("/recommendation/latest")
def get_latest_recommendation() -> dict[str, Any]:
    """Return the latest evidence-based starting Qwen configuration recommendation."""
    reports = get_local_model_benchmark_harness().list_reports()
    for report in reports:
        if report.recommendation is not None:
            return report.recommendation.model_dump(mode="json")
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="No persisted benchmark recommendations available yet.",
    )
