"""FastAPI Control Plane API routes for P4-04 Performance and Resource Verification."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.performance_verification import (
    DatabaseQueryRecord,
    FrontendMetricsSample,
    PerformanceVerificationPlan,
)
from workers.testing.performance_verifier import (
    L3_VERIFIED_CAPABILITIES,
    PerformancePlanValidationError,
    PerformanceVerificationRegistry,
    to_independent_gate_evidence,
)

router = APIRouter(
    prefix="/api/v1/testing/performance",
    tags=["performance-verification"],
)

_REGISTRY = PerformanceVerificationRegistry()


def get_performance_verification_registry() -> PerformanceVerificationRegistry:
    """Return the active in-process PerformanceVerificationRegistry."""
    return _REGISTRY


def reset_performance_verification_registry() -> None:
    """Reset the in-process PerformanceVerificationRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = PerformanceVerificationRegistry()


class PerformanceEvaluationRequest(BaseModel):
    """Payload to execute and record a P4-04 performance verification evaluation."""

    model_config = ConfigDict(extra="forbid")

    plan: PerformanceVerificationPlan
    load_iterations: int = Field(default=20, ge=1, le=500)
    load_concurrency: int = Field(default=2, ge=1, le=32)
    db_records: list[DatabaseQueryRecord] | None = None
    frontend_samples: list[FrontendMetricsSample] | None = None


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P4-04 performance verification."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/validate-plan", status_code=status.HTTP_200_OK)
def validate_performance_verification_plan(
    plan: PerformanceVerificationPlan,
) -> dict[str, Any]:
    """Validate a P4-04 performance verification plan."""
    result = get_performance_verification_registry().validate(plan)
    return result.model_dump(mode="json")


@router.post("/evaluate", status_code=status.HTTP_201_CREATED)
def evaluate_performance_verification(
    req: PerformanceEvaluationRequest,
) -> dict[str, Any]:
    """Run a deterministic workload + resource verification and evaluate submitted telemetry."""
    payload_bytes = min(req.plan.assumptions.payload_size_bytes, 65536)

    def _baseline_workload() -> int:
        buf = b"x" * payload_bytes
        return len(buf)

    try:
        report = get_performance_verification_registry().run_and_record(
            plan=req.plan,
            workloads={req.plan.assumptions.workload_type.value: _baseline_workload},
            load_iterations=req.load_iterations,
            load_concurrency=req.load_concurrency,
            resource_operation=_baseline_workload,
            resource_iterations=min(req.load_iterations, 50),
            db_records=req.db_records,
            frontend_samples=req.frontend_samples,
            concurrency_operation=_baseline_workload
            if req.plan.concurrency_budget is not None
            else None,
            concurrency_requests_per_level=min(req.load_iterations, 50),
        )
    except PerformancePlanValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error": "performance_verification_plan_invalid",
                "message": str(exc),
                "validation": exc.validation.model_dump(mode="json"),
            },
        ) from exc
    return report.model_dump(mode="json")


@router.get("/reports")
def list_performance_verification_reports() -> list[dict[str, Any]]:
    """List summary records of all recorded P4-04 verification runs."""
    return [
        {
            "report_id": r.report_id,
            "project_slug": r.project_slug,
            "commit_sha": r.commit_sha,
            "build_id": r.build_id,
            "reproducibility_fingerprint": r.reproducibility_fingerprint,
            "passed": r.passed,
            "failed_gates": r.failed_gates,
            "violation_count": len(r.violations),
            "executed_at": r.executed_at,
        }
        for r in get_performance_verification_registry().list_all()
    ]


@router.get("/reports/{report_id}")
def get_performance_verification_report(report_id: str) -> dict[str, Any]:
    """Retrieve a full P4-04 performance verification report by ID."""
    report = get_performance_verification_registry().get(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Performance verification report '{report_id}' not found.",
        )
    return report.model_dump(mode="json")


@router.get("/reports/{report_id}/gate-evidence")
def get_performance_verification_gate_evidence(report_id: str) -> dict[str, Any]:
    """Export a P4-04 report as IndependentProductVerifier gate evidence."""
    report = get_performance_verification_registry().get(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Performance verification report '{report_id}' not found.",
        )
    gates = to_independent_gate_evidence(report)
    return {k: v.model_dump(mode="json") for k, v in gates.items()}
