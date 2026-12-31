"""UI-11 — Preview Engine & Stitch-Ready Server-Rendered View.

Delivers the truthful Project Preview surface specified in Master Spec Section 7.5:
- Shows the actual generated/running application URL & connection status (never fakes a live product with a static screenshot)
- Exposes build/version identifier and last successful build provenance
- Enforces synthetic data mode by default; blocks staging/production data without explicit server-side authorization
- Displays sanitized authentication context (rejects raw secrets/tokens)
- Tracks runtime health and errors with truthful degradation
- Supports refresh/restart/recheck_health actions only when backed by the active environment
- Provides browser/device viewport controls (Desktop, Tablet, Mobile, Custom + orientation)
- Displays explicit warning banners whenever the environment is simulated or unavailable
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from html import escape
from urllib.parse import urlparse
from uuid import uuid4

from packages.common_models.ux_preview import (
    ConfigurePreviewRequest,
    PreviewActionCapability,
    PreviewActionKind,
    PreviewActionRequest,
    PreviewAuthContext,
    PreviewBuildInfo,
    PreviewConnectionStatus,
    PreviewDataMode,
    PreviewEnvironmentKind,
    PreviewExperienceMode,
    PreviewOrientation,
    PreviewRuntimeError,
    PreviewRuntimeHealth,
    PreviewViewportPreset,
    PreviewViewportState,
    PreviewWorkspace,
    RecordRuntimeErrorRequest,
    UpdateDataModeRequest,
    UpdateViewportRequest,
)

# L3-verified ENVIOR capabilities reused by UI-11 Preview (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime blueprint hosting isolated ephemeral preview sandboxes",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 contracts for preview state, viewport, auth context, and runtime errors",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem serving /api/v1/ux/preview",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Alert/notification delivery blueprint for preview health degradation and authorization events",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Session handoff and actor/context schema alignment between Workshop and Preview",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Build provenance and preview artifact lookup metadata",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Mode-aware progressive disclosure gating for Guided/Builder/Expert preview views",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Ephemeral preview runtime quota, TTL, and environment governance hooks",
    },
}

VIEWPORT_PRESET_DIMENSIONS: dict[PreviewViewportPreset, tuple[int, int, PreviewOrientation]] = {
    PreviewViewportPreset.DESKTOP: (1440, 900, PreviewOrientation.LANDSCAPE),
    PreviewViewportPreset.TABLET: (768, 1024, PreviewOrientation.PORTRAIT),
    PreviewViewportPreset.MOBILE: (390, 844, PreviewOrientation.PORTRAIT),
}

_SECRET_PATTERN = re.compile(
    r"(?i)(bearer\s+[a-z0-9._-]{8,}|sk_[a-z0-9]{8,}|pk_[a-z0-9]{8,}|ghp_[a-z0-9]{8,}|password\s*=|api[_-]?key\s*=)"
)

_NON_SYNTHETIC_MODES = {PreviewDataMode.STAGING, PreviewDataMode.PRODUCTION}


class PreviewError(Exception):
    """Base exception for UI-11 Preview operations."""


class PreviewValidationError(PreviewError):
    """Raised on invalid URL, secret leakage, or malformed viewport/config."""


class PreviewAuthorizationError(PreviewError):
    """Raised when non-synthetic data mode is requested without server-side authorization."""


class PreviewActionUnsupportedError(PreviewError):
    """Raised when an unsupported refresh/restart action is invoked."""


def _validate_preview_url(url: str | None) -> str | None:
    if url is None or not url.strip():
        return None
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise PreviewValidationError("Preview URL must use http:// or https:// with a valid host.")
    return cleaned


def _validate_auth_context(ctx: PreviewAuthContext) -> PreviewAuthContext:
    fields_to_check = [ctx.actor_label, ctx.role, ctx.auth_scheme, ctx.tenant_id or "", *ctx.scopes]
    for value in fields_to_check:
        if _SECRET_PATTERN.search(value):
            raise PreviewValidationError(
                "Raw credentials, bearer tokens, or API keys are prohibited in preview auth context."
            )
    return ctx


def _enforce_data_mode_policy(
    data_mode: PreviewDataMode,
    authorized_for_real_data: bool,
    actor: str | None,
    ticket: str | None,
) -> tuple[bool, bool, str | None, str | None]:
    """Server-enforced sensitive-data protection for Preview.

    Returns (sensitive_data_guard_active, synthetic_records_enforced, authorized_by, ticket).
    """
    if data_mode in _NON_SYNTHETIC_MODES:
        if (
            not authorized_for_real_data
            or not (actor and actor.strip())
            or not (ticket and ticket.strip())
        ):
            raise PreviewAuthorizationError(
                f"Data mode '{data_mode.value}' is blocked by server policy. "
                "Real beneficiary/customer data is never exposed in preview by default; "
                "explicit authorization (`authorized_for_real_data=true`, `actor`, and `authorization_ticket`) is required."
            )
        return (False, False, actor.strip(), ticket.strip())

    if data_mode == PreviewDataMode.TEST:
        return (True, True, actor.strip() if actor and actor.strip() else None, ticket)

    return (True, True, None, None)


def _compute_supported_actions(
    *,
    connection_status: PreviewConnectionStatus,
    simulated: bool,
    supports_refresh: bool,
    supports_restart: bool,
) -> list[PreviewActionCapability]:
    is_unavailable = connection_status == PreviewConnectionStatus.UNAVAILABLE
    refresh_ok = supports_refresh and not is_unavailable
    restart_ok = supports_restart and not is_unavailable and not simulated
    recheck_ok = not is_unavailable

    return [
        PreviewActionCapability(
            action=PreviewActionKind.REFRESH,
            supported=refresh_ok,
            reason=None
            if refresh_ok
            else (
                "Refresh unavailable while no preview runtime is connected."
                if is_unavailable
                else "Refresh is disabled by the current preview backend."
            ),
        ),
        PreviewActionCapability(
            action=PreviewActionKind.RESTART,
            supported=restart_ok,
            reason=None
            if restart_ok
            else (
                "Restart is not supported for simulated dry-run previews."
                if simulated
                else (
                    "Restart unavailable while no preview runtime is connected."
                    if is_unavailable
                    else "Restart is disabled by the current preview backend."
                )
            ),
        ),
        PreviewActionCapability(
            action=PreviewActionKind.RECHECK_HEALTH,
            supported=recheck_ok,
            reason=None
            if recheck_ok
            else "Health probe unavailable while no preview runtime is connected.",
        ),
    ]


def _compute_warning_banner(
    *,
    simulated: bool,
    connection_status: PreviewConnectionStatus,
    unavailable_reason: str | None,
    preview_url: str | None,
) -> str | None:
    if simulated or connection_status == PreviewConnectionStatus.SIMULATED:
        return (
            "Simulated preview environment: running in dry-run/simulated mode. "
            "Not connected to a live deployed application."
        )
    if connection_status == PreviewConnectionStatus.UNAVAILABLE or not preview_url:
        detail = unavailable_reason or "No live preview runtime is attached."
        return f"Preview unavailable: {detail} Static screenshots are never presented as live."
    if connection_status == PreviewConnectionStatus.DEGRADED:
        return "Preview degraded: the runtime reported health errors. Inspect runtime errors below."
    return None


class PreviewEngine:
    """Canonical per-project state engine for UI-11 Preview."""

    def __init__(self) -> None:
        self._previews: dict[str, PreviewWorkspace] = {}

    def _default_preview(
        self, project_id: str, project_name: str | None = None
    ) -> PreviewWorkspace:
        actions = _compute_supported_actions(
            connection_status=PreviewConnectionStatus.UNAVAILABLE,
            simulated=False,
            supports_refresh=False,
            supports_restart=False,
        )
        return PreviewWorkspace(
            project_id=project_id,
            project_name=project_name or project_id,
            supported_actions=actions,
            reused_l3_capabilities=list(L3_VERIFIED_CAPABILITIES.keys()),
        )

    def _ensure_preview(self, project_id: str, project_name: str | None = None) -> PreviewWorkspace:
        if project_id not in self._previews:
            self._previews[project_id] = self._default_preview(project_id, project_name)
        elif project_name:
            self._previews[project_id].project_name = project_name
        return self._previews[project_id]

    def get_preview(
        self,
        project_id: str,
        mode: PreviewExperienceMode = PreviewExperienceMode.BUILDER,
        project_name: str | None = None,
    ) -> PreviewWorkspace:
        """Return canonical preview state projected for the requested experience mode."""
        ws = self._ensure_preview(project_id, project_name)
        projected = ws.model_copy(deep=True)
        projected.experience_mode = mode
        return projected

    def configure_preview(self, project_id: str, req: ConfigurePreviewRequest) -> PreviewWorkspace:
        """Configure or update a project's preview environment with server-enforced safety."""
        ws = self._ensure_preview(project_id, req.project_name)
        validated_url = _validate_preview_url(req.preview_url)
        auth_ctx = _validate_auth_context(req.auth_context) if req.auth_context else ws.auth_context

        guard_active, synthetic_enforced, auth_by, auth_ticket = _enforce_data_mode_policy(
            data_mode=req.data_mode,
            authorized_for_real_data=req.authorized_for_real_data,
            actor=req.authorization_actor,
            ticket=req.authorization_ticket,
        )

        is_simulated = req.simulated or req.environment_kind == PreviewEnvironmentKind.SIMULATED
        if is_simulated:
            conn_status = PreviewConnectionStatus.SIMULATED
            env_kind = PreviewEnvironmentKind.SIMULATED
        elif validated_url is None or req.environment_kind == PreviewEnvironmentKind.UNAVAILABLE:
            conn_status = PreviewConnectionStatus.UNAVAILABLE
            env_kind = PreviewEnvironmentKind.UNAVAILABLE
        else:
            conn_status = req.connection_status
            env_kind = req.environment_kind

        live_iframe = (
            validated_url is not None
            and not is_simulated
            and conn_status in {PreviewConnectionStatus.CONNECTED, PreviewConnectionStatus.DEGRADED}
        )

        now = datetime.now(UTC).isoformat()
        last_ok_id = req.last_successful_build_id or (
            req.build_id
            if req.runtime_health == PreviewRuntimeHealth.HEALTHY and not is_simulated
            else ws.build_info.last_successful_build_id
        )
        last_ok_at = req.last_successful_at or (
            now
            if req.runtime_health == PreviewRuntimeHealth.HEALTHY and not is_simulated
            else ws.build_info.last_successful_at
        )

        ws.environment_kind = env_kind
        ws.environment_label = (
            req.environment_label or f"{env_kind.value.replace('_', ' ').title()} Preview"
        )
        ws.preview_url = validated_url
        ws.is_live_iframe_eligible = live_iframe
        ws.connection_status = conn_status
        ws.data_mode = req.data_mode
        ws.sensitive_data_guard_active = guard_active
        ws.synthetic_records_enforced = synthetic_enforced
        ws.data_mode_authorized_by = auth_by
        ws.data_mode_authorization_ticket = auth_ticket
        ws.auth_context = auth_ctx
        ws.build_info = PreviewBuildInfo(
            build_id=req.build_id,
            version=req.version,
            commit_sha=req.commit_sha,
            image_tag=req.image_tag,
            last_successful_build_id=last_ok_id,
            last_successful_at=last_ok_at,
        )
        ws.runtime_health = (
            PreviewRuntimeHealth.NOT_RUNNING
            if conn_status == PreviewConnectionStatus.UNAVAILABLE
            else req.runtime_health
        )
        ws.simulated = is_simulated
        ws.unavailable_reason = (
            req.unavailable_reason if conn_status == PreviewConnectionStatus.UNAVAILABLE else None
        )
        ws.supported_actions = _compute_supported_actions(
            connection_status=conn_status,
            simulated=is_simulated,
            supports_refresh=req.supports_refresh,
            supports_restart=req.supports_restart,
        )
        ws.warning_banner = _compute_warning_banner(
            simulated=is_simulated,
            connection_status=conn_status,
            unavailable_reason=ws.unavailable_reason,
            preview_url=validated_url,
        )
        ws.updated_at = now
        return ws.model_copy(deep=True)

    def update_viewport(self, project_id: str, req: UpdateViewportRequest) -> PreviewViewportState:
        """Update browser/device viewport controls without resetting preview runtime state."""
        ws = self._ensure_preview(project_id)
        if req.preset == PreviewViewportPreset.CUSTOM:
            if req.width_px is None or req.height_px is None:
                raise PreviewValidationError(
                    "Custom viewport preset requires both width_px and height_px."
                )
            width, height = req.width_px, req.height_px
            orientation = req.orientation or (
                PreviewOrientation.LANDSCAPE if width >= height else PreviewOrientation.PORTRAIT
            )
        else:
            base_w, base_h, base_orient = VIEWPORT_PRESET_DIMENSIONS[req.preset]
            orientation = req.orientation or base_orient
            if orientation != base_orient:
                width, height = base_h, base_w
            else:
                width, height = base_w, base_h

        ws.viewport = PreviewViewportState(
            preset=req.preset,
            width_px=width,
            height_px=height,
            orientation=orientation,
            scale=req.scale if req.scale is not None else ws.viewport.scale,
        )
        ws.updated_at = datetime.now(UTC).isoformat()
        return ws.viewport.model_copy(deep=True)

    def update_data_mode(self, project_id: str, req: UpdateDataModeRequest) -> PreviewWorkspace:
        """Switch preview data mode with server-side authorization enforcement."""
        ws = self._ensure_preview(project_id)
        guard_active, synthetic_enforced, auth_by, auth_ticket = _enforce_data_mode_policy(
            data_mode=req.data_mode,
            authorized_for_real_data=req.authorized_for_real_data,
            actor=req.actor,
            ticket=req.authorization_ticket,
        )
        ws.data_mode = req.data_mode
        ws.sensitive_data_guard_active = guard_active
        ws.synthetic_records_enforced = synthetic_enforced
        ws.data_mode_authorized_by = auth_by
        ws.data_mode_authorization_ticket = auth_ticket
        ws.updated_at = datetime.now(UTC).isoformat()
        return ws.model_copy(deep=True)

    def execute_action(self, project_id: str, req: PreviewActionRequest) -> PreviewWorkspace:
        """Execute a supported refresh, restart, or health recheck action."""
        ws = self._ensure_preview(project_id)
        capability = next((c for c in ws.supported_actions if c.action == req.action), None)
        if capability is None or not capability.supported:
            reason = (
                capability.reason
                if capability and capability.reason
                else f"Action '{req.action.value}' is not supported for this preview."
            )
            raise PreviewActionUnsupportedError(reason)

        now = datetime.now(UTC).isoformat()
        if req.action == PreviewActionKind.REFRESH:
            ws.refresh_count += 1
            ws.last_refreshed_at = now
        elif req.action == PreviewActionKind.RESTART:
            ws.restart_count += 1
            ws.last_refreshed_at = now
            ws.runtime_errors = []
            if not ws.simulated and ws.preview_url:
                ws.runtime_health = PreviewRuntimeHealth.HEALTHY
                ws.connection_status = PreviewConnectionStatus.CONNECTED
                ws.is_live_iframe_eligible = True
        elif req.action == PreviewActionKind.RECHECK_HEALTH:
            ws.last_refreshed_at = now
            if ws.runtime_errors:
                ws.runtime_health = PreviewRuntimeHealth.DEGRADED
                if not ws.simulated:
                    ws.connection_status = PreviewConnectionStatus.DEGRADED
            elif not ws.simulated and ws.preview_url:
                ws.runtime_health = PreviewRuntimeHealth.HEALTHY
                ws.connection_status = PreviewConnectionStatus.CONNECTED

        ws.warning_banner = _compute_warning_banner(
            simulated=ws.simulated,
            connection_status=ws.connection_status,
            unavailable_reason=ws.unavailable_reason,
            preview_url=ws.preview_url,
        )
        ws.updated_at = now
        return ws.model_copy(deep=True)

    def record_runtime_error(
        self, project_id: str, req: RecordRuntimeErrorRequest
    ) -> PreviewRuntimeError:
        """Record a runtime error and truthfully degrade preview health."""
        ws = self._ensure_preview(project_id)
        err = PreviewRuntimeError(
            error_id=f"err-{uuid4().hex[:8]}",
            severity=req.severity,
            source=req.source,
            message=req.message,
            http_status=req.http_status,
        )
        ws.runtime_errors.append(err)
        if req.degrade_health and ws.connection_status != PreviewConnectionStatus.UNAVAILABLE:
            ws.runtime_health = (
                PreviewRuntimeHealth.UNHEALTHY
                if req.severity.lower() in {"critical", "fatal"}
                else PreviewRuntimeHealth.DEGRADED
            )
            if not ws.simulated:
                ws.connection_status = PreviewConnectionStatus.DEGRADED
            ws.warning_banner = _compute_warning_banner(
                simulated=ws.simulated,
                connection_status=ws.connection_status,
                unavailable_reason=ws.unavailable_reason,
                preview_url=ws.preview_url,
            )
        ws.updated_at = datetime.now(UTC).isoformat()
        return err


