"""FastAPI Control Plane API routes for P6-01 UX Information Architecture & User Journeys."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.ux_information_architecture import (
    DisclosureLevel,
    NavigationGroup,
    TargetDestination,
)
from packages.foundry_ui.ux_information_architecture import (
    L3_VERIFIED_CAPABILITIES,
    UXInformationArchitectureRegistry,
)

router = APIRouter(
    prefix="/api/v1/ux/information-architecture",
    tags=["ux-information-architecture"],
)

_REGISTRY = UXInformationArchitectureRegistry()


def get_ux_ia_registry() -> UXInformationArchitectureRegistry:
    """Return the active in-process UXInformationArchitectureRegistry."""
    return _REGISTRY


def reset_ux_ia_registry() -> None:
    """Reset the in-process UXInformationArchitectureRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = UXInformationArchitectureRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P6-01 UX Information Architecture."""
    return L3_VERIFIED_CAPABILITIES


@router.get("")
def get_information_architecture() -> dict[str, Any]:
    """Return the complete P6-01 UX Information Architecture specification."""
    return get_ux_ia_registry().get_architecture().model_dump(mode="json")


@router.get("/audit")
def get_information_architecture_audit() -> dict[str, Any]:
    """Return the automated P6-01 IA acceptance audit report."""
    return get_ux_ia_registry().get_audit().model_dump(mode="json")


@router.get("/journeys")
def list_user_journeys() -> list[dict[str, Any]]:
    """List summary records of all 10 canonical ENVIOR user journeys."""
    journeys = get_ux_ia_registry().list_journeys()
    return [
        {
            "journey_id": j.journey_id.value,
            "title": j.title,
            "persona": j.persona,
            "objective": j.objective,
            "recommended_mode": j.recommended_mode.value,
            "entry_screen_id": j.entry_screen_id,
            "step_count": len(j.steps),
            "completion_outcome": j.completion_outcome,
        }
        for j in journeys
    ]


@router.get("/journeys/{journey_id}")
def get_user_journey(
    journey_id: str,
    disclosure: DisclosureLevel | None = Query(
        default=None,
        description="Optional progressive disclosure level (primary, secondary, expert).",
    ),
) -> dict[str, Any]:
    """Retrieve a specific user journey map, optionally filtered by progressive disclosure tier."""
    registry = get_ux_ia_registry()
    if disclosure is not None:
        projected = registry.get_progressive_journey(journey_id, level=disclosure)
        if projected is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User journey '{journey_id}' not found.",
            )
        return projected.model_dump(mode="json")

    journey = registry.get_journey(journey_id)
    if journey is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User journey '{journey_id}' not found.",
        )
    return journey.model_dump(mode="json")


@router.get("/screens")
def list_screens(
    nav_group: NavigationGroup | None = Query(
        default=None,
        description="Optional navigation group filter (home, build, discover, verify, operate).",
    ),
) -> list[dict[str, Any]]:
    """List canonical task-mapped screens, optionally filtered by navigation group."""
    screens = get_ux_ia_registry().list_screens(nav_group=nav_group)
    return [s.model_dump(mode="json") for s in screens]


@router.get("/screens/{screen_id}")
def get_screen(screen_id: str) -> dict[str, Any]:
    """Retrieve a canonical screen definition and its mapped user task and journeys."""
    screen = get_ux_ia_registry().get_screen(screen_id)
    if screen is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Screen '{screen_id}' not found.",
        )
    return screen.model_dump(mode="json")


@router.get("/consolidations")
def list_consolidation_rules() -> list[dict[str, Any]]:
    """List redundant navigation and duplicate status surfaces consolidated by P6-01."""
    return [r.model_dump(mode="json") for r in get_ux_ia_registry().list_consolidations()]


# ---------------------------------------------------------------------------
# UI-02 — Target Information Architecture & Route Map Endpoints
# ---------------------------------------------------------------------------


@router.get("/route-map")
def get_route_map() -> dict[str, Any]:
    """Return the complete UI-02 Information Architecture and Route Map with audit report."""
    return get_ux_ia_registry().get_route_map().model_dump(mode="json")


@router.get("/route-map/routes")
def list_route_map_entries(
    destination: TargetDestination | None = Query(
        default=None,
        description="Optional target destination filter (home, build, intelligence, observatory, evolution, utility).",
    ),
    surface_type: str | None = Query(
        default=None,
        pattern="^(dashboard_hash|server_ui)$",
        description="Optional surface type filter (dashboard_hash or server_ui).",
    ),
) -> list[dict[str, Any]]:
    """List UI-02 route map entries, optionally filtered by target destination or surface type."""
    routes = get_ux_ia_registry().list_routes(
        destination=destination,
        surface_type=surface_type,
    )
    return [r.model_dump(mode="json") for r in routes]


@router.get("/route-map/resolve")
def resolve_legacy_route(
    legacy_route: str = Query(
        ...,
        min_length=1,
        description="Legacy dashboard hash (e.g. '#/environments' or 'environments') or server /ui path.",
    ),
) -> dict[str, Any]:
    """Resolve a legacy route into its canonical UI-02 destination, breadcrumbs, and deep-link pattern."""
    entry = get_ux_ia_registry().resolve_legacy_route(legacy_route)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Legacy route '{legacy_route}' is not registered in the UI-02 route map.",
        )
    return entry.model_dump(mode="json")
