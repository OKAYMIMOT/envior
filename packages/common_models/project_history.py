"""UI-13 — Project History canonical data models.

Provides a chronological, filterable record of every consequential project event
per ENVIOR UI/UX Master Specification Section 7.7:
- Brief and requirement changes
- Blueprint revisions
- Capability / repository selections
- Agent tasks and execution runs
- Code changes and commits
- Tests and verification
- Deployments and rollbacks
- Approvals and human decisions
- Learning / evaluation records

Every event links to the relevant object and preserves actor, timestamp,
project version, and source evidence across Guided, Builder, and Expert modes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class HistoryEventCategory(StrEnum):
    """Canonical Section 7.7 categories for Project History."""

    BRIEF_REQUIREMENT = "brief_requirement"
    BLUEPRINT_REVISION = "blueprint_revision"
    CAPABILITY_SELECTION = "capability_selection"
    AGENT_EXECUTION = "agent_execution"
    CODE_COMMIT = "code_commit"
    VERIFICATION_TEST = "verification_test"
    DEPLOYMENT_ROLLBACK = "deployment_rollback"
    APPROVAL_DECISION = "approval_decision"
    LEARNING_EVALUATION = "learning_evaluation"


class HistoryExperienceMode(StrEnum):
    """Unified experience modes operating on the same canonical history data."""

    GUIDED = "guided"
    BUILDER = "builder"
    EXPERT = "expert"


class HistoryActorKind(StrEnum):
    """Classification of the actor that initiated a history event."""

    HUMAN = "human"
    AGENT = "agent"
    SYSTEM = "system"


class HistoryVerificationStatus(StrEnum):
    """Truthful verification status vocabulary (never collapses NOT_RUN/BLOCKED/WAIVED into PASS)."""

    PASS = "PASS"
    FAIL = "FAIL"
    NOT_RUN = "NOT_RUN"
    BLOCKED = "BLOCKED"
    WAIVED = "WAIVED"
    STALE = "STALE"


class HistorySortOrder(StrEnum):
    """Chronological sort direction for history queries."""

    DESC = "desc"
    ASC = "asc"


class HistoryObjectLink(BaseModel):
    """Canonical reference linking a history event to its target project object."""

    model_config = ConfigDict(frozen=True)

    object_type: str = Field(min_length=1, max_length=80)
    object_id: str = Field(min_length=1, max_length=160)
    label: str = Field(min_length=1, max_length=240)
    route_hash: str | None = Field(default=None, max_length=240)
    api_href: str | None = Field(default=None, max_length=320)


class HistoryEvidenceRef(BaseModel):
    """Immutable source-evidence attachment preserving provenance and verification state."""

    model_config = ConfigDict(frozen=True)

    evidence_id: str = Field(default_factory=lambda: f"evd-{uuid4().hex[:12]}")
    source_kind: str = Field(min_length=1, max_length=80)
    source_ref: str = Field(min_length=1, max_length=320)
    commit_sha: str | None = Field(default=None, max_length=64)
    verification_status: HistoryVerificationStatus = HistoryVerificationStatus.NOT_RUN
    content_hash: str | None = Field(default=None, max_length=128)


class ProjectHistoryEvent(BaseModel):
    """Immutable chronological history record for a project."""

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(default_factory=lambda: f"hist-{uuid4().hex[:12]}")
    project_id: str = Field(min_length=1, max_length=120)
    category: HistoryEventCategory
    title: str = Field(min_length=1, max_length=240)
    summary: str = Field(min_length=1, max_length=1600)
    actor: str = Field(min_length=1, max_length=160)
    actor_kind: HistoryActorKind = HistoryActorKind.SYSTEM
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    project_version: int = Field(ge=1)
    object_link: HistoryObjectLink
    evidence: list[HistoryEvidenceRef] = Field(default_factory=list)
    related_event_id: str | None = None
    is_reversible: bool = False
    rollback_target_version: int | None = Field(default=None, ge=1)
    provenance_hash: str | None = None
    prev_provenance_hash: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)


class RecordHistoryEventRequest(BaseModel):
    """Validated payload for appending a real project history event."""

    event_id: str | None = Field(default=None, min_length=1, max_length=120)
    category: HistoryEventCategory
    title: str = Field(min_length=1, max_length=240)
    summary: str = Field(min_length=1, max_length=1600)
    actor: str = Field(min_length=1, max_length=160)
    actor_kind: HistoryActorKind = HistoryActorKind.HUMAN
    timestamp: datetime | None = None
    project_version: int | None = Field(default=None, ge=1)
    object_link: HistoryObjectLink
    evidence: list[HistoryEvidenceRef] = Field(default_factory=list)
    related_event_id: str | None = None
    is_reversible: bool = False
    rollback_target_version: int | None = Field(default=None, ge=1)
    metadata: dict[str, str] = Field(default_factory=dict)


class HistoryFilterQuery(BaseModel):
    """Multi-facet filter criteria for querying Project History."""

    categories: list[HistoryEventCategory] = Field(default_factory=list)
    actor: str | None = None
    actor_kind: HistoryActorKind | None = None
    project_version: int | None = Field(default=None, ge=1)
    search: str | None = Field(default=None, max_length=200)
    from_timestamp: datetime | None = None
    to_timestamp: datetime | None = None
    reversible_only: bool = False
    order: HistorySortOrder = HistorySortOrder.DESC
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class ProjectHistorySummary(BaseModel):
    """Canonical Project History response projected for the requested experience mode."""

    project_id: str
    project_name: str
    mode: HistoryExperienceMode
    total_events: int = Field(ge=0)
    filtered_events: int = Field(ge=0)
    latest_project_version: int = Field(ge=0)
    latest_event_at: datetime | None = None
    hash_chain_verified: bool
    counts_by_category: dict[str, int] = Field(default_factory=dict)
    actors: list[str] = Field(default_factory=list)
    versions: list[int] = Field(default_factory=list)
    events: list[ProjectHistoryEvent] = Field(default_factory=list)
    l3_capabilities_reused: list[str] = Field(default_factory=list)


class HistoryRollbackPreview(BaseModel):
    """Truthful impact preview for rolling back a project to a prior version.

    Never executes a destructive rollback silently; reports affected events,
    whether a reversible checkpoint exists, and whether human approval is required.
    """

    project_id: str
    current_version: int = Field(ge=0)
    target_version: int = Field(ge=1)
    supported: bool
    requires_human_approval: bool = True
    reason: str
    events_after_target: list[ProjectHistoryEvent] = Field(default_factory=list)
    target_checkpoint_event: ProjectHistoryEvent | None = None