_STATUS_TONES: dict[PreviewConnectionStatus, tuple[str, str]] = {
    PreviewConnectionStatus.CONNECTED: ("Connected", "#10b981"),
    PreviewConnectionStatus.CONNECTING: ("Connecting", "#06b6d4"),
    PreviewConnectionStatus.DEGRADED: ("Degraded", "#d97706"),
    PreviewConnectionStatus.SIMULATED: ("Simulated", "#d97706"),
    PreviewConnectionStatus.UNAVAILABLE: ("Unavailable", "#f43f5e"),
}

_HEALTH_TONES: dict[PreviewRuntimeHealth, tuple[str, str]] = {
    PreviewRuntimeHealth.HEALTHY: ("Healthy", "#10b981"),
    PreviewRuntimeHealth.DEGRADED: ("Degraded", "#d97706"),
    PreviewRuntimeHealth.UNHEALTHY: ("Unhealthy", "#f43f5e"),
    PreviewRuntimeHealth.UNKNOWN: ("Unknown", "#6b7280"),
    PreviewRuntimeHealth.NOT_RUNNING: ("Not Running", "#6b7280"),
}


def render_preview_html(preview: PreviewWorkspace) -> str:
    """Render the dark-first, Stitch-ready HTML Preview surface for UI-11."""
    conn_label, conn_color = _STATUS_TONES[preview.connection_status]
    health_label, health_color = _HEALTH_TONES[preview.runtime_health]
    data_badge_color = "#10b981" if preview.synthetic_records_enforced else "#d97706"

    warning_html = ""
    if preview.warning_banner:
        warning_html = (
            f'<div class="warning-banner" role="alert" data-testid="preview-warning">'
            f"<strong>Notice:</strong> {escape(preview.warning_banner)}"
            f"</div>"
        )

    action_buttons_html = []
    for cap in preview.supported_actions:
        label = cap.action.value.replace("_", " ").title()
        disabled_attr = "" if cap.supported else " disabled"
        title_attr = f' title="{escape(cap.reason)}"' if cap.reason else ""
        action_buttons_html.append(
            f'<button class="btn" data-action="{escape(cap.action.value)}"{disabled_attr}{title_attr}>'
            f"{escape(label)}</button>"
        )

    viewport_presets = [
        ("desktop", "Desktop 1440x900"),
        ("tablet", "Tablet 768x1024"),
        ("mobile", "Mobile 390x844"),
    ]
    viewport_btns = "".join(
        f'<button class="pill{" active" if preview.viewport.preset.value == key else ""}" '
        f'data-viewport="{key}">{label}</button>'
        for key, label in viewport_presets
    )

    if preview.is_live_iframe_eligible and preview.preview_url:
        stage_html = (
            f'<div class="viewport-frame" style="max-width:{preview.viewport.width_px}px;">'
            f'<iframe src="{escape(preview.preview_url)}" '
            f'title="Live preview of {escape(preview.project_name)}" '
            f'sandbox="allow-scripts allow-same-origin allow-forms" '
            f'style="width:100%;height:{min(preview.viewport.height_px, 680)}px;border:0;background:#ffffff;border-radius:8px;">'
            f"</iframe></div>"
        )
    else:
        stage_html = (
            '<div class="unavailable-stage" data-testid="preview-unavailable-stage">'
            "<h3>Live Application Surface Not Active</h3>"
            f"<p>{escape(preview.warning_banner or 'No live application runtime is connected.')}</p>"
            '<p class="muted">ENVIOR never renders a static screenshot as a live running product.</p>'
            "</div>"
        )

    if preview.runtime_errors:
        errors_html = "".join(
            f'<div class="error-row">'
            f'<span class="mono" style="color:#f43f5e;">[{escape(e.severity.upper())}]</span> '
            f'<span class="mono">{escape(e.source)}</span> — {escape(e.message)}'
            f"</div>"
            for e in preview.runtime_errors
        )
    else:
        errors_html = '<div class="muted">No runtime errors reported.</div>'

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR Preview — {escape(preview.project_name)}</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
    }}
    body {{
      margin: 0;
      padding: 24px;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    .shell {{ max-width: 1280px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }}
    .card {{ background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: 12px; padding: 18px; }}
    .header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; }}
    .meta-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }}
    .meta-item {{ background: var(--bg-elevated); border: 1px solid var(--border-subtle); border-radius: 8px; padding: 10px 12px; }}
    .label {{ font-size: 11px; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 0.04em; }}
    .value {{ font-size: 13px; margin-top: 4px; }}
    .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }}
    .badge {{ display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: var(--bg-elevated); border: 1px solid var(--border-subtle); }}
    .warning-banner {{ background: rgba(217, 119, 6, 0.14); border: 1px solid var(--amber); color: var(--text-primary); border-radius: 10px; padding: 12px 14px; font-size: 13px; }}
    .toolbar {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; }}
    .btn, .pill {{ background: var(--bg-elevated); color: var(--text-primary); border: 1px solid var(--border-subtle); border-radius: 8px; padding: 6px 12px; font-size: 12px; cursor: pointer; }}
    .pill.active {{ background: var(--accent); border-color: var(--accent); }}
    .btn:disabled {{ opacity: 0.45; cursor: not-allowed; }}
    .viewport-frame {{ margin: 0 auto; border: 1px solid var(--border-subtle); border-radius: 10px; padding: 8px; background: var(--bg-elevated); }}
    .unavailable-stage {{ text-align: center; padding: 48px 24px; border: 1px dashed var(--border-subtle); border-radius: 10px; background: var(--bg-elevated); }}
    .error-row {{ padding: 8px 10px; border-radius: 8px; background: var(--bg-elevated); border: 1px solid var(--border-subtle); margin-top: 8px; font-size: 12px; }}
    .muted {{ color: var(--text-muted); font-size: 12px; }}
  </style>
