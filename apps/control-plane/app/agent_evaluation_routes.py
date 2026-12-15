"""FastAPI Control Plane API routes for PR IA-17 — Independent Agent Evaluation Framework."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.benchmarks.agent_evaluation import IndependentAgentEvaluator
from packages.common_models.agent_evaluation import (
    L3_VERIFIED_CAPABILITIES,
    BenchmarkDataset,
    EvaluationRunRequest,
)

router = APIRouter(
    prefix="/api/v1/evaluations/agents",
    tags=["independent-agent-evaluation"],
)

_DEFAULT_PERSIST_DIR = Path("data") / "evaluations" / "agents"
_EVALUATOR: IndependentAgentEvaluator = IndependentAgentEvaluator(
    persist_dir=_DEFAULT_PERSIST_DIR,
)


def get_independent_agent_evaluator() -> IndependentAgentEvaluator:
    """Return the active in-process IndependentAgentEvaluator."""
    return _EVALUATOR


def reset_independent_agent_evaluator(
    instance: IndependentAgentEvaluator | None = None,
) -> None:
    """Reset the in-process IndependentAgentEvaluator (used in tests)."""
    global _EVALUATOR
    _EVALUATOR = instance or IndependentAgentEvaluator(persist_dir=_DEFAULT_PERSIST_DIR)


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by PR IA-17."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/datasets")
def list_datasets() -> list[dict[str, Any]]:
    """List all registered agent benchmark datasets."""
    return [ds.model_dump(mode="json") for ds in get_independent_agent_evaluator().list_datasets()]


@router.post("/datasets", status_code=status.HTTP_201_CREATED)
def register_dataset(dataset: BenchmarkDataset) -> dict[str, Any]:
    """Register a custom benchmark dataset."""
    evaluator = get_independent_agent_evaluator()
    evaluator.register_dataset(dataset)
    return dataset.model_dump(mode="json")


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def create_evaluation_run(request: EvaluationRunRequest) -> dict[str, Any]:
    """Execute an independent agent evaluation run and optionally compare to a baseline."""
    evaluator = get_independent_agent_evaluator()
    try:
        record = evaluator.run_evaluation(
            submissions=request.submissions,
            dataset_id=request.dataset_id,
            custom_cases=request.custom_cases or None,
            persist=request.persist,
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    payload: dict[str, Any] = {"run": record.model_dump(mode="json")}
    if request.baseline_run_id:
        baseline = evaluator.store.load(request.baseline_run_id)
        if baseline is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Baseline run '{request.baseline_run_id}' not found.",
            )
        report = evaluator.compare_runs(baseline=baseline, candidate=record)
        payload["regression"] = report.model_dump(mode="json")
    return payload


@router.get("/runs")
def list_evaluation_runs() -> list[dict[str, Any]]:
    """List persisted evaluation run records."""
    return [r.model_dump(mode="json") for r in get_independent_agent_evaluator().store.list_runs()]


@router.get("/runs/{run_id}")
def get_evaluation_run(run_id: str) -> dict[str, Any]:
    """Fetch a persisted evaluation run record by ID."""
    record = get_independent_agent_evaluator().store.load(run_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Evaluation run '{run_id}' not found.",
        )
    return record.model_dump(mode="json")


@router.get("/runs/{baseline_run_id}/compare/{candidate_run_id}")
def compare_evaluation_runs(
    baseline_run_id: str,
    candidate_run_id: str,
    score_drop_tolerance: float = 0.01,
) -> dict[str, Any]:
    """Compare a candidate evaluation run against a persisted baseline run."""
    evaluator = get_independent_agent_evaluator()
    baseline = evaluator.store.load(baseline_run_id)
    if baseline is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Baseline run '{baseline_run_id}' not found.",
        )
    candidate = evaluator.store.load(candidate_run_id)
    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Candidate run '{candidate_run_id}' not found.",
        )
    report = evaluator.compare_runs(
        baseline=baseline,
        candidate=candidate,
        score_drop_tolerance=score_drop_tolerance,
    )
    return report.model_dump(mode="json")
