"""Canonical versioned research object contracts for Discovery Network (PR 0.3 / PR 1.1)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, TypeVar
import uuid

from pydantic import BaseModel, Field, field_validator

SCHEMA_VERSION = "1.0.0"
SUPPORTED_SCHEMA_VERSIONS: frozenset[str] = frozenset({SCHEMA_VERSION})


class UnknownSchemaVersionError(ValueError):
    """Raised when a research record declares an unknown or unsupported schema_version."""


def is_supported_schema_version(version: str) -> bool:
    """Return True if the given schema version is supported."""
    return version in SUPPORTED_SCHEMA_VERSIONS


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


class VersionedResearchModel(BaseModel):
    """Base class for all canonical versioned research objects."""

    schema_version: str = SCHEMA_VERSION

    @field_validator("schema_version")
    @classmethod
    def _validate_schema_version(cls, v: str) -> str:
        if v not in SUPPORTED_SCHEMA_VERSIONS:
            raise UnknownSchemaVersionError(
                f"Unsupported schema_version {v!r}; supported={sorted(SUPPORTED_SCHEMA_VERSIONS)}"
            )
        return v


T = TypeVar("T", bound=VersionedResearchModel)


def migrate_research_record(
    payload: dict[str, Any],
    model_cls: type[T],
    target_version: str = SCHEMA_VERSION,
) -> T:
    """Validate and migrate a serialized research record to target_version.

    Fails safely with UnknownSchemaVersionError if either the source
    schema_version or target_version is not supported.
    """
    if target_version not in SUPPORTED_SCHEMA_VERSIONS:
        raise UnknownSchemaVersionError(
            f"Unsupported target schema_version {target_version!r}"
        )
    raw_version = payload.get("schema_version", SCHEMA_VERSION)
    if not isinstance(raw_version, str) or raw_version not in SUPPORTED_SCHEMA_VERSIONS:
        raise UnknownSchemaVersionError(
            f"Unsupported source schema_version {raw_version!r}"
        )
    migrated = dict(payload)
    migrated["schema_version"] = target_version
    return model_cls.model_validate(migrated)


class ClaimStatus(StrEnum):
    PROPOSED = "proposed"
    SUPPORTED = "supported"
    CONTESTED = "contested"
    REFUTED = "refuted"
    SUPERSEDED = "superseded"


class ProblemStatus(StrEnum):
    CANDIDATE = "candidate"
    VALIDATED = "validated"
    REJECTED = "rejected"
    ARCHIVED = "archived"


class HypothesisStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    SUPPORTED = "supported"
    FALSIFIED = "falsified"
    SUPERSEDED = "superseded"


class SourceRecord(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    source_uri: str = Field(min_length=3)
    source_type: str = Field(min_length=2)
    publisher: str = Field(default="unknown")
    retrieved_at: datetime = Field(default_factory=_utcnow)
    content_hash: str = Field(min_length=8)
    license_terms: str = Field(default="unknown")
    connector_version: str = Field(default="1.0.0")
    supersedes_id: str | None = None


class EvidenceItem(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    source_id: str = Field(min_length=1)
    excerpt: str = Field(min_length=1)
    citation_locator: str = Field(min_length=1)
    extraction_method: str = Field(default="deterministic")
    quality_score: float = Field(ge=0.0, le=1.0)
    limitations: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)


class Claim(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    statement: str = Field(min_length=5)
    evidence_ids: list[str] = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    uncertainty_note: str = Field(min_length=3)
    status: ClaimStatus = ClaimStatus.PROPOSED
    owner_service: str = Field(default="evidence")
    supersedes_id: str | None = None


class ProblemCandidate(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    title: str = Field(min_length=3)
    domain: str = Field(default="resource-recovery")
    description: str = Field(min_length=10)
    affected_groups: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(min_length=1)
    status: ProblemStatus = ProblemStatus.CANDIDATE


class Hypothesis(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    problem_id: str = Field(min_length=1)
    statement: str = Field(min_length=5)
    assumptions: list[str] = Field(min_length=1)
    predictions: list[str] = Field(min_length=1)
    competing_explanations: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    status: HypothesisStatus = HypothesisStatus.DRAFT


class ExperimentProtocol(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    hypothesis_id: str = Field(min_length=1)
    baseline_metric: str = Field(min_length=3)
    success_criteria: list[str] = Field(min_length=1)
    variables: dict[str, Any] = Field(default_factory=dict)
    requires_human_approval: bool = False


class InvestigationStatus(StrEnum):
    PLANNED = "planned"
    RUNNING = "running"
    COMPLETED = "completed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


class WorkflowStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    DEPRECATED = "deprecated"


class OpportunityStatus(StrEnum):
    IDENTIFIED = "identified"
    EVALUATED = "evaluated"
    APPROVED = "approved"
    REJECTED = "rejected"


class EngineeringRequestStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    REJECTED = "rejected"


class OutcomeStatus(StrEnum):
    PENDING = "pending"
    VERIFIED = "verified"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"


class Investigation(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    title: str = Field(min_length=3)
    problem_id: str = Field(min_length=1)
    hypothesis_ids: list[str] = Field(default_factory=list)
    protocol_ids: list[str] = Field(default_factory=list)
    status: InvestigationStatus = InvestigationStatus.PLANNED
    created_at: datetime = Field(default_factory=_utcnow)


class Workflow(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    name: str = Field(min_length=3)
    steps: list[str] = Field(min_length=1)
    domain: str = Field(default="resource-recovery")
    status: WorkflowStatus = WorkflowStatus.DRAFT
    created_at: datetime = Field(default_factory=_utcnow)


class Pattern(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    name: str = Field(min_length=3)
    description: str = Field(min_length=10)
    evidence_ids: list[str] = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    applicable_domains: list[str] = Field(default_factory=list)


class Scenario(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    title: str = Field(min_length=3)
    description: str = Field(min_length=10)
    assumptions: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    problem_id: str | None = None


class Opportunity(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    title: str = Field(min_length=3)
    problem_id: str = Field(min_length=1)
    description: str = Field(min_length=10)
    expected_impact: str = Field(min_length=3)
    confidence: float = Field(ge=0.0, le=1.0)
    status: OpportunityStatus = OpportunityStatus.IDENTIFIED


class EngineeringRequest(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    opportunity_id: str = Field(min_length=1)
    title: str = Field(min_length=3)
    specification: str = Field(min_length=10)
    acceptance_criteria: list[str] = Field(min_length=1)
    status: EngineeringRequestStatus = EngineeringRequestStatus.DRAFT
    created_at: datetime = Field(default_factory=_utcnow)


class Outcome(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    subject_id: str = Field(min_length=1)
    subject_type: str = Field(min_length=2)
    summary: str = Field(min_length=5)
    metrics: dict[str, float] = Field(default_factory=dict)
    status: OutcomeStatus = OutcomeStatus.PENDING
    recorded_at: datetime = Field(default_factory=_utcnow)


class LearningRecord(VersionedResearchModel):
    id: str = Field(default_factory=_new_id)
    outcome_id: str = Field(min_length=1)
    lesson: str = Field(min_length=5)
    actionable_recommendation: str = Field(min_length=5)
    tags: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=_utcnow)
