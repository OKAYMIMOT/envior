"""Control-plane API routes for LM-15 End-to-End Acceptance and Performance Hardening."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from workers.intelligence.e2e_acceptance_hardening import (
    AcceptanceGateResult,
    AcceptanceRunReport,
    PerformanceHardeningMetrics,
    RecoveryCheckResult,
    SecurityCheckResult,
    get_acceptance_harness,
)

router = APIRouter(
    prefix="/api/v1/local-models/acceptance",
    tags=["local-models-acceptance"],
)


class AcceptanceRunRequest(BaseModel):
    """Payload to trigger a full 12-step LM-15 E2E acceptance workflow."""

    objective: str = Field(
        default="Implement and verify end-to-end specialist model acceptance hardening"
    )
    repository: str = Field(default="envior/control-plane")
    project_id: str = Field(default="proj-envior-self")
    hardware_budget_gb: float = Field(default=16.0, ge=2.0, le=512.0)
    max_resident_models: int = Field(default=2, ge=1, le=8)
    simulate_test_failure: bool = Field(default=False)
    simulate_runtime_restart: bool = Field(default=False)


class PerformanceHardeningRequest(BaseModel):
    """Payload to run the LM-15 performance hardening benchmark."""

    concurrent_tasks: int = Field(default=24, ge=4, le=500)
    max_resident_models: int = Field(default=2, ge=1, le=8)
    hardware_budget_gb: float = Field(default=16.0, ge=2.0, le=512.0)


class SecurityRecoveryResponse(BaseModel):
    """Combined security and fault-recovery verification result."""

    security: SecurityCheckResult
    recovery: RecoveryCheckResult
    all_passed: bool


class GatesSummaryResponse(BaseModel):
    """Latest Acceptance Gates A-K evaluation summary."""

    run_id: str
    all_gates_passed: bool
    gates: list[AcceptanceGateResult]


SecurityRecoveryResponse.model_rebuild()
GatesSummaryResponse.model_rebuild()


@router.post("/run", response_model=AcceptanceRunReport)
def run_acceptance_workflow(payload: AcceptanceRunRequest) -> AcceptanceRunReport:
    """Execute the full 12-step E2E acceptance workflow and evaluate Gates A-K."""
    harness = get_acceptance_harness()
    return harness.run_full_workflow(
        objective=payload.objective,
        repository=payload.repository,
        project_id=payload.project_id,
        hardware_budget_gb=payload.hardware_budget_gb,
        max_resident_models=payload.max_resident_models,
        simulate_test_failure=payload.simulate_test_failure,
        simulate_runtime_restart=payload.simulate_runtime_restart,
    )


@router.get("/reports", response_model=list[AcceptanceRunReport])
def list_acceptance_reports() -> list[AcceptanceRunReport]:
    """List recorded LM-15 acceptance run reports, newest first."""
    return get_acceptance_harness().list_reports()


@router.get("/reports/{run_id}", response_model=AcceptanceRunReport)
def get_acceptance_report(run_id: str) -> AcceptanceRunReport:
    """Fetch a specific LM-15 acceptance run report by run_id."""
    report = get_acceptance_harness().get_report(run_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Acceptance report '{run_id}' not found.")
    return report


@router.get("/gates", response_model=GatesSummaryResponse)
def get_acceptance_gates() -> GatesSummaryResponse:
    """Return Acceptance Gates A-K from the latest run (or execute a baseline run)."""
    harness = get_acceptance_harness()
    reports = harness.list_reports()
    latest = reports[0] if reports else harness.run_full_workflow()
    return GatesSummaryResponse(
        run_id=latest.run_id,
        all_gates_passed=latest.all_gates_passed,
        gates=latest.gates,
    )


@router.post("/performance-hardening", response_model=PerformanceHardeningMetrics)
def run_performance_hardening(
    payload: PerformanceHardeningRequest,
) -> PerformanceHardeningMetrics:
    """Run concurrency, session-sharing, and memory-headroom hardening benchmark."""
    return get_acceptance_harness().run_performance_hardening(
        concurrent_tasks=payload.concurrent_tasks,
        max_resident_models=payload.max_resident_models,
        hardware_budget_gb=payload.hardware_budget_gb,
    )


@router.post("/security-recovery", response_model=SecurityRecoveryResponse)
def run_security_and_recovery() -> SecurityRecoveryResponse:
    """Run tool-permission, secret-redaction, and runtime-restart recovery checks."""
    harness = get_acceptance_harness()
    security = harness.run_security_checks()
    recovery = harness.run_recovery_checks()
    return SecurityRecoveryResponse(
        security=security,
        recovery=recovery,
        all_passed=security.all_passed and recovery.all_passed,
    )
