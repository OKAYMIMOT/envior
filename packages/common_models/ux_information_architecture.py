"""P6-01 — UX Information Architecture and User Journeys Data Models.

Defines canonical Pydantic v2 models for ENVIOR's simplified information
architecture: 10 end-to-end user journeys, task-mapped screens, single primary
actions per step, progressive disclosure layers, and consolidation rules that
eliminate redundant navigation and duplicate status surfaces.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DisclosureLevel(StrEnum):
    """Progressive disclosure tier controlling technical depth shown to the user."""

    PRIMARY = "primary"
    SECONDARY = "secondary"
    EXPERT = "expert"


class ExperienceMode(StrEnum):
    """User interaction mode aligned with Phase 6 UX architecture."""

    GUIDED = "guided"
    BUILDER = "builder"
    EXPERT = "expert"


class NavigationGroup(StrEnum):
    """Simplified top-level navigation domains removing redundant rails."""

    HOME = "home"
    BUILD = "build"
    DISCOVER = "discover"
    VERIFY = "verify"
    OPERATE = "operate"


class JourneyId(StrEnum):
    """The 10 canonical ENVIOR user journeys required by P6-01."""

    FIRST_TIME_USER = "first-time-user"
    CREATE_NEW_PROJECT = "create-new-project"
    ANALYZE_EXISTING_REPO = "analyze-existing-repository"
    EXPLORE_CATALOG = "explore-catalog-capabilities"
    APPROVE_ARCHITECTURE = "approve-architecture"
    MONITOR_AUTONOMOUS_BUILD = "monitor-autonomous-build"
    REVIEW_FAILED_VERIFICATION = "review-failed-verification"
    INSPECT_SOURCE_PROVENANCE = "inspect-source-provenance"
    EXPORT_DELIVER_PROJECT = "export-deliver-project"
    IMPROVE_ENVIOR = "improve-envior-itself"


class PrimaryAction(BaseModel):
    """Single clear primary action for a journey step."""

    model_config = ConfigDict(frozen=True)

    action_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    target_screen_id: str = Field(min_length=1)
    api_endpoint: str = Field(min_length=1)
    requires_approval: bool = False
    description: str = Field(min_length=1)


class ProgressiveDisclosureLayer(BaseModel):
    """Three-tier progressive disclosure payload for a step."""

    model_config = ConfigDict(frozen=True)

    summary: str = Field(min_length=1)
    builder_details: list[str] = Field(min_length=1)
    expert_details: list[str] = Field(min_length=1)


class JourneyStep(BaseModel):
    """A single ordered step within a user journey."""

    model_config = ConfigDict(frozen=True)

    step_id: str = Field(min_length=1)
    order: int = Field(ge=1)
    title: str = Field(min_length=1)
    user_goal: str = Field(min_length=1)
    screen_id: str = Field(min_length=1)
    primary_action: PrimaryAction
    secondary_actions: list[str] = Field(default_factory=list)
    disclosure: ProgressiveDisclosureLayer
    entry_criteria: str = Field(min_length=1)
    exit_criteria: str = Field(min_length=1)


class UserJourneyMap(BaseModel):
    """Complete journey map with strict sequential ordering and one primary action per step."""

    model_config = ConfigDict(frozen=True)

    journey_id: JourneyId
    title: str = Field(min_length=1)
    persona: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    recommended_mode: ExperienceMode
    entry_screen_id: str = Field(min_length=1)
    completion_outcome: str = Field(min_length=1)
    steps: list[JourneyStep] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_step_sequence(self) -> UserJourneyMap:
        expected_orders = list(range(1, len(self.steps) + 1))
        actual_orders = [step.order for step in self.steps]
        if actual_orders != expected_orders:
            raise ValueError(
                f"Journey '{self.journey_id.value}' step orders must be sequential "
                f"{expected_orders}, got {actual_orders}."
            )
        step_ids = [step.step_id for step in self.steps]
        if len(step_ids) != len(set(step_ids)):
            raise ValueError(f"Journey '{self.journey_id.value}' contains duplicate step_ids.")
        return self


class ScreenDefinition(BaseModel):
    """A canonical ENVIOR screen mapped to a real user task and single status surface."""

    model_config = ConfigDict(frozen=True)

    screen_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    route_hash: str = Field(min_length=2)
    nav_group: NavigationGroup
    primary_user_task: str = Field(min_length=1)
    supported_journeys: list[JourneyId] = Field(min_length=1)
    canonical_status_surface: str = Field(min_length=1)
    min_disclosure: DisclosureLevel = DisclosureLevel.PRIMARY
    api_endpoints: list[str] = Field(min_length=1)


class ConsolidationRule(BaseModel):
    """Documents a redundant navigation item or duplicate status surface removed by P6-01."""

    model_config = ConfigDict(frozen=True)

    rule_id: str = Field(min_length=1)
    legacy_surface: str = Field(min_length=1)
    surface_kind: str = Field(pattern="^(redundant_navigation|duplicate_status_surface)$")
    consolidated_into_screen_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class InformationArchitectureAudit(BaseModel):
    """Automated verification report against all P6-01 acceptance criteria."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    journey_count: int = Field(ge=0)
    screen_count: int = Field(ge=0)
    consolidation_count: int = Field(ge=0)
    single_primary_action_per_step: bool
    zero_redundant_navigation: bool
    zero_duplicate_status_surfaces: bool
    progressive_disclosure_complete: bool
    every_screen_maps_to_real_task: bool
    violations: list[str] = Field(default_factory=list)


