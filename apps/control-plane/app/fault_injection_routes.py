"""FastAPI Control Plane API routes for P4-05 Reliability & Fault Injection."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.common_models.fault_injection import (
    ALL_FAULT_SCENARIOS,
    FaultInjectionPlan,
)
from workers.testing.fault_injection import (
    L3_VERIFIED_CAPABILITIES,
    FaultInjectionRegistry,
    IsolationGuardError,
    to_independent_gate_evidence,
)

router = APIRouter(
    prefix="/api/v1/testing/fault-injection",
    tags=["fault-injection-reliability"],
)

_REGISTRY = FaultInjectionRegistry()


def get_fault_injection_registry() -> FaultInjectionRegistry:
    """Return the active in-process FaultInjectionRegistry."""
    return _REGISTRY


def reset_fault_injection_registry() -> None:
    """Reset the in-process FaultInjectionRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = FaultInjectionRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P4-05 fault injection."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/scenarios")
def list_fault_scenarios() -> list[str]:
    """List all supported P4-05 fault-injection scenarios."""
    return [s.value for s in ALL_FAULT_SCENARIOS]


@router.post("/run", status_code=status.HTTP_201_CREATED)
def run_fault_injection(plan: FaultInjectionPlan) -> dict[str, Any]:
    """Execute P4-05 fault-injection and recovery tests in an isolated environment."""
    try:
        report = get_fault_injection_registry().run_and_record(plan)
    except IsolationGuardError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "isolation_guard_violation",
                "message": str(exc),
            },
        ) from exc
    return report.model_dump(mode="json")


@router.get("/reports")
def list_fault_injection_reports() -> list[dict[str, Any]]:
    """List summary records of all executed fault-injection runs."""
    return [
        {
            "report_id": r.report_id,
            "project_slug": r.project_slug,
            "build_revision": r.build_revision,
            "passed": r.passed,
            "scenarios_executed": r.scenarios_executed,
            "scenarios_passed": r.scenarios_passed,
            "scenarios_failed": r.scenarios_failed,
            "total_recovery_time_ms": r.total_recovery_time_ms,
            "silent_data_loss_count": r.silent_data_loss_count,
            "executed_at": r.executed_at,
        }
        for r in get_fault_injection_registry().list_all()
    ]


@router.get("/reports/{report_id}")
def get_fault_injection_report(report_id: str) -> dict[str, Any]:
    """Retrieve a full fault-injection report by ID."""
    report = get_fault_injection_registry().get(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Fault-injection report '{report_id}' not found.",
        )
    return report.model_dump(mode="json")


@router.get("/reports/{report_id}/gate-evidence")
def get_fault_injection_gate_evidence(report_id: str) -> dict[str, Any]:
    """Return independent verifier GateEvidence for a recorded fault-injection report."""
    report = get_fault_injection_registry().get(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Fault-injection report '{report_id}' not found.",
        )
    evidence_map = to_independent_gate_evidence(report)
    return {gate: ev.model_dump(mode="json") for gate, ev in evidence_map.items()}
