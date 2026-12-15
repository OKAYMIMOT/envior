"""Canonical schemas for the provenance-aware engineering knowledge graph (P2-03)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


def _utcnow() -> datetime:
    return datetime.now(UTC)


class NodeType(StrEnum):
    REPOSITORY = "repository"
    CAPABILITY = "capability"
    COMPONENT = "component"
    DEPENDENCY = "dependency"
    PROJECT = "project"
    TEST = "test"
    OUTCOME = "outcome"


class EdgeType(StrEnum):
    CONTAINS = "contains"
    PROVIDES = "provides"
    DEPENDS_ON = "depends_on"
    USES = "uses"
    VERIFIES = "verifies"
    PRODUCES = "produces"
    CONFLICTS_WITH = "conflicts_with"
    SUPERSEDES = "supersedes"
    DERIVED_FROM = "derived_from"


class ProvenanceSourceType(StrEnum):
    REPO_ANALYSIS = "repo_analysis"
    TEST_EXECUTION = "test_execution"
    SBOM = "sbom"
    LOCKFILE = "lockfile"
    MANUAL_REVIEW = "manual_review"
    MODEL_INFERENCE = "model_inference"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    MODEL_INFERRED = "model_inferred"
    STALE = "stale"
    INVALIDATED = "invalidated"


DETERMINISTIC_SOURCE_TYPES: frozenset[ProvenanceSourceType] = frozenset(
    {
        ProvenanceSourceType.REPO_ANALYSIS,
        ProvenanceSourceType.TEST_EXECUTION,
        ProvenanceSourceType.SBOM,
        ProvenanceSourceType.LOCKFILE,
        ProvenanceSourceType.MANUAL_REVIEW,
    }
)


class ProvenanceRecord(BaseModel):
    """Immutable source and commit provenance for a graph fact."""

    source_type: ProvenanceSourceType
    repository_id: str = Field(default="", max_length=128)
    source_uri: str = Field(default="", max_length=512)
    commit_sha: str = Field(default="", max_length=64)
    file_path: str = Field(default="", max_length=512)
    line_range: str = Field(default="", max_length=64)
    evidence_hash: str = Field(default="", max_length=128)
    recorded_by: str = Field(default="envior", max_length=128)
    recorded_at: datetime = Field(default_factory=_utcnow)

    @property
    def is_deterministic(self) -> bool:
        return self.source_type in DETERMINISTIC_SOURCE_TYPES


class ValidityInterval(BaseModel):
    """Time interval during which a graph relationship is considered valid."""

    valid_from: datetime = Field(default_factory=_utcnow)
    valid_until: datetime | None = None

    @model_validator(mode="after")
    def _validate_bounds(self) -> ValidityInterval:
        if self.valid_until is not None and self.valid_until < self.valid_from:
            raise ValueError("valid_until must be greater than or equal to valid_from")
        return self

    def is_active(self, at: datetime | None = None) -> bool:
        now = at or _utcnow()
        if now < self.valid_from:
            return False
        return not (self.valid_until is not None and now >= self.valid_until)


def _has_deterministic_evidence(provenance: list[ProvenanceRecord]) -> bool:
    return any(record.is_deterministic for record in provenance)


def _enforce_verification_policy(
    provenance: list[ProvenanceRecord],
    status: VerificationStatus,
) -> VerificationStatus:
    """Enforce that no graph fact is verified solely because a model inferred it."""
    if not provenance:
        if status == VerificationStatus.VERIFIED:
            raise ValueError(
                "Graph facts cannot be marked verified without deterministic source evidence."
            )
        return status

    if status == VerificationStatus.VERIFIED and not _has_deterministic_evidence(provenance):
        raise ValueError(
            "Graph facts cannot be marked verified solely from model_inference provenance."
        )

    if (
        status == VerificationStatus.UNVERIFIED
        and all(p.source_type == ProvenanceSourceType.MODEL_INFERENCE for p in provenance)
    ):
        return VerificationStatus.MODEL_INFERRED

    return status


class GraphNode(BaseModel):
    """Canonical node in the engineering knowledge graph."""

    node_id: str = Field(default_factory=lambda: str(uuid.uuid4()), min_length=1, max_length=128)
    node_type: NodeType
    name: str = Field(min_length=1, max_length=256)
    repository_id: str = Field(default="", max_length=128)
    commit_sha: str = Field(default="", max_length=64)
    provenance: list[ProvenanceRecord] = Field(default_factory=list)
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    @model_validator(mode="after")
    def _check_verification(self) -> GraphNode:
        self.verification_status = _enforce_verification_policy(
            self.provenance, self.verification_status
        )
        return self


class GraphEdge(BaseModel):
    """Canonical directed edge in the engineering knowledge graph."""

    edge_id: str = Field(default_factory=lambda: str(uuid.uuid4()), min_length=1, max_length=128)
    source_id: str = Field(min_length=1, max_length=128)
    target_id: str = Field(min_length=1, max_length=128)
    edge_type: EdgeType
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    validity: ValidityInterval = Field(default_factory=ValidityInterval)
    provenance: list[ProvenanceRecord] = Field(default_factory=list)
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    @model_validator(mode="after")
    def _check_verification(self) -> GraphEdge:
        self.verification_status = _enforce_verification_policy(
            self.provenance, self.verification_status
        )
        return self


class ImpactPath(BaseModel):
    """A single downstream impact path discovered during change impact traversal."""

    node_id: str
    node_type: NodeType
    name: str
    repository_id: str
    depth: int
    min_confidence: float
    via_edges: list[str] = Field(default_factory=list)


class ImpactReport(BaseModel):
    """Result of a change impact traversal from a starting node."""

    start_node_id: str
    max_depth: int
    impacted_nodes: list[ImpactPath] = Field(default_factory=list)
    impacted_repositories: list[str] = Field(default_factory=list)
    total_impacted: int = 0
