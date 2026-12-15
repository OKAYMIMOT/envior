"""P6-02 — Guided, Builder, and Expert Experience Modes Data Models.

Defines canonical Pydantic v2 models for ENVIOR's three unified experience modes
so non-technical users and advanced engineers operate on the same project state,
RBAC permissions, workflow context, and live backend connectivity without
creating separate products.

Reuses P6-01 ExperienceMode/DisclosureLevel, P1-05 ProjectLifecycleState, and
canonical RBAC Role/Permission models.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.project_state import ProjectLifecycleState
from packages.common_models.rbac import Permission, Role
from packages.common_models.ux_information_architecture import (
    DisclosureLevel,
    ExperienceMode,
)


class ModeFeatureId(StrEnum):
    """Canonical feature identifiers progressively disclosed across modes."""

    # Guided mode features
    PLAIN_LANGUAGE_INTAKE = "plain_language_intake"
    RECOMMENDED_DEFAULTS = "recommended_defaults"
    CONSEQUENTIAL_CHOICES = "consequential_choices"
    APPROVALS_AND_PROGRESS = "approvals_and_progress"

    # Builder mode features
    REQUIREMENTS_EDITOR = "requirements_editor"
    ARCHITECTURE_WORKSPACE = "architecture_workspace"
    CAPABILITY_CATALOG = "capability_catalog"
    TASK_PLANNER = "task_planner"
    LIVE_PREVIEWS = "live_previews"
    VERIFICATION_EVIDENCE = "verification_evidence"

    # Expert mode features
    RAW_LOGS = "raw_logs"
    DISTRIBUTED_TRACES = "distributed_traces"
    MODEL_ROUTING = "model_routing"
    RUNTIME_CONFIGURATION = "runtime_configuration"
    API_DETAILS = "api_details"
    ADVANCED_CONTROLS = "advanced_controls"


class BackendConnectivityStatus(StrEnum):
    """Live connectivity state of a backend API surface."""

    CONNECTED = "connected"
    DEGRADED = "degraded"
    DISCONNECTED = "disconnected"
    UNCONFIGURED = "unconfigured"


class BackendFeatureBinding(BaseModel):
    """Maps a UX feature to its authoritative backend route and RBAC permission."""

    model_config = ConfigDict(frozen=True)

    feature_id: ModeFeatureId
    label: str = Field(min_length=1)
    description: str = Field(min_length=1)
    category: ExperienceMode
    min_mode: ExperienceMode
    api_endpoint: str = Field(min_length=1)
    required_permission: Permission
    requires_project_membership: bool = True


class RecommendedDefault(BaseModel):
    """Plain-language default applied automatically in Guided mode."""

    model_config = ConfigDict(frozen=True)

    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    value: str = Field(min_length=1)
    rationale: str = Field(min_length=1)


class ConsequentialChoice(BaseModel):
    """High-impact user choice surfaced in Guided mode without technical overload."""

    model_config = ConfigDict(frozen=True)

    choice_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    plain_language_prompt: str = Field(min_length=1)
    options: list[str] = Field(min_length=2)
    recommended_default: str = Field(min_length=1)
    selected_value: str | None = None


class ModeProfile(BaseModel):
    """Authoritative configuration for Guided, Builder, or Expert mode."""

    model_config = ConfigDict(frozen=True)

    mode: ExperienceMode
    label: str = Field(min_length=1)
    subtitle: str = Field(min_length=1)
    audience: str = Field(min_length=1)
    disclosure_level: DisclosureLevel
    visible_screens: list[str] = Field(min_length=1)
    features: list[ModeFeatureId] = Field(min_length=1)
    max_consequential_choices: int | None = None


class WorkflowContextDraft(BaseModel):
    """User input and workflow context preserved verbatim across mode switches."""

    active_screen_id: str = "overview"
    active_journey_id: str | None = None
    intake_prompt: str = ""
    project_name: str = ""
    project_slug: str = ""
    selected_choices: dict[str, str] = Field(default_factory=dict)
    pending_approval_ids: list[str] = Field(default_factory=list)
    unsaved_form_fields: dict[str, Any] = Field(default_factory=dict)
    selected_environment_id: str | None = None
    notes: str = ""


class FeatureAvailability(BaseModel):
    """Truthful runtime availability of a single feature in the active mode."""

    model_config = ConfigDict(frozen=True)

    feature_id: ModeFeatureId
    label: str
    description: str
    category: ExperienceMode
    api_endpoint: str
    required_permission: Permission
    visible_in_mode: bool
    permitted: bool
    backend_connected: bool
    available: bool
    unavailable_reason: str | None = None


class ModeSwitchRecord(BaseModel):
    """Audit record of a mode switch proving context preservation."""

    model_config = ConfigDict(frozen=True)

    from_mode: ExperienceMode
    to_mode: ExperienceMode
    switched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    context_checksum: str = Field(min_length=1)


class ModeSessionState(BaseModel):
    """Canonical project-scoped UX session shared across Guided, Builder, and Expert."""

    session_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    project_lifecycle_state: ProjectLifecycleState = ProjectLifecycleState.DRAFT
    role: Role = Role.DEVELOPER
    is_project_member: bool = True
    active_mode: ExperienceMode = ExperienceMode.GUIDED
    context: WorkflowContextDraft = Field(default_factory=WorkflowContextDraft)
    mode_switch_history: list[ModeSwitchRecord] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ModeProjection(BaseModel):
    """Mode-specific view derived from the single canonical project session."""

    session: ModeSessionState
    profile: ModeProfile
    effective_permissions: list[Permission]
    features: list[FeatureAvailability]
    available_feature_ids: list[ModeFeatureId]
    unavailable_features: list[FeatureAvailability]
    guided_defaults: list[RecommendedDefault]
    consequential_choices: list[ConsequentialChoice]
    visible_screens: list[str]
    backend_status: dict[str, BackendConnectivityStatus]
    l3_reused_capabilities: dict[str, dict[str, str]]


class ModeSwitchRequest(BaseModel):
    """Request body to switch experience mode without losing workflow context."""

    target_mode: ExperienceMode


class WorkflowContextUpdateRequest(BaseModel):
    """Partial update to user input and workflow context draft."""

    active_screen_id: str | None = None
    active_journey_id: str | None = None
    intake_prompt: str | None = None
    project_name: str | None = None
    project_slug: str | None = None
    selected_choices: dict[str, str] | None = None
    pending_approval_ids: list[str] | None = None
    unsaved_form_fields: dict[str, Any] | None = None
    selected_environment_id: str | None = None
    notes: str | None = None


class BackendConnectivityUpdateRequest(BaseModel):
    """Update live backend connectivity for a route or all routes."""

    endpoint: str = Field(min_length=1)
    status: BackendConnectivityStatus


class ModeAcceptanceAudit(BaseModel):
    """Automated verification report against all P6-02 acceptance criteria."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    shared_project_state_and_permissions: bool
    context_preserved_across_mode_switches: bool
    no_false_availability_when_backend_disconnected: bool
    guided_mode_complete: bool
    builder_mode_complete: bool
    expert_mode_complete: bool
    violations: list[str] = Field(default_factory=list)
