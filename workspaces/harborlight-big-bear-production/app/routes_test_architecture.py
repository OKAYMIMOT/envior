"""API routes for PR 1.29 (PR 02): Test architecture and regression suite."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.test_architecture import (
    generate_deterministic_pantry_seed,
    test_architecture_registry,
)

router = APIRouter(prefix="/api/v1/test-architecture", tags=["test-architecture"])


class RegressionCreateRequest(BaseModel):
    id: str = Field(..., min_length=3, max_length=64)
    kind: str = Field(..., pattern="^(capability|defect)$")
    title: str = Field(..., min_length=5, max_length=200)
    test_node: str = Field(..., min_length=5, max_length=240)
    layer: str = Field(..., min_length=2, max_length=32)
    verified: bool = True


@router.get("/layers")
def list_test_layers() -> dict[str, Any]:
    layers = test_architecture_registry.list_layers()
    return {
        "layer_count": len(layers),
        "postgres_required_layers": [item["layer"] for item in layers if item["requires_postgres"]],
        "layers": layers,
    }


@router.get("/seed")
def get_deterministic_seed(seed: int = Query(default=42, ge=1, le=1000000)) -> dict[str, Any]:
    return generate_deterministic_pantry_seed(seed=seed)


@router.get("/regressions")
def list_regressions(kind: str | None = Query(default=None)) -> dict[str, Any]:
    if kind is not None and kind not in {"capability", "defect"}:
        raise HTTPException(status_code=400, detail="kind must be 'capability' or 'defect'")
    items = test_architecture_registry.list_regressions(kind=kind)
    return {
        "count": len(items),
        "regressions": items,
    }


@router.post("/regressions", status_code=201)
def create_regression(payload: RegressionCreateRequest) -> dict[str, Any]:
    try:
        return test_architecture_registry.register_regression(
            entry_id=payload.id,
            kind=payload.kind,
            title=payload.title,
            test_node=payload.test_node,
            layer=payload.layer,
            verified=payload.verified,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/evidence")
def get_workflow_evidence() -> dict[str, Any]:
    return test_architecture_registry.evidence_summary()
