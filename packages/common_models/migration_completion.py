"""Data models for UI-24 Migration Completion, Legacy Route Disposition & Release Sign-Off."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.ux_information_architecture import (
    RouteMigrationDisposition,
    TargetDestination,
)


class ParityStatus(StrEnum):
    """Independent parity verification state for a migrated legacy route."""

    NOT_RUN = "not_run"
    PASSED = "passed"
    FAILED = "failed"
    WAIVED = "waived"


class LegacyRouteLifecycleState(StrEnum):
    """Reversible migration lifecycle state for a legacy route."""

    ACTIVE_LEGACY = "active_legacy"
    REDIRECT_WITH_COMPAT = "redirect_with_compat"
    FEATURE_FLAGGED_RETIREMENT = "feature_flagged_retirement"
    RETIRED = "retired"


class CapabilityMaturityTag(StrEnum):
    """Honest capability matrix status per ENVIOR UI/UX Master Spec §20."""

    FUNCTIONAL = "functional"
    PARTIAL = "partial"
    SIMULATED = "simulated"
    BLOCKED = "blocked"
    PLANNED = "planned"


class DoDCriterionStatus(StrEnum):
    """Verification state for a Master Spec §19 Definition of Done criterion."""

    NOT_RUN = "not_run"
    PASSED = "passed"
    FAILED = "failed"


class SignOffDecision(StrEnum):
    """Release sign-off state for the UI/UX incremental migration."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    ROLLED_BACK = "rolled_back"


class LegacyRouteDispositionRecord(BaseModel):
    """Tracks migration disposition, parity evidence, feature flag, and lifecycle of a legacy route."""

    model_config = ConfigDict(frozen=True)

    route_id: str = Field(min_length=1)
    legacy_route: str = Field(min_length=1)
    surface_type: str = Field(pattern="^(dashboard_hash|server_ui)$")
    current_label: str = Field(min_length=1)
    target_destination: TargetDestination
    target_subview: str = Field(min_length=1)
    canonical_route: str = Field(min_length=1)
    canonical_screen_id: str = Field(min_length=1)
    deep_link_pattern: str = Field(min_length=1)
    disposition: RouteMigrationDisposition
    lifecycle_state: LegacyRouteLifecycleState = LegacyRouteLifecycleState.ACTIVE_LEGACY
    parity_status: ParityStatus = ParityStatus.NOT_RUN
    parity_evidence_ref: str | None = None
    feature_flag_key: str = Field(min_length=1)
    feature_flag_enabled: bool = False
    deep_link_compatible: bool = True
    rollback_supported: bool = True
    migration_notes: str = Field(min_length=1)
    updated_at: datetime | None = None
    updated_by: str | None = None


class DeepLinkResolutionResult(BaseModel):
    """Result of resolving a legacy route + optional query params into its canonical destination."""

    model_config = ConfigDict(frozen=True)

    route_id: str
    legacy_route: str
    canonical_route: str
    resolved_url: str
    target_destination: TargetDestination
    disposition: RouteMigrationDisposition
    lifecycle_state: LegacyRouteLifecycleState
    parity_status: ParityStatus
    feature_flag_key: str
    compat_shim_active: bool
    preserved_query_params: dict[str, str] = Field(default_factory=dict)


class DefinitionOfDoneItem(BaseModel):
    """Single Master Spec §19 Definition of Done verification criterion."""

    model_config = ConfigDict(frozen=True)

    dod_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    owner_pr: str = Field(min_length=1)
    status: DoDCriterionStatus = DoDCriterionStatus.NOT_RUN
    evidence_ref: str | None = None
    notes: str = ""
    updated_at: datetime | None = None
    updated_by: str | None = None


class CapabilityMatrixEntry(BaseModel):
    """Honest capability matrix entry for a UI vertical slice (UI-01..UI-24)."""

    model_config = ConfigDict(frozen=True)

    pr_code: str = Field(min_length=1)
    title: str = Field(min_length=1)
    destination: str = Field(min_length=1)
    canonical_route: str = Field(min_length=1)
    status: CapabilityMaturityTag
    backend_contract: str = Field(min_length=1)
    notes: str = ""


class ReleaseSignOffAuditEvent(BaseModel):
    """Immutable audit record for lifecycle transitions and release sign-off actions."""

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(min_length=1)
    action: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    role: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    outcome: str = Field(min_length=1)
    rationale: str = ""
    timestamp: datetime


class ReleaseSignOffState(BaseModel):
    """Release sign-off gate status and immutable audit trail for UI-24."""

    model_config = ConfigDict(frozen=True)

    release_version: str = "2.4.0-ui-migration"
    pr_code: str = "UI-24"
    decision: SignOffDecision = SignOffDecision.PENDING
    eligible_for_signoff: bool = False
    blocking_reasons: list[str] = Field(default_factory=list)
    signed_off_by: str | None = None
    signed_off_at: datetime | None = None
    rollback_plan: str = (
        "Disable per-route Unleash feature flags (envior.ui.route.<route_id>.canonical) "
        "and restore lifecycle_state to ACTIVE_LEGACY or REDIRECT_WITH_COMPAT; zero database "
        "schema changes or destructive route deletions are performed."
    )
    audit_trail: list[ReleaseSignOffAuditEvent] = Field(default_factory=list)


class MigrationCompletionSummary(BaseModel):
    """Aggregate KPIs and gate status for UI-24 Migration Completion & Release Sign-Off."""

    model_config = ConfigDict(frozen=True)

    pr_code: str = "UI-24"
    total_legacy_routes: int = Field(ge=0)
    dashboard_routes_total: int = Field(ge=0)
    server_ui_routes_total: int = Field(ge=0)
    parity_passed_count: int = Field(ge=0)
    parity_not_run_count: int = Field(ge=0)
    parity_failed_count: int = Field(ge=0)
    routes_by_lifecycle: dict[str, int] = Field(default_factory=dict)
    dod_passed_count: int = Field(ge=0)
    dod_total_count: int = Field(ge=0)
    capability_matrix_counts: dict[str, int] = Field(default_factory=dict)
    eligible_for_signoff: bool = False
    blocking_reasons: list[str] = Field(default_factory=list)
    release_signoff: ReleaseSignOffState
    l3_reused_capabilities: dict[str, dict[str, str]]
