"""FastAPI Control Plane API routes for P5-01 Live-Source Adapter Framework."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from packages.common_models.live_source_adapters import (
    LiveSourceBatchRequest,
    LiveSourceFetchRequest,
    SourceClass,
    SourceExecutionMode,
    SourceFetchStatus,
)
from workers.intelligence.live_source_adapters import (
    L3_VERIFIED_CAPABILITIES,
    LiveSourceAdapterRegistry,
    MixedExecutionModeError,
)

router = APIRouter(
    prefix="/api/v1/discovery/live-sources",
    tags=["discovery-live-sources"],
)

_REGISTRY = LiveSourceAdapterRegistry()


def get_live_source_registry() -> LiveSourceAdapterRegistry:
    """Return the active in-process LiveSourceAdapterRegistry."""
    return _REGISTRY


def reset_live_source_registry(
    registry: LiveSourceAdapterRegistry | None = None,
) -> None:
    """Reset the in-process LiveSourceAdapterRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = registry or LiveSourceAdapterRegistry()


class URLValidateRequest(BaseModel):
    source_class: SourceClass
    url: str = Field(min_length=1, max_length=4000)


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P5-01."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/adapters")
def list_adapters() -> list[dict[str, Any]]:
    """List all registered live-source adapters and their policies."""
    return get_live_source_registry().list_adapters()


@router.post("/validate-url")
def validate_url(payload: URLValidateRequest) -> dict[str, Any]:
    """Validate and canonicalize a source URL for a specific source class."""
    result = get_live_source_registry().validate_url(payload.source_class, payload.url)
    return result.model_dump(mode="json")


@router.post("/fetch", status_code=status.HTTP_200_OK)
def fetch_source(payload: LiveSourceFetchRequest) -> dict[str, Any]:
    """Fetch a single source via its registered adapter."""
    try:
        outcome = get_live_source_registry().fetch(payload)
    except MixedExecutionModeError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "mixed_execution_mode", "message": str(exc)},
        ) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "adapter_not_found", "message": str(exc)},
        ) from exc
    return outcome.model_dump(mode="json")


@router.post("/fetch/batch", status_code=status.HTTP_200_OK)
def fetch_batch(payload: LiveSourceBatchRequest) -> dict[str, Any]:
    """Fetch a batch of sources while enforcing strict live/synthetic mode separation."""
    try:
        result = get_live_source_registry().fetch_batch(payload)
    except MixedExecutionModeError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "mixed_execution_mode", "message": str(exc)},
        ) from exc
    return result.model_dump(mode="json")


@router.get("/records")
def list_records(
    execution_mode: SourceExecutionMode = Query(default=SourceExecutionMode.LIVE),
    source_class: SourceClass | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List normalized source records strictly partitioned by execution_mode."""
    records = get_live_source_registry().list_records(
        execution_mode=execution_mode,
        source_class=source_class,
    )
    return [r.model_dump(mode="json") for r in records]


@router.get("/events")
def list_events(
    execution_mode: SourceExecutionMode | None = Query(default=None),
    status_filter: SourceFetchStatus | None = Query(default=None, alias="status"),
    source_class: SourceClass | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List recorded fetch outcomes including rate limits, errors, and unavailable sources."""
    outcomes = get_live_source_registry().list_outcomes(
        execution_mode=execution_mode,
        status=status_filter,
        source_class=source_class,
    )
    return [o.model_dump(mode="json") for o in outcomes]


@router.get("/diagnostics")
def get_diagnostics() -> dict[str, Any]:
    """Return aggregate diagnostics for live-source adapter operations."""
    return get_live_source_registry().diagnostics().model_dump(mode="json")
