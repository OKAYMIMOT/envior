"""Control-Plane API routes for Phase 7 — Production Certification (PR 1.7)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from packages.production_certification import get_production_certification_engine

router = APIRouter(
    prefix="/api/v1/production-certification",
    tags=["production-certification"],
)


class IntegrationRunRequest(BaseModel):
    org_id: str = Field(default="org-harborlight-pilot", min_length=1)
    include_failure_scenarios: bool = True


class PerformanceRunRequest(BaseModel):
    custom_targets: dict[str, float] | None = None


class RemediateFindingRequest(BaseModel):
    remediation_notes: str = Field(..., min_length=3)
    retest_passed: bool = True
    verified_by: str = Field(default="security-auditor", min_length=1)


class VerifyDeploymentControlRequest(BaseModel):
    evidence: str = Field(..., min_length=3)
    verified_by: str = Field(default="ops-lead", min_length=1)


class SignoffRequest(BaseModel):
    role: str = Field(..., min_length=1)
    approver: str = Field(..., min_length=1)
    notes: str = Field(default="Approved with verified Phase 7 evidence.")
    authorized_data_classes: list[str] | None = None
    authorized_workflows: list[str] | None = None


@router.get("/summary")
def get_certification_summary() -> dict[str, Any]:
    """Return full Phase 7 production certification status and evidence register."""
    return get_production_certification_engine().get_certification_summary()


@router.post("/integration/run")
def run_integration_suite(payload: IntegrationRunRequest) -> dict[str, Any]:
    """Execute PR 35 full-system integration & rollback test suite."""
    return get_production_certification_engine().run_integration_suite(
        org_id=payload.org_id,
        include_failure_scenarios=payload.include_failure_scenarios,
    )


@router.post("/performance/run")
def run_performance_validation(payload: PerformanceRunRequest) -> dict[str, Any]:
    """Execute PR 36 performance and scale validation benchmarks."""
    return get_production_certification_engine().run_performance_validation(
        custom_targets=payload.custom_targets,
    )


@router.get("/security")
def get_security_assessment() -> dict[str, Any]:
    """Return PR 37 independent security & privacy assessment status."""
    return get_production_certification_engine().get_security_assessment()


@router.post("/security/{finding_id}/remediate")
def remediate_security_finding(
    finding_id: str,
    payload: RemediateFindingRequest,
) -> dict[str, Any]:
    """Record remediation and retest evidence for a security/privacy finding."""
    try:
        return get_production_certification_engine().remediate_finding(
            finding_id=finding_id,
            remediation_notes=payload.remediation_notes,
            retest_passed=payload.retest_passed,
            verified_by=payload.verified_by,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/deployment")
def get_deployment_readiness() -> dict[str, Any]:
    """Return PR 38 production deployment & recovery readiness checklist."""
    return get_production_certification_engine().get_deployment_readiness()


@router.post("/deployment/{control_id}/verify")
def verify_deployment_control(
    control_id: str,
    payload: VerifyDeploymentControlRequest,
) -> dict[str, Any]:
    """Verify a production deployment, backup, restore, or rollback control."""
    try:
        return get_production_certification_engine().verify_deployment_control(
            control_id=control_id,
            evidence=payload.evidence,
            verified_by=payload.verified_by,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/signoffs")
def record_operational_signoff(payload: SignoffRequest) -> dict[str, Any]:
    """Record PR 39 accountable human sign-off for production authorization."""
    try:
        return get_production_certification_engine().record_signoff(
            role=payload.role,
            approver=payload.approver,
            notes=payload.notes,
            authorized_data_classes=payload.authorized_data_classes,
            authorized_workflows=payload.authorized_workflows,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
