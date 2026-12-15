"""UI-03 — Canonical Design Tokens & Shared Component Foundation Registry.

Provides the single authoritative source of truth for ENVIOR's semantic design
tokens, status language, responsive breakpoints, CSS variable emission, and
automated UI-03 completeness checks (UI/UX Master Specification Sections 11-12).
"""

from __future__ import annotations

from packages.common_models.ux_design_tokens import (
    BreakpointSpec,
    DesignSystemAudit,
    DesignSystemTokens,
    StatusIndicatorSpec,
    StatusKind,
    ThemeMode,
    TokenCategory,
    TokenEntry,
)

# L3-verified ENVIOR capabilities reused by UI-03 (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime blueprint for serving dashboard & design token assets",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Pydantic v2 structured contracts for tokens, status indicators, and audit gates",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem exposing /api/v1/ux/design-tokens",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification & alert container blueprint styled with canonical status tokens",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent execution state schemas mapped to canonical status language",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Intelligence catalog & capability metadata mapped to provenance tokens",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flag & progressive theme rollout blueprint",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Billing & budget warning/exceeded state alignment with semantic status tokens",
    },
}


def _build_tokens() -> list[TokenEntry]:
    return [
        # Surface levels
        TokenEntry(
            css_var="--bg-canvas",
            category=TokenCategory.SURFACE,
            dark_value="#0b0c0e",
            light_value="#f4f4f5",
            usage="Primary page canvas background",
        ),
        TokenEntry(
            css_var="--bg-sidebar",
            category=TokenCategory.SURFACE,
            dark_value="#101215",
            light_value="#ffffff",
            usage="Left navigation rail and topbar surface",
        ),
        TokenEntry(
            css_var="--bg-surface",
            category=TokenCategory.SURFACE,
            dark_value="#14161a",
            light_value="#ffffff",
            usage="Cards, tables, inspectors, and panels",
        ),
        TokenEntry(
            css_var="--bg-surface-hover",
            category=TokenCategory.SURFACE,
            dark_value="#1c1f24",
            light_value="#f4f4f5",
            usage="Interactive row, card, and button hover state",
        ),
        TokenEntry(
            css_var="--bg-elevated",
            category=TokenCategory.SURFACE,
            dark_value="#22262e",
            light_value="#e4e4e7",
            usage="Nested controls, pills, inputs, and overlays",
        ),
        # Text hierarchy
        TokenEntry(
            css_var="--text-primary",
            category=TokenCategory.TEXT,
            dark_value="#f1f3f5",
            light_value="#0d0d0d",
            usage="Primary headings and body copy",
        ),
        TokenEntry(
            css_var="--text-secondary",
            category=TokenCategory.TEXT,
            dark_value="#a1a8b3",
            light_value="#52525b",
            usage="Secondary labels, table headers, and metadata",
        ),
        TokenEntry(
            css_var="--text-muted",
            category=TokenCategory.TEXT,
            dark_value="#6b7280",
            light_value="#71717a",
            usage="Timestamps, hints, and tertiary metadata",
        ),
        # Borders & separators
        TokenEntry(
            css_var="--border-subtle",
            category=TokenCategory.BORDER,
            dark_value="#262a32",
            light_value="#e5e5e5",
            usage="Hairline dividers and default card borders",
        ),
        TokenEntry(
            css_var="--border-strong",
            category=TokenCategory.BORDER,
            dark_value="#363c48",
            light_value="#d4d4d8",
            usage="Interactive control borders and active outlines",
        ),
        # Accent & interactive states
        TokenEntry(
            css_var="--accent",
            category=TokenCategory.ACCENT,
            dark_value="#315c4b",
            light_value="#315c4b",
            usage="Primary brand accent (Forest Slate) for primary CTAs",
        ),
        TokenEntry(
            css_var="--accent-hover",
            category=TokenCategory.ACCENT,
            dark_value="#3d725d",
            light_value="#3d725d",
            usage="Primary brand accent hover state",
        ),
        TokenEntry(
            css_var="--accent-soft",
            category=TokenCategory.ACCENT,
            dark_value="rgba(49, 92, 75, 0.22)",
            light_value="rgba(49, 92, 75, 0.14)",
            usage="Active navigation background and soft accent tint",
        ),
        TokenEntry(
            css_var="--accent-border",
            category=TokenCategory.ACCENT,
            dark_value="rgba(49, 92, 75, 0.55)",
            light_value="rgba(49, 92, 75, 0.4)",
            usage="Active navigation and selected item border",
        ),
        # Semantic status (success, warning, danger, info, neutral)
        TokenEntry(
            css_var="--status-success",
            category=TokenCategory.SEMANTIC_STATUS,
            dark_value="#10b981",
            light_value="#047857",
            usage="Success and verified state foreground",
        ),
        TokenEntry(
            css_var="--status-success-soft",
            category=TokenCategory.SEMANTIC_STATUS,
            dark_value="rgba(16, 185, 129, 0.14)",
            light_value="rgba(4, 120, 87, 0.12)",
            usage="Success and verified state soft background",
        ),
        TokenEntry(
            css_var="--status-warning",
            category=TokenCategory.SEMANTIC_STATUS,
            dark_value="#d97706",
            light_value="#b45309",
            usage="Warning, stale, and approval-required foreground",
        ),
        TokenEntry(
            css_var="--status-warning-soft",
            category=TokenCategory.SEMANTIC_STATUS,
            dark_value="rgba(217, 119, 6, 0.16)",
            light_value="rgba(180, 83, 9, 0.12)",
            usage="Warning and stale state soft background",
        ),
        TokenEntry(
            css_var="--status-danger",
            category=TokenCategory.SEMANTIC_STATUS,
            dark_value="#f43f5e",
            light_value="#be123c",
            usage="Danger, failed, and blocked state foreground",
        ),
        TokenEntry(
            css_var="--status-danger-soft",
            category=TokenCategory.SEMANTIC_STATUS,
            dark_value="rgba(244, 63, 94, 0.16)",
            light_value="rgba(190, 18, 60, 0.12)",
            usage="Danger, failed, and blocked soft background",
        ),
        TokenEntry(
            css_var="--status-info",
            category=TokenCategory.SEMANTIC_STATUS,
            dark_value="#06b6d4",
            light_value="#0369a1",
            usage="Informational and in-progress state foreground",
        ),
        TokenEntry(
            css_var="--status-info-soft",
            category=TokenCategory.SEMANTIC_STATUS,
            dark_value="rgba(6, 182, 212, 0.16)",
            light_value="rgba(3, 105, 161, 0.12)",
            usage="Informational and in-progress soft background",
        ),
        TokenEntry(
            css_var="--status-neutral",
            category=TokenCategory.SEMANTIC_STATUS,
            dark_value="#a1a8b3",
            light_value="#52525b",
            usage="Neutral, not-run, and unknown state foreground",
        ),
        TokenEntry(
            css_var="--status-neutral-soft",
            category=TokenCategory.SEMANTIC_STATUS,
            dark_value="rgba(161, 168, 179, 0.14)",
            light_value="rgba(82, 82, 91, 0.1)",
            usage="Neutral, not-run, and unknown soft background",
        ),
        # Evidence & verification status tokens (Section 11.2)
        TokenEntry(
            css_var="--evidence-verified",
            category=TokenCategory.EVIDENCE_STATUS,
            dark_value="#10b981",
            light_value="#047857",
            usage="Independently verified capability, requirement, or gate",
        ),
        TokenEntry(
            css_var="--evidence-unverified",
            category=TokenCategory.EVIDENCE_STATUS,
            dark_value="#d97706",
            light_value="#b45309",
            usage="Unverified code, claim, or L0-L2 capability",
        ),
        TokenEntry(
            css_var="--evidence-stale",
            category=TokenCategory.EVIDENCE_STATUS,
            dark_value="#eab308",
            light_value="#a16207",
            usage="Stale snapshot, outdated test evidence, or disconnected stream",
        ),
        TokenEntry(
            css_var="--evidence-simulated",
            category=TokenCategory.EVIDENCE_STATUS,
            dark_value="#a855f7",
            light_value="#7e22ce",
            usage="Explicitly isolated demo fixture or simulated output",
        ),
        TokenEntry(
            css_var="--evidence-simulated-soft",
            category=TokenCategory.EVIDENCE_STATUS,
            dark_value="rgba(168, 85, 247, 0.16)",
            light_value="rgba(126, 34, 206, 0.12)",
            usage="Soft background for simulated/demo data badges",
        ),
        TokenEntry(
            css_var="--evidence-blocked",
            category=TokenCategory.EVIDENCE_STATUS,
            dark_value="#f43f5e",
            light_value="#be123c",
            usage="Blocked workflow, missing prerequisite, or policy stop",
        ),
        TokenEntry(
            css_var="--evidence-failed",
            category=TokenCategory.EVIDENCE_STATUS,
            dark_value="#ef4444",
            light_value="#b91c1c",
            usage="Failed build, test, or verification gate",
        ),
        # Focus ring (WCAG 2.2 AA)
        TokenEntry(
            css_var="--focus-ring",
            category=TokenCategory.FOCUS,
            dark_value="#06b6d4",
            light_value="#0369a1",
            usage="Keyboard :focus-visible outline color",
        ),
        TokenEntry(
            css_var="--focus-ring-width",
            category=TokenCategory.FOCUS,
            dark_value="2px",
            light_value="2px",
            usage="Keyboard :focus-visible outline thickness",
        ),
        TokenEntry(
            css_var="--focus-ring-offset",
            category=TokenCategory.FOCUS,
            dark_value="2px",
            light_value="2px",
            usage="Keyboard :focus-visible outline offset",
        ),
        # Spacing scale (4px base rhythm)
        TokenEntry(
            css_var="--space-1",
            category=TokenCategory.SPACING,
            dark_value="4px",
            light_value="4px",
            usage="Micro spacing (4px)",
        ),
        TokenEntry(
            css_var="--space-2",
            category=TokenCategory.SPACING,
            dark_value="8px",
            light_value="8px",
            usage="Tight inline spacing (8px)",
        ),
        TokenEntry(
            css_var="--space-3",
            category=TokenCategory.SPACING,
            dark_value="12px",
            light_value="12px",
            usage="Compact control & panel spacing (12px)",
        ),
        TokenEntry(
            css_var="--space-4",
            category=TokenCategory.SPACING,
            dark_value="16px",
            light_value="16px",
            usage="Default grid gap and section spacing (16px)",
        ),
        TokenEntry(
            css_var="--space-5",
            category=TokenCategory.SPACING,
            dark_value="20px",
            light_value="20px",
            usage="Card internal padding (20px)",
        ),
        TokenEntry(
            css_var="--space-6",
            category=TokenCategory.SPACING,
            dark_value="24px",
            light_value="24px",
            usage="Page canvas padding (24px)",
        ),
        TokenEntry(
            css_var="--space-8",
            category=TokenCategory.SPACING,
            dark_value="32px",
            light_value="32px",
            usage="Major section separation (32px)",
        ),
        # Typography scale & line heights
        TokenEntry(
            css_var="--font-sans",
            category=TokenCategory.TYPOGRAPHY,
            dark_value='Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
            light_value='Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
            usage="Primary UI sans-serif font stack",
        ),
        TokenEntry(
            css_var="--font-mono",
            category=TokenCategory.TYPOGRAPHY,
            dark_value='"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
            light_value='"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
            usage="Code, IDs, commit SHAs, logs, and telemetry metrics",
        ),
        TokenEntry(
            css_var="--text-xs",
            category=TokenCategory.TYPOGRAPHY,
            dark_value="11px",
            light_value="11px",
            usage="Badges, uppercase table headers, and micro labels",
        ),
        TokenEntry(
            css_var="--text-sm",
            category=TokenCategory.TYPOGRAPHY,
            dark_value="12px",
            light_value="12px",
            usage="Secondary metadata, timestamps, and code snippets",
        ),
        TokenEntry(
            css_var="--text-base",
            category=TokenCategory.TYPOGRAPHY,
            dark_value="13px",
            light_value="13px",
            usage="Default operational workstation body copy",
        ),
        TokenEntry(
            css_var="--text-md",
            category=TokenCategory.TYPOGRAPHY,
            dark_value="15px",
            light_value="15px",
            usage="Card headings and section titles",
        ),
        TokenEntry(
            css_var="--text-lg",
            category=TokenCategory.TYPOGRAPHY,
            dark_value="18px",
            light_value="18px",
            usage="Page titles and major view headers",
        ),
        TokenEntry(
            css_var="--text-xl",
            category=TokenCategory.TYPOGRAPHY,
            dark_value="24px",
            light_value="24px",
            usage="KPI figures and hero metrics",
        ),
        TokenEntry(
            css_var="--leading-tight",
            category=TokenCategory.TYPOGRAPHY,
            dark_value="1.25",
            light_value="1.25",
            usage="Headings, buttons, and compact KPIs",
        ),
        TokenEntry(
            css_var="--leading-normal",
            category=TokenCategory.TYPOGRAPHY,
            dark_value="1.5",
            light_value="1.5",
            usage="Readable body copy and descriptions",
        ),
        TokenEntry(
            css_var="--leading-relaxed",
            category=TokenCategory.TYPOGRAPHY,
            dark_value="1.65",
            light_value="1.65",
            usage="Logs, code blocks, and long-form guidance",
        ),
        # Radius
        TokenEntry(
            css_var="--radius-sm",
            category=TokenCategory.RADIUS,
            dark_value="6px",
            light_value="6px",
            usage="Compact pills and nested mode buttons",
        ),
        TokenEntry(
            css_var="--radius-md",
            category=TokenCategory.RADIUS,
            dark_value="8px",
            light_value="8px",
            usage="Buttons, inputs, and nested rows",
        ),
        TokenEntry(
            css_var="--radius-lg",
            category=TokenCategory.RADIUS,
            dark_value="10px",
            light_value="10px",
            usage="Cards, tables, and panels",
        ),
        TokenEntry(
            css_var="--radius-xl",
            category=TokenCategory.RADIUS,
            dark_value="14px",
            light_value="14px",
            usage="Modals, drawers, and canvas stages",
        ),
        TokenEntry(
            css_var="--radius-pill",
            category=TokenCategory.RADIUS,
            dark_value="999px",
            light_value="999px",
            usage="Status badges and filter chips",
        ),
        # Elevation
        TokenEntry(
            css_var="--shadow-sm",
            category=TokenCategory.ELEVATION,
            dark_value="0 1px 2px rgba(0, 0, 0, 0.35)",
            light_value="0 1px 2px rgba(15, 23, 42, 0.06)",
            usage="Subtle raised control shadow",
        ),
        TokenEntry(
            css_var="--shadow-md",
            category=TokenCategory.ELEVATION,
            dark_value="0 6px 18px rgba(0, 0, 0, 0.45)",
            light_value="0 6px 18px rgba(15, 23, 42, 0.1)",
            usage="Popovers, dropdowns, and sticky overlays",
        ),
        TokenEntry(
            css_var="--shadow-lg",
            category=TokenCategory.ELEVATION,
            dark_value="0 16px 40px rgba(0, 0, 0, 0.6)",
            light_value="0 16px 40px rgba(15, 23, 42, 0.14)",
            usage="Command palette, modals, and drawers",
        ),
        # Motion
        TokenEntry(
            css_var="--duration-fast",
            category=TokenCategory.MOTION,
            dark_value="120ms",
            light_value="120ms",
            usage="Hover, focus, and toggle transitions",
        ),
        TokenEntry(
            css_var="--duration-normal",
            category=TokenCategory.MOTION,
            dark_value="200ms",
            light_value="200ms",
            usage="Panel collapse, drawer slide, and tab switches",
        ),
        TokenEntry(
            css_var="--duration-slow",
            category=TokenCategory.MOTION,
            dark_value="320ms",
            light_value="320ms",
            usage="Modal entrance and layout transitions",
        ),
        TokenEntry(
            css_var="--ease-standard",
            category=TokenCategory.MOTION,
            dark_value="cubic-bezier(0.2, 0, 0, 1)",
            light_value="cubic-bezier(0.2, 0, 0, 1)",
            usage="Standard purposeful transition easing",
        ),
        # Layering / z-index
        TokenEntry(
            css_var="--z-base",
            category=TokenCategory.LAYERING,
            dark_value="0",
            light_value="0",
            usage="Default document flow",
        ),
        TokenEntry(
            css_var="--z-sticky",
            category=TokenCategory.LAYERING,
            dark_value="20",
            light_value="20",
            usage="Sticky topbar and table headers",
        ),
        TokenEntry(
            css_var="--z-dropdown",
            category=TokenCategory.LAYERING,
            dark_value="30",
            light_value="30",
            usage="Dropdown menus and popovers",
        ),
        TokenEntry(
            css_var="--z-drawer",
            category=TokenCategory.LAYERING,
            dark_value="40",
            light_value="40",
            usage="Slide-over drawers and inspectors",
        ),
        TokenEntry(
            css_var="--z-modal",
            category=TokenCategory.LAYERING,
            dark_value="50",
            light_value="50",
            usage="Confirmation dialogs and command palette",
        ),
        TokenEntry(
            css_var="--z-toast",
            category=TokenCategory.LAYERING,
            dark_value="60",
            light_value="60",
            usage="Toast notifications and live announcements",
        ),
        TokenEntry(
            css_var="--z-tooltip",
            category=TokenCategory.LAYERING,
            dark_value="70",
            light_value="70",
            usage="Accessible tooltips",
        ),
    ]


