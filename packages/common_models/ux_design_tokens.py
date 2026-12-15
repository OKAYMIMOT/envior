"""Pydantic v2 data contracts for UI-03 — Design Tokens & Shared Component Foundation."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class ThemeMode(StrEnum):
    """Supported ENVIOR visual themes."""

    DARK = "dark"
    LIGHT = "light"


class TokenCategory(StrEnum):
    """Semantic token categories mandated by UI/UX Master Spec Section 11.2."""

    SURFACE = "surface"
    TEXT = "text"
    BORDER = "border"
    ACCENT = "accent"
    SEMANTIC_STATUS = "semantic_status"
    EVIDENCE_STATUS = "evidence_status"
    FOCUS = "focus"
    SPACING = "spacing"
    TYPOGRAPHY = "typography"
    RADIUS = "radius"
    ELEVATION = "elevation"
    MOTION = "motion"
    LAYERING = "layering"


class StatusKind(StrEnum):
    """Canonical ENVIOR status language (UI/UX Master Spec Section 11.3)."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    SIMULATED = "simulated"
    STALE = "stale"
    IN_PROGRESS = "in_progress"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    BLOCKED = "blocked"
    FAILED = "failed"
    NOT_RUN = "not_run"
    UNKNOWN = "unknown"


class TokenEntry(BaseModel):
    """Single semantic design token with light/dark theme values."""

    css_var: str = Field(..., pattern=r"^--[a-z0-9-]+$")
    category: TokenCategory
    dark_value: str
    light_value: str
    usage: str


class StatusIndicatorSpec(BaseModel):
    """Accessible status indicator contract (never color-only)."""

    status: StatusKind
    label: str
    icon_name: str
    color_token: str
    soft_bg_token: str
    border_token: str
    aria_role: str = "status"
    description: str


class BreakpointSpec(BaseModel):
    """Responsive layout breakpoint contract (UI/UX Master Spec Section 11.4)."""

    name: str
    min_width_px: int
    max_width_px: int | None = None
    layout_behavior: str


class DesignSystemTokens(BaseModel):
    """Complete canonical ENVIOR UI-03 design token & status language specification."""

    version: str = "ui-03.v1"
    default_theme: ThemeMode = ThemeMode.DARK
    supported_themes: list[ThemeMode] = Field(
        default_factory=lambda: [ThemeMode.DARK, ThemeMode.LIGHT]
    )
    tokens: list[TokenEntry]
    statuses: list[StatusIndicatorSpec]
    breakpoints: list[BreakpointSpec]
    reduced_motion_supported: bool = True
    wcag_target: str = "WCAG 2.2 AA"


class DesignSystemAudit(BaseModel):
    """Automated UI-03 completeness and accessibility token audit."""

    passed: bool
    token_count: int
    status_count: int
    breakpoint_count: int
    missing_categories: list[str] = Field(default_factory=list)
    missing_statuses: list[str] = Field(default_factory=list)
    non_color_only_statuses: bool = True
    reduced_motion_supported: bool = True
    checks: dict[str, bool] = Field(default_factory=dict)
