"""Pydantic v2 data contracts for UI-08 — Requirements & Traceability.

Reuses canonical ENVIOR models from ``packages.common_models.project_contract``
and ``packages.common_models.ux_design_tokens`` so Guided, Builder, and Expert
modes operate on one authoritative source of truth.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from packages.common_models.project_contract import (
    AcceptanceStatus,
    RequirementPriority,
    RequirementTraceLinks,
)
from packages.common_models.ux_design_tokens import StatusKind


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


class RequirementCategory(StrEnum):
    """Canonical requirement categories (UI/UX Master Spec Section 6.3)."""

    FUNCTIONAL = "functional"
    NON_FUNCTIONAL = "non_functional"
    SECURITY = "security"
    DATA = "data"
    UX = "ux"
    INTEGRATION = "integration"
    OPERATIONAL = "operational"
    CONSTRAINT = "constraint"


class RequirementLifecycleStatus(StrEnum):
    """Canonical requirement lifecycle states (UI/UX Master Spec Section 6.3)."""

    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    IN_PROGRESS = "in_progress"
    IMPLEMENTED = "implemented"
    VERIFIED = "verified"
    BLOCKED = "blocked"
    WAIVED = "waived"
    REJECTED = "rejected"


class ImpactSeverity(StrEnum):
    """Severity of downstream change impact when a requirement changes."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AcceptanceCriterionItem(BaseModel):
    """Structured, testable acceptance criterion with linked evidence."""

    id: str = Field(default_factory=lambda: _new_id("ac"), min_length=1)
    description: str = Field(..., min_length=1)
    status: AcceptanceStatus = AcceptanceStatus.NOT_RUN
    evidence_ids: list[str] = Field(default_factory=list)
    notes: str = Field(default="")


class RequirementChangeEvent(BaseModel):
    """Immutable audit record of a change to a requirement."""

    event_id: str = Field(default_factory=lambda: _new_id("chg"), min_length=1)
    revision: int = Field(..., ge=1)
    timestamp: datetime = Field(default_factory=_utcnow)
    actor: str = Field(default="system", min_length=1)
    summary: str = Field(..., min_length=1)
    changed_fields: list[str] = Field(default_factory=list)


class TraceabilityLinks(RequirementTraceLinks):
    """Extended requirement-to-design-to-code-to-test-to-evidence links."""

    blueprint_node_ids: list[str] = Field(default_factory=list)


class RequirementRecord(BaseModel):
    """Authoritative requirement entity for UI-08 Requirements & Traceability."""

    id: str = Field(default_factory=lambda: _new_id("req"), min_length=1)
    project_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str = Field(default="")
    rationale: str = Field(default="")
    category: RequirementCategory = RequirementCategory.FUNCTIONAL
    priority: RequirementPriority = RequirementPriority.MUST
    source: str = Field(default="project_brief", min_length=1)
    status: RequirementLifecycleStatus = RequirementLifecycleStatus.PROPOSED
    ui_status: StatusKind = StatusKind.WAITING_FOR_APPROVAL
    blocked_reason: str = Field(default="")
    owner: str = Field(default="unassigned")
    tags: list[str] = Field(default_factory=list)
    dependency_ids: list[str] = Field(default_factory=list)
    acceptance_criteria: list[AcceptanceCriterionItem] = Field(default_factory=list)
    links: TraceabilityLinks = Field(default_factory=TraceabilityLinks)
    revision: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    change_history: list[RequirementChangeEvent] = Field(default_factory=list)


class RequirementCreateRequest(BaseModel):
    """Payload to create a new requirement in a project."""

    id: str | None = None
    title: str = Field(..., min_length=1)
    description: str = Field(default="")
    rationale: str = Field(default="")
    category: RequirementCategory = RequirementCategory.FUNCTIONAL
    priority: RequirementPriority = RequirementPriority.MUST
    source: str = Field(default="project_brief", min_length=1)
    status: RequirementLifecycleStatus = RequirementLifecycleStatus.PROPOSED
    blocked_reason: str = Field(default="")
    owner: str = Field(default="unassigned")
    tags: list[str] = Field(default_factory=list)
    dependency_ids: list[str] = Field(default_factory=list)
    acceptance_criteria: list[AcceptanceCriterionItem] = Field(default_factory=list)
    links: TraceabilityLinks = Field(default_factory=TraceabilityLinks)
    actor: str = Field(default="engineer", min_length=1)


class RequirementUpdateRequest(BaseModel):
    """Partial update payload for an existing requirement."""

    title: str | None = Field(default=None, min_length=1)
    description: str | None = None
    rationale: str | None = None
    category: RequirementCategory | None = None
    priority: RequirementPriority | None = None
    source: str | None = None
    status: RequirementLifecycleStatus | None = None
    blocked_reason: str | None = None
    owner: str | None = None
    tags: list[str] | None = None
    dependency_ids: list[str] | None = None
    acceptance_criteria: list[AcceptanceCriterionItem] | None = None
    links: TraceabilityLinks | None = None
    actor: str = Field(default="engineer", min_length=1)
    change_summary: str = Field(default="Updated requirement", min_length=1)


class TraceabilityMatrixRow(BaseModel):
    """Single row in the requirement-to-design-to-code-to-test-to-evidence matrix."""

    requirement_id: str
    title: str
    category: RequirementCategory
    priority: RequirementPriority
    status: RequirementLifecycleStatus
    ui_status: StatusKind
    design_links_count: int = 0
    blueprint_nodes_count: int = 0
    code_refs_count: int = 0
    test_refs_count: int = 0
    evidence_count: int = 0
    acceptance_passed: int = 0
    acceptance_total: int = 0
    can_verify: bool = False
    verification_blockers: list[str] = Field(default_factory=list)
    traceability_gaps: list[str] = Field(default_factory=list)
    fully_traced: bool = False


class RequirementsSummary(BaseModel):
    """Truthful aggregate counts for a project's requirements (never fabricated)."""

    project_id: str
    total: int = 0
    verified_count: int = 0
    unverified_count: int = 0
    blocked_count: int = 0
    in_progress_count: int = 0
    proposed_count: int = 0
    accepted_count: int = 0
    implemented_unverified_count: int = 0
    waived_count: int = 0
    rejected_count: int = 0
    fully_traced_count: int = 0
    traceability_coverage_pct: float = 0.0
    source_of_truth: str = "control_plane_requirements_store"
    last_checked_at: datetime = Field(default_factory=_utcnow)


class RequirementsListResponse(BaseModel):
    """Searchable/filterable requirements workspace response."""

    project_id: str
    summary: RequirementsSummary
    requirements: list[RequirementRecord] = Field(default_factory=list)
    traceability_matrix: list[TraceabilityMatrixRow] = Field(default_factory=list)


class ChangeImpactReport(BaseModel):
    """Deterministic downstream change-impact analysis for a requirement edit."""

    project_id: str
    requirement_id: str
    requirement_title: str
    proposed_change_summary: str
    severity: ImpactSeverity
    direct_dependent_requirement_ids: list[str] = Field(default_factory=list)
    transitive_dependent_requirement_ids: list[str] = Field(default_factory=list)
    affected_blueprint_node_ids: list[str] = Field(default_factory=list)
    affected_design_decision_ids: list[str] = Field(default_factory=list)
    affected_code_change_refs: list[str] = Field(default_factory=list)
    affected_test_refs: list[str] = Field(default_factory=list)
    stale_evidence_ids: list[str] = Field(default_factory=list)
    requires_reverification: bool = False
    recommended_actions: list[str] = Field(default_factory=list)
    computed_at: datetime = Field(default_factory=_utcnow)
