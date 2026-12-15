"""FastAPI Control Plane API routes for LM-11 — Independent Model and Specialist Evaluation."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.independent_evaluation import (
    HeldOutSuiteRegistration,
    IndependentEvaluationRequest,
)
from packages.common_models.specialist_profiles import SpecialistProfileId
from workers.intelligence.independent_model_evaluator import IndependentModelEvaluator

router = APIRouter(
    prefix="/api/v1/independent-evaluation",
    tags=["independent-evaluation"],
)

_EVALUATOR = IndependentModelEvaluator()


def get_independent_evaluator() -> IndependentModelEvaluator:
    """Return the active in-process IndependentModelEvaluator."""
    return _EVALUATOR


def reset_independent_evaluator(
    evaluator: IndependentModelEvaluator | None = None,
) -> None:
    """Reset the in-process IndependentModelEvaluator (used in tests)."""
    global _EVALUATOR
    _EVALUATOR = evaluator or IndependentModelEvaluator()


@router.get("/summary")
def get_evaluation_summary() -> dict[str, Any]:
    """Return summary metrics across all held-out suites and independent evaluation runs."""
    return get_independent_evaluator().summary()


@router.get("/suites")
def list_suites(
    profile_id: SpecialistProfileId | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List registered held-out evaluation suites."""
    return [
        s.model_dump(mode="json")
        for s in get_independent_evaluator().list_suites(profile_id=profile_id)
    ]


@router.get("/suites/{suite_id}")
def get_suite(suite_id: str) -> dict[str, Any]:
    """Retrieve a single held-out evaluation suite."""
    suite = get_independent_evaluator().get_suite(suite_id)
    if suite is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Held-out evaluation suite '{suite_id}' not found.",
        )
    return suite.model_dump(mode="json")


@router.post("/suites", status_code=status.HTTP_201_CREATED)
def register_suite(suite: HeldOutSuiteRegistration) -> dict[str, Any]:
    """Register a versioned held-out evaluation suite."""
    try:
        stored = get_independent_evaluator().register_suite(suite)
        return stored.model_dump(mode="json")
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def run_evaluation(request: IndependentEvaluationRequest) -> dict[str, Any]:
    """Run an independent evaluation for a (model_id, profile_id) against a held-out suite."""
    try:
        run = get_independent_evaluator().run_evaluation(request)
        return run.model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@router.get("/runs")
def list_runs(
    model_id: str | None = Query(default=None),
    profile_id: SpecialistProfileId | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List independent evaluation runs."""
    return [
        r.model_dump(mode="json")
        for r in get_independent_evaluator().list_runs(
            model_id=model_id,
            profile_id=profile_id,
        )
    ]


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    """Retrieve a single independent evaluation run."""
    run = get_independent_evaluator().get_run(run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Independent evaluation run '{run_id}' not found.",
        )
    return run.model_dump(mode="json")


@router.get("/compare/{profile_id}")
def compare_models(profile_id: SpecialistProfileId) -> list[dict[str, Any]]:
    """Compare independently evaluated models for a specialist profile."""
    return [
        entry.model_dump(mode="json")
        for entry in get_independent_evaluator().compare_models(profile_id)
    ]
