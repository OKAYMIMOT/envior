"""FastAPI Control Plane API routes for P7-03 Context Engineering & Retrieval Packs."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.common_models.context_pack import (
    L3_VERIFIED_CAPABILITIES,
    ContextBenchmarkRequest,
    ContextPackRequest,
)
from workers.intelligence.context_pack_builder import (
    ContextPackBuilder,
    ContextPackRegistry,
)

router = APIRouter(
    prefix="/api/v1/context-packs",
    tags=["context-packs"],
)

_REGISTRY = ContextPackRegistry()


def get_context_pack_registry() -> ContextPackRegistry:
    """Return the active in-process ContextPackRegistry."""
    return _REGISTRY


def reset_context_pack_registry() -> None:
    """Reset the in-process ContextPackRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = ContextPackRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P7-03."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/build", status_code=status.HTTP_201_CREATED)
def build_context_pack(request: ContextPackRequest) -> dict[str, Any]:
    """Build a task-specific, provenance-backed, budget-enforced context pack."""
    pack = get_context_pack_registry().build_and_store(request)
    return pack.model_dump(mode="json")


@router.get("")
def list_context_packs() -> list[dict[str, Any]]:
    """List all built context packs."""
    return get_context_pack_registry().list_packs()


@router.get("/{pack_id}")
def get_context_pack(pack_id: str) -> dict[str, Any]:
    """Retrieve a built context pack by ID."""
    pack = get_context_pack_registry().get_pack(pack_id)
    if pack is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Context pack '{pack_id}' not found.",
        )
    return pack.model_dump(mode="json")


@router.get("/{pack_id}/inspect")
def inspect_context_pack(pack_id: str) -> dict[str, Any]:
    """Inspect provenance, inclusion/exclusion reasons, and token breakdown for a pack."""
    pack = get_context_pack_registry().get_pack(pack_id)
    if pack is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Context pack '{pack_id}' not found.",
        )
    return {
        "inspection": pack.inspection.model_dump(mode="json"),
        "rendered_prompt": ContextPackBuilder.render_for_agent(pack),
    }


@router.post("/benchmark", status_code=status.HTTP_201_CREATED)
def benchmark_context_pack(request: ContextBenchmarkRequest) -> dict[str, Any]:
    """Benchmark a P7-03 retrieval pack against the full-context baseline."""
    comparison = get_context_pack_registry().benchmark_and_store(request)
    return comparison.model_dump(mode="json")