def _build_statuses() -> list[StatusIndicatorSpec]:
    return [
        StatusIndicatorSpec(
            status=StatusKind.VERIFIED,
            label="Verified",
            icon_name="check-circle",
            color_token="--evidence-verified",
            soft_bg_token="--status-success-soft",
            border_token="--evidence-verified",
            description="Backed by independent passing test or scan evidence.",
        ),
        StatusIndicatorSpec(
            status=StatusKind.UNVERIFIED,
            label="Unverified",
            icon_name="shield-alert",
            color_token="--evidence-unverified",
            soft_bg_token="--status-warning-soft",
            border_token="--evidence-unverified",
            description="Present in repository or catalog without independent verification evidence.",
        ),
        StatusIndicatorSpec(
            status=StatusKind.SIMULATED,
            label="Simulated",
            icon_name="flask-conical",
            color_token="--evidence-simulated",
            soft_bg_token="--evidence-simulated-soft",
            border_token="--evidence-simulated",
            description="Isolated demo fixture or simulated output; not live production state.",
        ),
        StatusIndicatorSpec(
            status=StatusKind.STALE,
            label="Stale",
            icon_name="clock-alert",
            color_token="--evidence-stale",
            soft_bg_token="--status-warning-soft",
            border_token="--evidence-stale",
            description="Snapshot or telemetry is outdated and requires refresh or re-verification.",
        ),
        StatusIndicatorSpec(
            status=StatusKind.IN_PROGRESS,
            label="In progress",
            icon_name="loader",
            color_token="--status-info",
            soft_bg_token="--status-info-soft",
            border_token="--status-info",
            description="Active backend workflow or task currently executing.",
        ),
        StatusIndicatorSpec(
            status=StatusKind.WAITING_FOR_APPROVAL,
            label="Waiting for approval",
            icon_name="user-check",
            color_token="--status-warning",
            soft_bg_token="--status-warning-soft",
            border_token="--status-warning",
            description="Paused pending explicit human authorization or policy sign-off.",
        ),
        StatusIndicatorSpec(
            status=StatusKind.BLOCKED,
            label="Blocked",
            icon_name="ban",
            color_token="--evidence-blocked",
            soft_bg_token="--status-danger-soft",
            border_token="--evidence-blocked",
            description="Cannot proceed due to an unresolved dependency, policy gate, or error.",
        ),
        StatusIndicatorSpec(
            status=StatusKind.FAILED,
            label="Failed",
            icon_name="x-circle",
            color_token="--evidence-failed",
            soft_bg_token="--status-danger-soft",
            border_token="--evidence-failed",
            description="Execution, build, or verification gate terminated with failure.",
        ),
        StatusIndicatorSpec(
            status=StatusKind.NOT_RUN,
            label="Not run",
            icon_name="circle-dashed",
            color_token="--status-neutral",
            soft_bg_token="--status-neutral-soft",
            border_token="--border-strong",
            description="Check or gate has not been executed yet; never treated as passed.",
        ),
        StatusIndicatorSpec(
            status=StatusKind.UNKNOWN,
            label="Unknown",
            icon_name="help-circle",
            color_token="--status-neutral",
            soft_bg_token="--status-neutral-soft",
            border_token="--border-strong",
            description="State could not be determined from authoritative backend telemetry.",
        ),
    ]


