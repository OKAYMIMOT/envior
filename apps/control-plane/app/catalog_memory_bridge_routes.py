"""FastAPI API routes for the Catalog-to-Memory Learning Bridge (P2-08)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.catalog_memory_bridge import (
    CapabilityOutcomeStatus,
    CapabilityUseOutcome,
    ProjectContext,
)
from workers.intelligence.catalog_memory_bridge import CatalogMemoryBridge

router = APIRouter(
    prefix="/api/v1/catalog-memory-bridge",
    tags=["catalog-memory-bridge"],
)

_BRIDGE = CatalogMemoryBridge()


def get_catalog_memory_bridge() -> CatalogMemoryBridge:
    """Return the active in-process CatalogMemoryBridge instance."""
    return _BRIDGE


def reset_catalog_memory_bridge() -> None:
    """Reset the in-process CatalogMemoryBridge instance (used in tests)."""
    global _BRIDGE
    _BRIDGE = CatalogMemoryBridge()


class ContextualRecommendationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_ids: list[str] = Field(min_length=1)
    project_context: ProjectContext


ContextualRecommendationRequest.model_rebuild()


class CapabilityRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_id: str = Field(min_length=1, max_length=128)
    base_confidence: float = Field(default=0.5, ge=0.0, le=1.0)


@router.post("/capabilities/register", status_code=status.HTTP_200_OK)
def register_capability_baseline(payload: CapabilityRegistrationRequest) -> dict[str, Any]:
    bridge = get_catalog_memory_bridge()
    bridge.register_capability(payload.capability_id, base_confidence=payload.base_confidence)
    return bridge.get_confidence_snapshot(payload.capability_id).model_dump(mode="json")


@router.post("/outcomes", status_code=status.HTTP_201_CREATED)
def record_capability_outcome(outcome: CapabilityUseOutcome) -> dict[str, Any]:
    snapshot = get_catalog_memory_bridge().record_outcome(outcome)
    return snapshot.model_dump(mode="json")


@router.get("/outcomes")
def list_capability_outcomes(
    capability_id: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    outcome_status: CapabilityOutcomeStatus | None = Query(default=None, alias="status"),
) -> list[dict[str, Any]]:
    outcomes = get_catalog_memory_bridge().list_outcomes(
        capability_id=capability_id,
        project_id=project_id,
        status=outcome_status,
    )
    return [o.model_dump(mode="json") for o in outcomes]


@router.get("/capabilities/{capability_id}/confidence")
def get_capability_confidence(capability_id: str) -> dict[str, Any]:
    snapshot = get_catalog_memory_bridge().get_confidence_snapshot(capability_id)
    return snapshot.model_dump(mode="json")


@router.get("/capabilities/{capability_id}/history")
def get_capability_confidence_history(capability_id: str) -> list[dict[str, Any]]:
    history = get_catalog_memory_bridge().get_score_history(capability_id)
    return [s.model_dump(mode="json") for s in history]


@router.get("/capabilities/{capability_id}/incompatibilities")
def get_capability_incompatibilities(capability_id: str) -> list[dict[str, Any]]:
    incompats = get_catalog_memory_bridge().detect_incompatibilities(capability_id)
    return [i.model_dump(mode="json") for i in incompats]


@router.post("/recommendations")
def recommend_capabilities_for_context(
    payload: ContextualRecommendationRequest,
) -> list[dict[str, Any]]:
    recs = get_catalog_memory_bridge().recommend_for_context(
        payload.capability_ids,
        payload.project_context,
    )
    return [r.model_dump(mode="json") for r in recs]