class ProgressiveStepView(BaseModel):
    """Step representation filtered to a specific progressive disclosure level."""

    model_config = ConfigDict(frozen=True)

    step_id: str
    order: int
    title: str
    user_goal: str
    screen_id: str
    primary_action: PrimaryAction
    disclosure_level: DisclosureLevel
    summary: str
    builder_details: list[str] = Field(default_factory=list)
    expert_details: list[str] = Field(default_factory=list)


class ProgressiveJourneyView(BaseModel):
    """Journey view progressively disclosed according to the caller's depth level."""

    model_config = ConfigDict(frozen=True)

    journey_id: JourneyId
    title: str
    persona: str
    objective: str
    recommended_mode: ExperienceMode
    disclosure_level: DisclosureLevel
    steps: list[ProgressiveStepView]


class UXInformationArchitecture(BaseModel):
    """Top-level P6-01 UX Information Architecture specification."""

    model_config = ConfigDict(frozen=True)

    version: str = "1.0.0"
    l3_reused_capabilities: dict[str, dict[str, str]]
    nav_groups: list[NavigationGroup]
    screens: list[ScreenDefinition]
    journeys: list[UserJourneyMap]
    consolidation_rules: list[ConsolidationRule]
    audit: InformationArchitectureAudit


# ---------------------------------------------------------------------------
# UI-02 — Target Information Architecture & Route Map Models
# ---------------------------------------------------------------------------


class TargetDestination(StrEnum):
    """Target top-level IA destinations from ENVIOR UI/UX Master Spec §3."""

    HOME = "home"
    BUILD = "build"
    INTELLIGENCE = "intelligence"
    OBSERVATORY = "observatory"
    EVOLUTION = "evolution"
    UTILITY = "utility"  # Non-competing utility rail (settings, help, account, admin)


class RouteMigrationDisposition(StrEnum):
    """Migration disposition for an existing route/view per Master Spec §2.2."""

    KEEP = "keep"
    CONSOLIDATE = "consolidate"
    ADAPT = "adapt"
    REPLACE_AFTER_PARITY = "replace_after_parity"
    RETIRE = "retire"


class RouteMapEntry(BaseModel):
    """Maps a legacy dashboard hash route or server /ui route into the UI-02 IA."""

    model_config = ConfigDict(frozen=True)

    route_id: str = Field(min_length=1)
    legacy_route: str = Field(min_length=1)
    surface_type: str = Field(pattern="^(dashboard_hash|server_ui)$")
    current_label: str = Field(min_length=1)
    target_destination: TargetDestination
    target_subview: str = Field(min_length=1)
    canonical_route: str = Field(min_length=1)
    canonical_screen_id: str = Field(min_length=1)
    preserves_project_context: bool = True
    deep_link_pattern: str = Field(min_length=1)
    breadcrumbs: list[str] = Field(min_length=1)
    disposition: RouteMigrationDisposition
    backend_endpoints: list[str] = Field(min_length=1)
    migration_notes: str = Field(min_length=1)


class RouteMapAudit(BaseModel):
    """Automated verification report for UI-02 Information Architecture + Route Map."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    total_routes: int = Field(ge=0)
    dashboard_sections_mapped: int = Field(ge=0)
    server_ui_routes_mapped: int = Field(ge=0)
    all_five_destinations_covered: bool
    zero_unmapped_legacy_routes: bool
    zero_orphan_canonical_screens: bool
    settings_non_competing: bool
    deep_links_defined: bool
    violations: list[str] = Field(default_factory=list)


class InformationArchitectureRouteMap(BaseModel):
    """Top-level UI-02 Information Architecture and Route Map contract."""

    model_config = ConfigDict(frozen=True)

    version: str = "2.0.0"
    pr_code: str = "UI-02"
    l3_reused_capabilities: dict[str, dict[str, str]]
    primary_destinations: list[TargetDestination]
    utility_destinations: list[TargetDestination]
    routes: list[RouteMapEntry]
    audit: RouteMapAudit
