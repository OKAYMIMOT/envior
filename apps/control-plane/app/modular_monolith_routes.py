"""PR 1.12 — Modular Monolith First FastAPI routes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.modular_monolith_engine import get_modular_monolith_engine

router = APIRouter(prefix="/api/v1/modular-monolith", tags=["modular-monolith"])


class AuditRequest(BaseModel):
    target_path: str | None = Field(
        default=None,
        description="Optional directory path to audit. Defaults to apps/control-plane/app.",
    )


class SplitEvaluationRequest(BaseModel):
    service_name: str = Field(..., min_length=1, description="Proposed service or module name")
    independent_scaling_required: bool = False
    hard_security_isolation_required: bool = False
    different_runtime_required: bool = False
    independent_team_release_cadence: bool = False
    shared_database_tables: bool = True
    stable_contract_defined: bool = False


@router.get("/overview")
def get_modular_monolith_overview() -> dict[str, Any]:
    """Return the Modular Monolith First policy, registered modules, and latest audit summary."""
    engine = get_modular_monolith_engine()
    return engine.get_overview()


@router.get("/modules")
def list_internal_modules() -> dict[str, Any]:
    """List all registered internal modules, their boundaries, and stable public interfaces."""
    engine = get_modular_monolith_engine()
    return {
        "modules": [m.to_dict() for m in engine.modules],
        "count": len(engine.modules),
    }


@router.post("/audit")
def run_modular_monolith_audit(payload: AuditRequest | None = None) -> dict[str, Any]:
    """Run a live Modular Monolith First boundary and coupling audit."""
    engine = get_modular_monolith_engine()
    if payload and payload.target_path:
        target = Path(payload.target_path)
    else:
        target = Path(__file__).resolve().parent
    report = engine.audit_directory(target)
    return report.to_dict()


@router.post("/check-split")
def evaluate_service_split(payload: SplitEvaluationRequest) -> dict[str, Any]:
    """Evaluate whether a proposed microservice split is justified or should remain in the monolith."""
    engine = get_modular_monolith_engine()
    result = engine.evaluate_microservice_split(
        service_name=payload.service_name,
        independent_scaling_required=payload.independent_scaling_required,
        hard_security_isolation_required=payload.hard_security_isolation_required,
        different_runtime_required=payload.different_runtime_required,
        independent_team_release_cadence=payload.independent_team_release_cadence,
        shared_database_tables=payload.shared_database_tables,
        stable_contract_defined=payload.stable_contract_defined,
    )
    return result.to_dict()
