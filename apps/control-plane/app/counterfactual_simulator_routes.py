"""FastAPI Control Plane API routes for P10-02 Counterfactual Architecture & Failure Simulator."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.common_models.counterfactual_simulator import (
    ALL_COUNTERFACTUAL_SCENARIOS,
    ArchitectureComparisonRequest,
    CounterfactualSimulationRequest,
    FaultValidationRequest,
)
from workers.simulation.counterfactual_simulator import (
    COUNTERFACTUAL_L3_CAPABILITIES,
    CounterfactualSimulationRegistry,
)
from workers.testing.fault_injection import IsolationGuardError

router = APIRouter(
    prefix="/api/v1/simulation/counterfactual",
    tags=["counterfactual-simulator"],
)

_REGISTRY = CounterfactualSimulationRegistry()


def get_counterfactual_registry() -> CounterfactualSimulationRegistry:
    """Return the active in-process CounterfactualSimulationRegistry."""
    return _REGISTRY


def reset_counterfactual_registry() -> None:
    """Reset the in-process CounterfactualSimulationRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = CounterfactualSimulationRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P10-02 counterfactual simulator."""
    return COUNTERFACTUAL_L3_CAPABILITIES


@router.get("/scenarios")
def list_counterfactual_scenarios() -> list[str]:
    """List all supported P10-02 counterfactual scenario types."""
    return [s.value for s in ALL_COUNTERFACTUAL_SCENARIOS]


@router.post("/run", status_code=status.HTTP_201_CREATED)
def run_counterfactual_simulation(
    payload: CounterfactualSimulationRequest,
) -> dict[str, Any]:
    """Run counterfactual architecture scenarios and optional controlled fault-test validation."""
    try:
        report = get_counterfactual_registry().run_and_record(payload)
    except IsolationGuardError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "isolation_guard_violation",
                "message": str(exc),
            },
        ) from exc
    return report.model_dump(mode="json")


@router.post("/reports/{report_id}/validate")
def validate_counterfactual_report(
    report_id: str,
    payload: FaultValidationRequest,
) -> dict[str, Any]:
    """Validate an existing counterfactual simulation report against controlled P4-05 fault tests."""
    try:
        updated = get_counterfactual_registry().validate_report(
            report_id=report_id,
            isolation=payload.isolation,
            retry_policy=payload.retry_policy,
        )
    except IsolationGuardError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "isolation_guard_violation",
                "message": str(exc),
            },
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Counterfactual simulation report '{report_id}' not found.",
        )
    return updated.model_dump(mode="json")


@router.post("/compare", status_code=status.HTTP_201_CREATED)
def compare_candidate_architectures(
    payload: ArchitectureComparisonRequest,
) -> dict[str, Any]:
    """Compare two or more candidate architectures under identical counterfactual scenarios."""
    result = get_counterfactual_registry().compare_and_record(payload)
    return result.model_dump(mode="json")


@router.get("/reports")
def list_counterfactual_reports() -> list[dict[str, Any]]:
    """List summary records of all executed counterfactual simulation runs."""
    return [
        {
            "report_id": r.report_id,
            "project_slug": r.project_slug,
            "architecture_id": r.architecture_id,
            "architecture_name": r.architecture_name,
            "scenario_count": len(r.scenarios),
            "actual_simulation_count": r.actual_simulation_count,
            "model_reasoning_count": r.model_reasoning_count,
            "controlled_fault_test_count": r.controlled_fault_test_count,
            "validation_accuracy_pct": r.validation_accuracy_pct,
            "overall_resilience_score": r.overall_resilience_score,
            "created_at": r.created_at.isoformat(),
        }
        for r in get_counterfactual_registry().list_all()
    ]


@router.get("/reports/{report_id}")
def get_counterfactual_report(report_id: str) -> dict[str, Any]:
    """Retrieve a full counterfactual simulation report by ID."""
    report = get_counterfactual_registry().get(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Counterfactual simulation report '{report_id}' not found.",
        )
    return report.model_dump(mode="json")
