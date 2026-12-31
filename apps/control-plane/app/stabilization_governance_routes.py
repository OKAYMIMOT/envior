"""FastAPI Control Plane routes for PR 1.1 — Phase 1 Stabilization & Evidence Governance."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from workers.intelligence.stabilization_governance import (
    CapabilityTruthRecord,
    CICheckRecord,
    DefectRecord,
    PilotSandboxStatus,
    SchemaGovernanceRecord,
    StabilizationGovernanceService,
)

router = APIRouter(
    prefix="/api/v1/stabilization",
    tags=["stabilization-governance"],
)

_service = StabilizationGovernanceService(seed_defaults=True)


def get_stabilization_governance_service() -> StabilizationGovernanceService:
    return _service


def reset_stabilization_governance_service(
    *, seed_defaults: bool = True
) -> StabilizationGovernanceService:
    global _service
    _service = StabilizationGovernanceService(seed_defaults=seed_defaults)
    return _service


@router.get("/snapshot")
def get_stabilization_snapshot() -> dict[str, Any]:
    """Return the live Phase 1 stabilization snapshot and exit gate evaluation."""
    return _service.snapshot()


@router.get("/exit-gate")
def get_phase1_exit_gate() -> dict[str, Any]:
    """Return the deterministic Phase 1 exit readiness evaluation."""
    return _service.evaluate_phase1_exit().model_dump(mode="json")


@router.post("/ci-checks")
def record_ci_check(payload: CICheckRecord) -> dict[str, Any]:
    """Record a CI check result; silent skips on required suites are flagged as violations."""
    saved = _service.record_ci_check(payload)
    return {
        **saved.model_dump(mode="json"),
        "silent_skip_violation": saved.is_silent_skip_violation,
    }


@router.post("/capabilities")
def upsert_capability_truth(payload: CapabilityTruthRecord) -> dict[str, Any]:
    """Register or update a capability with evidence-backed truth status."""
    try:
        saved = _service.upsert_capability(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return saved.model_dump(mode="json")


@router.post("/defects")
def upsert_defect(payload: DefectRecord) -> dict[str, Any]:
    """Register or update an entry in the outstanding-defects register."""
    saved = _service.upsert_defect(payload)
    return saved.model_dump(mode="json")


@router.post("/schema-audit")
def upsert_schema_audit(payload: SchemaGovernanceRecord) -> dict[str, Any]:
    """Record a database schema governance and runtime-DDL audit entry."""
    saved = _service.upsert_schema_audit(payload)
    return {
        **saved.model_dump(mode="json"),
        "compliant": saved.is_compliant,
    }


@router.put("/pilot-sandbox")
def update_pilot_sandbox(payload: PilotSandboxStatus) -> dict[str, Any]:
    """Update fictional-data pilot sandbox verification state."""
    saved = _service.update_sandbox_status(payload)
    return {
        **saved.model_dump(mode="json"),
        "ready": saved.is_ready,
    }
