"""UI-11 — Preview typed data contracts.

Reuses L3-verified ENVIOR capability schemas (`instructor-data-models`,
`openai-swarm-data-models`, `qdrant-client-data-models`,
`stripe-python-api-subsystem`) for live application preview environments,
connection status, build/version identity, synthetic-by-default data modes,
sanitized auth context, runtime health/errors, browser/device viewport controls,
and truthful simulated/unavailable warnings.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class PreviewConnectionStatus(StrEnum):
    """Truthful connection state of the preview runtime."""

    CONNECTED = "connected"
    CONNECTING = "connecting"
    DEGRADED = "degraded"
    SIMULATED = "simulated"
    UNAVAILABLE = "unavailable"


class PreviewDataMode(StrEnum):
    """Data mode enforced for the preview environment (synthetic by default)."""

    SYNTHETIC = "synthetic"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class PreviewEnvironmentKind(StrEnum):
    """Underlying runtime environment hosting the preview."""

    LOCAL_SANDBOX = "local_sandbox"
    EPHEMERAL_ECS = "ephemeral_ecs"
    STAGING = "staging"
    PRODUCTION = "production"
    SIMULATED = "simulated"
    UNAVAILABLE = "unavailable"


class PreviewRuntimeHealth(StrEnum):
    """Runtime health reported by the preview environment."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"
    NOT_RUNNING = "not_running"


class PreviewViewportPreset(StrEnum):
    """Browser/device viewport presets for responsive preview inspection."""

    DESKTOP = "desktop"
    TABLET = "tablet"
    MOBILE = "mobile"
    CUSTOM = "custom"


class PreviewOrientation(StrEnum):
    """Viewport orientation."""

    LANDSCAPE = "landscape"
    PORTRAIT = "portrait"


class PreviewExperienceMode(StrEnum):
    """Progressive disclosure mode sharing one canonical preview state."""

    GUIDED = "guided"
    BUILDER = "builder"
    EXPERT = "expert"


class PreviewActionKind(StrEnum):
    """Backend preview control actions."""

    REFRESH = "refresh"
    RESTART = "restart"
    RECHECK_HEALTH = "recheck_health"


class PreviewAuthContext(BaseModel):
    """Sanitized authentication context for the preview session.

    Never stores or exposes raw credentials, API keys, or bearer tokens.
    """

    actor_label: str = Field(default="synthetic-preview-user", max_length=120)
    role: str = Field(default="viewer", max_length=80)
    auth_scheme: str = Field(default="synthetic-session", max_length=80)
    is_authenticated: bool = True
    synthetic_identity: bool = True
    scopes: list[str] = Field(default_factory=lambda: ["preview:read"])
    tenant_id: str | None = Field(default="synthetic-sandbox", max_length=120)


class PreviewBuildInfo(BaseModel):
    """Build/version identity and last successful build provenance."""

    build_id: str = Field(default="unbuilt", max_length=120)
    version: str = Field(default="0.0.0-unbuilt", max_length=120)
    commit_sha: str | None = Field(default=None, max_length=64)
    image_tag: str | None = Field(default=None, max_length=240)
    last_successful_build_id: str | None = Field(default=None, max_length=120)
    last_successful_at: str | None = None


class PreviewRuntimeError(BaseModel):
    """Recorded runtime error or health fault from the preview environment."""

    error_id: str = Field(..., min_length=1, max_length=120)
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    severity: str = Field(default="error", max_length=40)
    source: str = Field(default="runtime", max_length=120)
    message: str = Field(..., min_length=1, max_length=1000)
    http_status: int | None = Field(default=None, ge=100, le=599)


class PreviewViewportState(BaseModel):
    """Active browser/device viewport geometry."""

    preset: PreviewViewportPreset = PreviewViewportPreset.DESKTOP
    width_px: int = Field(default=1440, ge=320, le=3840)
    height_px: int = Field(default=900, ge=320, le=2160)
    orientation: PreviewOrientation = PreviewOrientation.LANDSCAPE
    scale: float = Field(default=1.0, ge=0.25, le=2.0)


class PreviewActionCapability(BaseModel):
    """Explicit backend support status for a preview control action."""

    action: PreviewActionKind
    supported: bool
    reason: str | None = None


