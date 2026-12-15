"""Canonical Pydantic v2 contracts for UI-07 — Project Brief Studio.

Reuses canonical ENVIOR project_contract enums (RequirementPriority,
ContradictionSeverity) while modeling progressive brief intake, draft
auto-save & version history, proposed requirement extraction, inferred
assumption review, contradiction/risk diagnostics, and prerequisite-gated
lifecycle actions (Research, Create Blueprint, Start Build).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from packages.common_models.project_contract import (
    ContradictionSeverity,
    RequirementPriority,
)


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


class BriefRequirementCategory(StrEnum):
    FUNCTIONAL = "functional"
    NON_FUNCTIONAL = "non_functional"
    SECURITY = "security"
    DATA = "data"
    UX = "ux"
    INTEGRATION = "integration"
    OPERATIONAL = "operational"
    CONSTRAINT = "constraint"


class BriefRequirementStatus(StrEnum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    IN_PROGRESS = "in_progress"
    IMPLEMENTED = "implemented"
    VERIFIED = "verified"
    BLOCKED = "blocked"
    WAIVED = "waived"
    REJECTED = "rejected"


class BriefRequirementSource(StrEnum):
    USER_INPUT = "user_input"
    EXTRACTED_FREEFORM = "extracted_freeform"
    INFERRED = "inferred"
    ATTACHMENT = "attachment"


class AssumptionStatus(StrEnum):
    INFERRED = "inferred"
    ACCEPTED = "accepted"
    EDITED = "edited"
    REJECTED = "rejected"


class DiagnosticKind(StrEnum):
    AMBIGUITY = "ambiguity"
    CONTRADICTION = "contradiction"
    MISSING_CONSTRAINT = "missing_constraint"
    RISK = "risk"


class BriefSaveStatus(StrEnum):
    SAVED = "saved"
    SAVING = "saving"
    UNSAVED = "unsaved"
    ERROR = "error"


class BriefActionKind(StrEnum):
    RESEARCH = "research"
    CREATE_BLUEPRINT = "create_blueprint"
    START_BUILD = "start_build"


class BriefAttachment(BaseModel):
    """Reference to a source attachment or repository link."""

    id: str = Field(default_factory=lambda: _new_id("att"))
    label: str = Field(..., min_length=1, max_length=180)
    uri: str = Field(..., min_length=1, max_length=500)
    kind: str = Field(default="repository", max_length=40)


class BriefInputs(BaseModel):
    """Progressive project brief inputs (Section 6.1).

    Only `problem_and_outcome` is required to begin; all other fields are
    optional enrichment collected progressively.
    """

    problem_and_outcome: str = Field(
        default="",
        description="Required core problem statement and intended outcome.",
    )
    intended_users: str = Field(
        default="",
        description="Intended users and operating context.",
    )
    core_workflows: list[str] = Field(
        default_factory=list,
        description="Core workflows and jobs to be done.",
    )
    required_features: list[str] = Field(
        default_factory=list,
        description="Required capabilities/features.",
    )
    explicit_exclusions: list[str] = Field(
        default_factory=list,
        description="Explicit out-of-scope exclusions.",
    )
    existing_systems: list[str] = Field(
        default_factory=list,
        description="Existing systems, repositories, data, and integrations.",
    )
    technology_constraints: list[str] = Field(
        default_factory=list,
        description="Preferred or constrained technologies.",
    )
    security_compliance: str = Field(
        default="",
        description="Security, privacy, compliance, and data residency needs.",
    )
    scale_performance: str = Field(
        default="",
        description="Expected usage, scale, performance, and availability.",
    )
    budget_and_hosting: str = Field(
        default="",
        description="Budget, model/API constraints, and hosting constraints.",
    )
    milestones: list[str] = Field(
        default_factory=list,
        description="Deadline or delivery milestones.",
    )
    success_criteria: list[str] = Field(
        default_factory=list,
        description="Definition of success and acceptance criteria.",
    )
    attachments: list[BriefAttachment] = Field(
        default_factory=list,
        description="Source attachments and repository links.",
    )
    freeform_notes: str = Field(
        default="",
        description="Free-form user notes eligible for structured extraction.",
    )


class RequirementChangeEntry(BaseModel):
    """Audit trail entry for a requirement modification."""

    timestamp: str = Field(default_factory=_utcnow_iso)
    actor: str = Field(default="user")
    summary: str = Field(..., min_length=1)


class BriefRequirement(BaseModel):
    """Structured requirement contract (Section 6.3)."""

    id: str = Field(default_factory=lambda: _new_id("req"))
    description: str = Field(..., min_length=1)
    rationale: str = Field(default="")
    category: BriefRequirementCategory = BriefRequirementCategory.FUNCTIONAL
    priority: RequirementPriority = RequirementPriority.MUST
    source: BriefRequirementSource = BriefRequirementSource.USER_INPUT
    acceptance_criteria: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    status: BriefRequirementStatus = BriefRequirementStatus.PROPOSED
    evidence_links: list[str] = Field(default_factory=list)
    owner_agent: str | None = None
    change_history: list[RequirementChangeEntry] = Field(default_factory=list)


class InferredAssumption(BaseModel):
    """An assumption inferred from brief text, awaiting explicit user disposition."""

    id: str = Field(default_factory=lambda: _new_id("asm"))
    statement: str = Field(..., min_length=1)
    rationale: str = Field(default="")
    impact_area: str = Field(default="architecture")
    status: AssumptionStatus = AssumptionStatus.INFERRED
    updated_at: str = Field(default_factory=_utcnow_iso)


class BriefDiagnostic(BaseModel):
    """Ambiguity, contradiction, missing constraint, or risk surfaced in the brief."""

    id: str = Field(default_factory=lambda: _new_id("diag"))
    kind: DiagnosticKind
    severity: ContradictionSeverity = ContradictionSeverity.WARNING
    field_ref: str = Field(default="problem_and_outcome")
    message: str = Field(..., min_length=1)
    suggestion: str = Field(default="")


class BriefActionReadiness(BaseModel):
    """Prerequisite evaluation for a downstream brief action."""

    action: BriefActionKind
    label: str
    ready: bool
    missing_prerequisites: list[str] = Field(default_factory=list)
    blocking_diagnostics: list[str] = Field(default_factory=list)


class BriefVersionSnapshot(BaseModel):
    """Immutable snapshot saved on each draft update."""

    version: int = Field(..., ge=1)
    saved_at: str = Field(default_factory=_utcnow_iso)
    change_summary: str = Field(default="Draft saved")
    inputs: BriefInputs
    project_summary: str = Field(default="")


class ProjectBrief(BaseModel):
    """Complete Project Brief Studio record."""

    id: str = Field(default_factory=lambda: _new_id("brief"))
    project_id: str | None = None
    title: str = Field(..., min_length=1, max_length=180)
    version: int = Field(default=1, ge=1)
    save_status: BriefSaveStatus = BriefSaveStatus.SAVED
    inputs: BriefInputs = Field(default_factory=BriefInputs)
    project_summary: str = Field(default="")
    summary_user_edited: bool = False
    requirements: list[BriefRequirement] = Field(default_factory=list)
    assumptions: list[InferredAssumption] = Field(default_factory=list)
    diagnostics: list[BriefDiagnostic] = Field(default_factory=list)
    action_readiness: list[BriefActionReadiness] = Field(default_factory=list)
    triggered_actions: list[str] = Field(default_factory=list)
    versions: list[BriefVersionSnapshot] = Field(default_factory=list)
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class CreateBriefRequest(BaseModel):
    """Payload to create a new Project Brief draft."""

    title: str = Field(..., min_length=1, max_length=180)
    project_id: str | None = None
    inputs: BriefInputs = Field(default_factory=BriefInputs)
    project_summary: str | None = None


class UpdateBriefRequest(BaseModel):
    """Payload to auto-save or edit a Project Brief draft."""

    title: str | None = Field(default=None, min_length=1, max_length=180)
    inputs: BriefInputs | None = None
    project_summary: str | None = None
    change_summary: str = Field(default="Auto-saved draft", max_length=240)


class ExtractFreeformRequest(BaseModel):
    """Payload to extract proposed requirements and assumptions from free-form text."""

    freeform_text: str = Field(..., min_length=1)


class ReviewAssumptionRequest(BaseModel):
    """Payload to accept, edit, or reject an inferred assumption."""

    action: AssumptionStatus
    edited_statement: str | None = None


class CreateRequirementRequest(BaseModel):
    """Payload to add a structured requirement to a brief."""

    description: str = Field(..., min_length=1)
    rationale: str = Field(default="")
    category: BriefRequirementCategory = BriefRequirementCategory.FUNCTIONAL
    priority: RequirementPriority = RequirementPriority.MUST
    source: BriefRequirementSource = BriefRequirementSource.USER_INPUT
    acceptance_criteria: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    status: BriefRequirementStatus = BriefRequirementStatus.PROPOSED
    evidence_links: list[str] = Field(default_factory=list)
    owner_agent: str | None = None


class UpdateRequirementRequest(BaseModel):
    """Payload to update a requirement's status, acceptance criteria, or evidence."""

    description: str | None = None
    rationale: str | None = None
    category: BriefRequirementCategory | None = None
    priority: RequirementPriority | None = None
    acceptance_criteria: list[str] | None = None
    dependencies: list[str] | None = None
    status: BriefRequirementStatus | None = None
    evidence_links: list[str] | None = None
    owner_agent: str | None = None
    actor: str = Field(default="user")
