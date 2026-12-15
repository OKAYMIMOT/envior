"""UI-05 Home / Portfolio & UI-06 Project Workspace Shell data models.

Reuses ENVIOR's canonical ProjectLifecycleState and FoundryHome models so
Guided, Builder, and Expert modes share a single evidence-honest source of truth.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

from packages.common_models.project_state import ProjectLifecycleState


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


class VerificationRollupStatus(StrEnum):
    """Truthful verification status — NOT_RUN is never reported as PASS."""

    PASS = "PASS"
    FAIL = "FAIL"
    PARTIAL = "PARTIAL"
    NOT_RUN = "NOT_RUN"


class ActionPriority(StrEnum):
    """Priority tier for deterministic suggested next actions."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class NoticeSeverity(StrEnum):
    """Severity level for system notices surfaced on Home / Portfolio."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class ProjectWorkspaceTab(StrEnum):
    """Canonical tabs for the UI-06 Project Workspace Shell (Spec Section 7)."""

    OVERVIEW = "overview"
    REQUIREMENTS = "requirements"
    BLUEPRINT = "blueprint"
    WORKSHOP = "workshop"
    PREVIEW = "preview"
    VERIFICATION = "verification"
    HISTORY = "history"
    SETTINGS = "settings"


class SuggestedNextAction(BaseModel):
    """Evidence-backed recommended next action for a project or portfolio."""

    action_id: str = Field(min_length=1, max_length=128)
    project_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=255)
    rationale: str = Field(min_length=1, max_length=512)
    evidence_ref: str = Field(default="canonical_event_log", max_length=255)
    priority: ActionPriority = ActionPriority.MEDIUM
    target_tab: ProjectWorkspaceTab = ProjectWorkspaceTab.OVERVIEW
    supported: bool = True
    disabled_reason: str | None = None

    @model_validator(mode="after")
    def _check_disabled_reason(self) -> SuggestedNextAction:
        if not self.supported and not (self.disabled_reason and self.disabled_reason.strip()):
            raise ValueError("Unsupported actions must include a clear disabled_reason.")
        return self


class SystemNotice(BaseModel):
    """Operational notice surfaced on the Home / Portfolio view."""

    notice_id: str = Field(min_length=1, max_length=128)
    severity: NoticeSeverity = NoticeSeverity.INFO
    title: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=512)
    source: str = Field(default="control_plane", max_length=128)
    created_at: str = Field(default_factory=_utcnow_iso)
    dismissible: bool = True


class RecentDecisionItem(BaseModel):
    """Recorded approval decision or verified milestone surfaced on Home."""

    decision_id: str = Field(min_length=1, max_length=128)
    project_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=255)
    outcome: str = Field(min_length=1, max_length=64)
    actor: str = Field(default="system", max_length=128)
    decided_at: str = Field(default_factory=_utcnow_iso)
    evidence_ref: str = Field(default="", max_length=512)


class VerificationSummary(BaseModel):
    """Truthful pass/fail/not-run verification rollup (Spec 7.1)."""

    passed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    not_run: int = Field(default=0, ge=0)
    unverified: int = Field(default=0, ge=0)
    overall_status: VerificationRollupStatus = VerificationRollupStatus.NOT_RUN

    @model_validator(mode="after")
    def _derive_overall_status(self) -> VerificationSummary:
        if self.failed > 0:
            self.overall_status = VerificationRollupStatus.FAIL
        elif self.passed > 0 and self.not_run == 0 and self.unverified == 0:
            self.overall_status = VerificationRollupStatus.PASS
        elif self.passed > 0:
            self.overall_status = VerificationRollupStatus.PARTIAL
        else:
            self.overall_status = VerificationRollupStatus.NOT_RUN
        return self


class ProgressCalculation(BaseModel):
    """Explainable milestone/requirement progress (never arbitrary percentages)."""

    completed_units: int = Field(default=0, ge=0)
    total_units: int = Field(default=0, ge=0)
    percent: float | None = Field(default=None, ge=0.0, le=100.0)
    formula_explanation: str = Field(min_length=1, max_length=512)
    source: str = Field(default="requirements_and_milestones", max_length=64)

    @model_validator(mode="after")
    def _derive_percent(self) -> ProgressCalculation:
        if self.total_units == 0:
            self.percent = None
            self.source = "unreported"
        else:
            clamped = min(self.completed_units, self.total_units)
            self.percent = round((clamped / self.total_units) * 100.0, 1)
        return self


class PortfolioProjectCard(BaseModel):
    """Single project entry in the UI-05 Home / Portfolio overview."""

    project_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    slug: str = Field(default="", max_length=128)
    description: str = Field(default="", max_length=1024)
    lifecycle_state: ProjectLifecycleState = ProjectLifecycleState.DRAFT
    health_status: str = Field(default="healthy", max_length=64)
    active_runs_count: int = Field(default=0, ge=0)
    open_blockers_count: int = Field(default=0, ge=0)
    pending_approvals_count: int = Field(default=0, ge=0)
    verification: VerificationSummary = Field(default_factory=VerificationSummary)
    progress: ProgressCalculation = Field(
        default_factory=lambda: ProgressCalculation(
            completed_units=0,
            total_units=0,
            formula_explanation="No requirements or milestones recorded yet.",
        )
    )
    last_activity_at: str = Field(default_factory=_utcnow_iso)
    next_recommended_action: SuggestedNextAction | None = None
    workspace_route: str = Field(default="", max_length=255)
    is_simulated: bool = False


class HomePortfolioSnapshot(BaseModel):
    """Complete UI-05 Home / Portfolio read model (Spec Section 3.1)."""

    projects: list[PortfolioProjectCard] = Field(default_factory=list)
    total_projects: int = Field(default=0, ge=0)
    active_runs_count: int = Field(default=0, ge=0)
    open_blockers_count: int = Field(default=0, ge=0)
    pending_approvals_count: int = Field(default=0, ge=0)
    suggested_next_actions: list[SuggestedNextAction] = Field(default_factory=list)
    system_notices: list[SystemNotice] = Field(default_factory=list)
    recent_decisions: list[RecentDecisionItem] = Field(default_factory=list)
    has_simulated_data: bool = False
    generated_at: str = Field(default_factory=_utcnow_iso)


class ProjectWorkspaceTabSpec(BaseModel):
    """Metadata and availability for a single UI-06 Project Workspace tab."""

    tab: ProjectWorkspaceTab
    label: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=255)
    available: bool = True
    unavailable_reason: str | None = None
    badge_count: int = Field(default=0, ge=0)
    badge_tone: str = Field(default="default", max_length=32)
    min_mode: str = Field(default="guided", max_length=32)
    canonical_route: str = Field(min_length=1, max_length=255)


class ProjectWorkspaceShellSnapshot(BaseModel):
    """Complete UI-06 Project Workspace Shell read model (Spec Section 7 & 7.1)."""

    project_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    purpose: str = Field(default="", max_length=1024)
    lifecycle_state: ProjectLifecycleState = ProjectLifecycleState.DRAFT
    current_version: str = Field(default="v0.1.0-draft", max_length=64)
    active_tab: ProjectWorkspaceTab = ProjectWorkspaceTab.OVERVIEW
    tabs: list[ProjectWorkspaceTabSpec] = Field(default_factory=list)
    brief_summary: str = Field(default="", max_length=1024)
    success_criteria: list[str] = Field(default_factory=list)
    progress: ProgressCalculation
    active_blockers_count: int = Field(default=0, ge=0)
    pending_approvals_count: int = Field(default=0, ge=0)
    build_status: str = Field(default="not_started", max_length=64)
    verification: VerificationSummary = Field(default_factory=VerificationSummary)
    recent_activity_count: int = Field(default=0, ge=0)
    next_recommended_action: SuggestedNextAction | None = None
    experience_mode: str = Field(default="guided", max_length=32)
    canonical_event_count: int = Field(default=0, ge=0)
    is_simulated: bool = False
    generated_at: str = Field(default_factory=_utcnow_iso)


class ProjectWorkspaceTabUpdateRequest(BaseModel):
    """Request to switch the active tab in the Project Workspace Shell."""

    active_tab: ProjectWorkspaceTab
    experience_mode: str | None = Field(default=None, max_length=32)
