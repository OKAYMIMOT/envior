"""PR 1.9 — Preserve before replacing FastAPI routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.preserve_before_replacing_engine import preserve_before_replacing_engine

router = APIRouter(
    prefix="/api/v1/preservation",
    tags=["preserve-before-replacing"],
)


class EvaluateProposalRequest(BaseModel):
    proposal_title: str = Field(..., min_length=1)
    files_modified: int = Field(default=1, ge=0)
    files_deleted: int = Field(default=0, ge=0)
    total_module_files: int = Field(default=10, ge=1)
    removed_endpoints: list[str] = Field(default_factory=list)
    removed_features: list[str] = Field(default_factory=list)
    db_operations: list[str] = Field(default_factory=list)
    has_compatibility_layer: bool = False
    has_planned_migration: bool = False


class RegisterCompatibilityLayerRequest(BaseModel):
    name: str = Field(..., min_length=1)
    legacy_contract: str = Field(..., min_length=1)
    target_contract: str = Field(..., min_length=1)
    migration_id: str | None = None
    sunset_policy: str = "Retire after verified zero legacy traffic"


class RetireCompatibilityLayerRequest(BaseModel):
    migration_verified: bool = False


@router.get("/summary")
def get_preservation_summary() -> dict[str, Any]:
    return preserve_before_replacing_engine.summary()


@router.post("/evaluate")
def evaluate_preservation_proposal(
    payload: EvaluateProposalRequest,
) -> dict[str, Any]:
    return preserve_before_replacing_engine.evaluate_proposal(
        proposal_title=payload.proposal_title,
        files_modified=payload.files_modified,
        files_deleted=payload.files_deleted,
        total_module_files=payload.total_module_files,
        removed_endpoints=payload.removed_endpoints,
        removed_features=payload.removed_features,
        db_operations=payload.db_operations,
        has_compatibility_layer=payload.has_compatibility_layer,
        has_planned_migration=payload.has_planned_migration,
    )


@router.get("/evaluations")
def list_preservation_evaluations(limit: int = 50) -> dict[str, Any]:
    return {
        "evaluations": preserve_before_replacing_engine.list_evaluations(limit=limit)
    }


@router.get("/compatibility-layers")
def list_compatibility_layers() -> dict[str, Any]:
    return {
        "compatibility_layers": preserve_before_replacing_engine.list_compatibility_layers()
    }


@router.post("/compatibility-layers")
def register_compatibility_layer(
    payload: RegisterCompatibilityLayerRequest,
) -> dict[str, Any]:
    return preserve_before_replacing_engine.register_compatibility_layer(
        name=payload.name,
        legacy_contract=payload.legacy_contract,
        target_contract=payload.target_contract,
        migration_id=payload.migration_id,
        sunset_policy=payload.sunset_policy,
    )


@router.post("/compatibility-layers/{layer_id}/retire")
def retire_compatibility_layer(
    layer_id: str,
    payload: RetireCompatibilityLayerRequest,
) -> dict[str, Any]:
    try:
        return preserve_before_replacing_engine.retire_compatibility_layer(
            layer_id,
            migration_verified=payload.migration_verified,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
