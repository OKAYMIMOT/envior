"""FastAPI Control Plane API routes for UI-03 — Design Tokens & Shared Component Foundation."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import PlainTextResponse

from packages.common_models.ux_design_tokens import (
    StatusKind,
    ThemeMode,
    TokenCategory,
)
from packages.foundry_ui.ux_design_tokens import (
    L3_VERIFIED_CAPABILITIES,
    UXDesignTokenRegistry,
)

router = APIRouter(
    prefix="/api/v1/ux/design-tokens",
    tags=["ux-design-tokens"],
)

_REGISTRY = UXDesignTokenRegistry()


def get_ux_design_token_registry() -> UXDesignTokenRegistry:
    """Return the active in-process UXDesignTokenRegistry."""
    return _REGISTRY


def reset_ux_design_token_registry() -> None:
    """Reset the in-process UXDesignTokenRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = UXDesignTokenRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-03 Design Tokens."""
    return L3_VERIFIED_CAPABILITIES


@router.get("")
def get_design_tokens(
    category: TokenCategory | None = Query(
        default=None,
        description="Optional semantic token category filter.",
    ),
) -> dict[str, Any]:
    """Return the canonical ENVIOR UI-03 design system tokens and metadata."""
    registry = get_ux_design_token_registry()
    if category is not None:
        return {
            "category": category.value,
            "tokens": [t.model_dump(mode="json") for t in registry.list_tokens(category)],
        }
    return registry.get_design_system().model_dump(mode="json")


@router.get("/css", response_class=PlainTextResponse)
def get_design_tokens_css(
    theme: ThemeMode | None = Query(
        default=None,
        description="Optional theme filter (dark or light).",
    ),
) -> PlainTextResponse:
    """Emit canonical CSS custom properties for light, dark, or both themes."""
    css = get_ux_design_token_registry().to_css(theme=theme)
    return PlainTextResponse(content=css, media_type="text/css")


@router.get("/statuses")
def list_canonical_statuses() -> list[dict[str, Any]]:
    """List all 10 canonical non-color-only ENVIOR status indicators."""
    return [s.model_dump(mode="json") for s in get_ux_design_token_registry().list_statuses()]


@router.get("/statuses/{status_kind}")
def get_canonical_status(status_kind: StatusKind) -> dict[str, Any]:
    """Retrieve a single canonical status indicator contract."""
    item = get_ux_design_token_registry().get_status(status_kind)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Status '{status_kind}' not found.",
        )
    return item.model_dump(mode="json")


@router.get("/audit")
def get_design_tokens_audit() -> dict[str, Any]:
    """Return the automated UI-03 design token & status language audit report."""
    return get_ux_design_token_registry().get_audit().model_dump(mode="json")