def _build_breakpoints() -> list[BreakpointSpec]:
    return [
        BreakpointSpec(
            name="mobile",
            min_width_px=0,
            max_width_px=767,
            layout_behavior="Single-column task-focused views; collapsible drawer navigation.",
        ),
        BreakpointSpec(
            name="tablet",
            min_width_px=768,
            max_width_px=1023,
            layout_behavior="Single primary workspace with slide-over drawers for inspector and activity.",
        ),
        BreakpointSpec(
            name="laptop",
            min_width_px=1024,
            max_width_px=1439,
            layout_behavior="Collapsible navigation rail and inspector alongside adaptable workspace.",
        ),
        BreakpointSpec(
            name="wide_desktop",
            min_width_px=1440,
            max_width_px=None,
            layout_behavior="Full navigation rail, central workspace, optional inspector and activity panel.",
        ),
    ]


class UXDesignTokenRegistry:
    """Authoritative registry for ENVIOR UI-03 design tokens and status language."""

    def __init__(self) -> None:
        self._spec = DesignSystemTokens(
            tokens=_build_tokens(),
            statuses=_build_statuses(),
            breakpoints=_build_breakpoints(),
        )

    def get_design_system(self) -> DesignSystemTokens:
        return self._spec

    def list_tokens(self, category: TokenCategory | None = None) -> list[TokenEntry]:
        if category is None:
            return list(self._spec.tokens)
        return [t for t in self._spec.tokens if t.category == category]

    def list_statuses(self) -> list[StatusIndicatorSpec]:
        return list(self._spec.statuses)

    def get_status(self, status: StatusKind) -> StatusIndicatorSpec | None:
        for item in self._spec.statuses:
            if item.status == status:
                return item
        return None

    def to_css(self, theme: ThemeMode | None = None) -> str:
        """Render canonical CSS custom properties for light, dark, or both themes."""
        lines: list[str] = ["/* Generated from ENVIOR UI-03 UXDesignTokenRegistry */"]
        if theme in (None, ThemeMode.LIGHT):
            lines.append(':root,\n[data-theme="light"] {')
            for token in self._spec.tokens:
                lines.append(f"  {token.css_var}: {token.light_value};")
            lines.append("}")
        if theme in (None, ThemeMode.DARK):
            lines.append('[data-theme="dark"] {')
            for token in self._spec.tokens:
                lines.append(f"  {token.css_var}: {token.dark_value};")
            lines.append("}")
        return "\n".join(lines) + "\n"

    def get_audit(self) -> DesignSystemAudit:
        present_categories = {t.category for t in self._spec.tokens}
        missing_categories = [
            cat.value for cat in TokenCategory if cat not in present_categories
        ]
        present_statuses = {s.status for s in self._spec.statuses}
        missing_statuses = [
            st.value for st in StatusKind if st not in present_statuses
        ]
        non_color_only = all(
            bool(s.label.strip()) and bool(s.icon_name.strip())
            for s in self._spec.statuses
        )
        checks = {
            "all_token_categories_present": len(missing_categories) == 0,
            "all_canonical_statuses_present": len(missing_statuses) == 0,
            "no_color_only_statuses": non_color_only,
            "responsive_breakpoints_defined": len(self._spec.breakpoints) >= 4,
            "reduced_motion_supported": self._spec.reduced_motion_supported,
            "light_and_dark_themes_supported": (
                ThemeMode.LIGHT in self._spec.supported_themes
                and ThemeMode.DARK in self._spec.supported_themes
            ),
        }
        return DesignSystemAudit(
            passed=all(checks.values()),
            token_count=len(self._spec.tokens),
            status_count=len(self._spec.statuses),
            breakpoint_count=len(self._spec.breakpoints),
            missing_categories=missing_categories,
            missing_statuses=missing_statuses,
            non_color_only_statuses=non_color_only,
            reduced_motion_supported=self._spec.reduced_motion_supported,
            checks=checks,
        )