</head>
<body>
  <main class="shell">
    <section class="card header">
      <div>
        <h1 style="margin:0;font-size:18px;">Preview — {escape(preview.project_name)}</h1>
        <div class="muted mono">{escape(preview.project_id)} · mode={escape(preview.experience_mode.value)}</div>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        <span class="badge" style="color:{conn_color};">{escape(conn_label)}</span>
        <span class="badge" style="color:{health_color};">Health: {escape(health_label)}</span>
        <span class="badge" style="color:{data_badge_color};">Data: {escape(preview.data_mode.value)}</span>
      </div>
    </section>

    {warning_html}

    <section class="card meta-grid">
      <div class="meta-item">
        <div class="label">Environment &amp; URL</div>
        <div class="value">{escape(preview.environment_label)}</div>
        <div class="mono muted">{escape(preview.preview_url or "No active URL")}</div>
      </div>
      <div class="meta-item">
        <div class="label">Build / Version</div>
        <div class="value mono">{escape(preview.build_info.build_id)} ({escape(preview.build_info.version)})</div>
        <div class="muted mono">Last successful: {escape(preview.build_info.last_successful_build_id or "none")}</div>
      </div>
      <div class="meta-item">
        <div class="label">Auth Context</div>
        <div class="value">{escape(preview.auth_context.actor_label)} ({escape(preview.auth_context.role)})</div>
        <div class="muted mono">{escape(preview.auth_context.auth_scheme)} · synthetic={str(preview.auth_context.synthetic_identity).lower()}</div>
      </div>
      <div class="meta-item">
        <div class="label">Data Safety Policy</div>
        <div class="value">{"Synthetic records enforced" if preview.synthetic_records_enforced else "Authorized non-synthetic environment"}</div>
        <div class="muted mono">guard={str(preview.sensitive_data_guard_active).lower()}</div>
      </div>
    </section>

    <section class="card">
      <div class="toolbar">
        <div style="display:flex;gap:8px;flex-wrap:wrap;">{viewport_btns}</div>
        <div class="mono muted">{preview.viewport.width_px}x{preview.viewport.height_px} ({escape(preview.viewport.orientation.value)})</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">{"".join(action_buttons_html)}</div>
      </div>
      <div style="margin-top:14px;">
        {stage_html}
      </div>
    </section>

    <section class="card">
      <div class="label">Runtime Health &amp; Errors ({len(preview.runtime_errors)})</div>
      {errors_html}
    </section>
  </main>
</body>
</html>"""