class PreviewWorkspace(BaseModel):
    """Canonical UI-11 Preview state for a project."""

    project_id: str = Field(..., min_length=1, max_length=120)
    project_name: str = Field(default="ENVIOR Project", max_length=240)
    experience_mode: PreviewExperienceMode = PreviewExperienceMode.BUILDER
    environment_kind: PreviewEnvironmentKind = PreviewEnvironmentKind.UNAVAILABLE
    environment_label: str = Field(default="No active preview environment", max_length=200)
    preview_url: str | None = None
    is_live_iframe_eligible: bool = False
    connection_status: PreviewConnectionStatus = PreviewConnectionStatus.UNAVAILABLE
    data_mode: PreviewDataMode = PreviewDataMode.SYNTHETIC
    sensitive_data_guard_active: bool = True
    synthetic_records_enforced: bool = True
    data_mode_authorized_by: str | None = None
    data_mode_authorization_ticket: str | None = None
    auth_context: PreviewAuthContext = Field(default_factory=PreviewAuthContext)
    build_info: PreviewBuildInfo = Field(default_factory=PreviewBuildInfo)
    runtime_health: PreviewRuntimeHealth = PreviewRuntimeHealth.NOT_RUNNING
    runtime_errors: list[PreviewRuntimeError] = Field(default_factory=list)
    viewport: PreviewViewportState = Field(default_factory=PreviewViewportState)
    supported_actions: list[PreviewActionCapability] = Field(default_factory=list)
    simulated: bool = False
    unavailable_reason: str | None = (
        "No live preview runtime is attached to this project. Start a build or configure a preview endpoint."
    )
    warning_banner: str | None = (
        "Preview unavailable: no live application runtime is connected. Static screenshots are never presented as live."
    )
    refresh_count: int = Field(default=0, ge=0)
    restart_count: int = Field(default=0, ge=0)
    last_refreshed_at: str | None = None
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    reused_l3_capabilities: list[str] = Field(default_factory=list)


class ConfigurePreviewRequest(BaseModel):
    """Configure or update a project's preview environment."""

    project_name: str | None = Field(default=None, max_length=240)
    environment_kind: PreviewEnvironmentKind = PreviewEnvironmentKind.LOCAL_SANDBOX
    environment_label: str | None = Field(default=None, max_length=200)
    preview_url: str | None = Field(default=None, max_length=2000)
    connection_status: PreviewConnectionStatus = PreviewConnectionStatus.CONNECTED
    data_mode: PreviewDataMode = PreviewDataMode.SYNTHETIC
    authorized_for_real_data: bool = False
    authorization_actor: str | None = Field(default=None, max_length=120)
    authorization_ticket: str | None = Field(default=None, max_length=120)
    auth_context: PreviewAuthContext | None = None
    build_id: str = Field(default="build-local-1", max_length=120)
    version: str = Field(default="0.1.0", max_length=120)
    commit_sha: str | None = Field(default=None, max_length=64)
    image_tag: str | None = Field(default=None, max_length=240)
    last_successful_build_id: str | None = Field(default=None, max_length=120)
    last_successful_at: str | None = None
    runtime_health: PreviewRuntimeHealth = PreviewRuntimeHealth.HEALTHY
    simulated: bool = False
    unavailable_reason: str | None = Field(default=None, max_length=500)
    supports_refresh: bool = True
    supports_restart: bool = True


class UpdateViewportRequest(BaseModel):
    """Update the preview browser/device viewport preset or custom dimensions."""

    preset: PreviewViewportPreset
    width_px: int | None = Field(default=None, ge=320, le=3840)
    height_px: int | None = Field(default=None, ge=320, le=2160)
    orientation: PreviewOrientation | None = None
    scale: float | None = Field(default=None, ge=0.25, le=2.0)


class UpdateDataModeRequest(BaseModel):
    """Server-enforced request to change preview data mode."""

    data_mode: PreviewDataMode
    authorized_for_real_data: bool = False
    actor: str = Field(..., min_length=1, max_length=120)
    authorization_ticket: str | None = Field(default=None, max_length=120)


class PreviewActionRequest(BaseModel):
    """Invoke a supported preview lifecycle action."""

    action: PreviewActionKind
    actor: str = Field(default="operator", max_length=120)


class RecordRuntimeErrorRequest(BaseModel):
    """Record a runtime error observed in the preview environment."""

    severity: str = Field(default="error", max_length=40)
    source: str = Field(default="runtime", max_length=120)
    message: str = Field(..., min_length=1, max_length=1000)
    http_status: int | None = Field(default=None, ge=100, le=599)
    degrade_health: bool = True
