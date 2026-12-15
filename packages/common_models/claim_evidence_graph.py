"""Canonical schemas for P5-02 Claim and Evidence Graph.

Defines versioned Pydantic models for:
- Claim records and the 7-stage Discovery claim lifecycle
- Source nodes with provenance, separated published/captured timestamps,
  and independence origin metadata
- Source-to-claim support/challenge edges with excerpts and structured facts
- Transparent source quality & independence summaries
- Calibrated confidence/uncertainty and contradiction records
- Freshness/expiry policies and traceable research dossiers

Reuses existing ENVIOR enums/types from `packages.evidence.claims`,
`packages.evidence.source_quality`, and `packages.discovery_contracts.claim_verification`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from packages.discovery_contracts.claim_verification import ClaimStatus
from packages.evidence.claims import CitationSpan, ClaimType
from packages.evidence.source_quality import (
    ConflictOfInterestStatus,
    DirectnessLevel,
    SourceAuthorityType,
)

SCHEMA_VERSION = "1.0.0"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class ClaimLifecycleStage(StrEnum):
    """Canonical 7-stage Discovery claim lifecycle (Roadmap Section 3.9)."""

    OBSERVATION = "observation"
    SOURCE_SUPPORTED_FACT = "source_supported_fact"
    CANDIDATE_PROBLEM = "candidate_problem"
    HYPOTHESIS = "hypothesis"
    TESTED_HYPOTHESIS = "tested_hypothesis"
    VERIFIED_FINDING = "verified_finding"
    REAL_WORLD_OUTCOME = "real_world_outcome"


class EvidenceRelation(StrEnum):
    """Relationship between a source/evidence item and a claim."""

    SUPPORTS = "supports"
    CHALLENGES = "challenges"
    QUALIFIES = "qualifies"
    NEUTRAL = "neutral"


class SourceClass(StrEnum):
    """Epistemic classification of a research source."""

    PRIMARY_SOURCE = "primary_source"
    OFFICIAL_DOCUMENTATION = "official_documentation"
    PEER_REVIEWED_RESEARCH = "peer_reviewed_research"
    STANDARDS_SPEC = "standards_spec"
    VENDOR_CLAIM = "vendor_claim"
    NEWS_JOURNALISM = "news_journalism"
    COMMUNITY_REPORT = "community_report"
    INFERRED_CONCLUSION = "inferred_conclusion"


class FreshnessStatus(StrEnum):
    """Freshness classification for a claim or source."""

    FRESH = "fresh"
    EXPIRING_SOON = "expiring_soon"
    STALE = "stale"
    EXPIRED = "expired"


class ContradictionType(StrEnum):
    """Kind of contradiction detected in the claim-evidence graph."""

    SOURCE_CHALLENGE = "source_challenge"
    CROSS_CLAIM_CONFLICT = "cross_claim_conflict"


class ContradictionResolutionStatus(StrEnum):
    """Resolution state of a detected contradiction."""

    UNRESOLVED = "unresolved"
    QUALIFIED = "qualified"
    SUPERSEDED = "superseded"


class FreshnessPolicy(BaseModel):
    """Freshness and expiry policy for a claim."""

    ttl_days: int = Field(default=180, ge=1, le=3650)
    review_after_days: int = Field(default=90, ge=1, le=3650)
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_windows(self) -> FreshnessPolicy:
        if self.review_after_days > self.ttl_days:
            self.review_after_days = self.ttl_days
        return self


class StructuredFact(BaseModel):
    """Machine-checkable structured fact extracted from an evidence excerpt."""

    fact_id: str = Field(default_factory=lambda: _new_id("fact"))
    subject: str = Field(min_length=1, max_length=200)
    predicate: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=1, max_length=500)
    unit: str = Field(default="", max_length=64)
    qualifier: str = Field(default="", max_length=200)
    observed_date: str | None = None
    geography: str | None = None


class SourceQualitySummary(BaseModel):
    """Transparent summary derived from `packages.evidence.source_quality`."""

    authority_level: str
    methodology_level: str
    recency_level: str
    coi_level: str
    directness_level: str
    limitations_level: str
    quality_weight: float = Field(ge=0.0, le=1.0)
    strengths: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)


class SourceNode(BaseModel):
    """A research source node in the claim-evidence graph."""

    source_id: str = Field(default_factory=lambda: _new_id("src"))
    url: str = Field(min_length=1, max_length=2000)
    title: str = Field(min_length=1, max_length=400)
    publisher: str = Field(default="", max_length=200)
    author: str = Field(default="", max_length=200)
    source_class: SourceClass = SourceClass.OFFICIAL_DOCUMENTATION
    authority_type: SourceAuthorityType = SourceAuthorityType.UNKNOWN
    directness: DirectnessLevel = DirectnessLevel.UNKNOWN
    peer_reviewed: bool = False
    methodology_described: bool = False
    methodology_notes: str = ""
    coi_status: ConflictOfInterestStatus = ConflictOfInterestStatus.UNKNOWN
    stated_limitations: list[str] = Field(default_factory=list)
    published_at: datetime | None = None
    updated_at: datetime | None = None
    captured_at: datetime = Field(default_factory=_utcnow)
    origin_group: str | None = Field(
        default=None,
        description=(
            "Canonical independent origin (e.g., original press release, wire service, "
            "or upstream study). Sources sharing an origin_group are not independent."
        ),
    )
    content_fingerprint: str | None = Field(
        default=None,
        description="Normalized content SHA-256 fingerprint for copy/syndication detection.",
    )
    retrieval_method: str = Field(default="direct_capture", max_length=128)
    tool_provenance: str = Field(default="envior.claim_graph", max_length=128)
    quality_summary: SourceQualitySummary | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvidenceEdge(BaseModel):
    """Directed relationship connecting a source to a claim with exact excerpt provenance."""

    edge_id: str = Field(default_factory=lambda: _new_id("ev"))
    source_id: str = Field(min_length=1)
    claim_id: str = Field(min_length=1)
    relation: EvidenceRelation
    excerpt: str = Field(min_length=1, max_length=5000)
    citation_span: CitationSpan | None = None
    structured_facts: list[StructuredFact] = Field(default_factory=list)
    strength: float = Field(default=0.8, ge=0.0, le=1.0)
    origin_group: str | None = None
    content_fingerprint: str = ""
    retrieval_method: str = Field(default="direct_capture", max_length=128)
    tool_provenance: str = Field(default="envior.claim_graph", max_length=128)
    published_at: datetime | None = None
    captured_at: datetime = Field(default_factory=_utcnow)
    notes: str = ""


class ClaimLifecycleTransition(BaseModel):
    """Audit record for a claim lifecycle state transition."""

    from_stage: ClaimLifecycleStage
    to_stage: ClaimLifecycleStage
    actor: str = "envior.claim_graph"
    reason: str = ""
    evidence_edge_ids: list[str] = Field(default_factory=list)
    transitioned_at: datetime = Field(default_factory=_utcnow)


class ClaimRecord(BaseModel):
    """A research claim node with lifecycle, provenance, confidence, and freshness."""

    claim_id: str = Field(default_factory=lambda: _new_id("clm"))
    statement: str = Field(min_length=1, max_length=2000)
    claim_type: ClaimType = ClaimType.GENERAL
    original_question: str = Field(default="", max_length=1000)
    search_intent: str = Field(default="", max_length=500)
    lifecycle_stage: ClaimLifecycleStage = ClaimLifecycleStage.HYPOTHESIS
    verification_status: ClaimStatus = ClaimStatus.UNVERIFIED
    is_hypothesis: bool = True
    confidence: float = Field(default=0.2, ge=0.0, le=1.0)
    uncertainty: float = Field(default=0.8, ge=0.0, le=1.0)
    confidence_interval: tuple[float, float] = (0.0, 0.4)
    uncertainty_reasons: list[str] = Field(default_factory=list)
    freshness_policy: FreshnessPolicy = Field(default_factory=FreshnessPolicy)
    freshness_status: FreshnessStatus = FreshnessStatus.FRESH
    retrieval_method: str = Field(default="direct_capture", max_length=128)
    tool_provenance: str = Field(default="envior.claim_graph", max_length=128)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    lifecycle_history: list[ClaimLifecycleTransition] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class IndependenceCluster(BaseModel):
    """Group of evidence edges traced to the same underlying independent origin."""

    cluster_key: str
    reason: str
    relation: EvidenceRelation
    edge_ids: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    effective_weight: float = Field(ge=0.0, le=1.0)


class ContradictionRecord(BaseModel):
    """Explicit record of conflicting evidence or conflicting claims (never hidden)."""

    contradiction_id: str = Field(default_factory=lambda: _new_id("ctr"))
    contradiction_type: ContradictionType
    claim_ids: list[str] = Field(min_length=1)
    supporting_edge_ids: list[str] = Field(default_factory=list)
    challenging_edge_ids: list[str] = Field(default_factory=list)
    subject: str = ""
    predicate: str = ""
    conflicting_values: list[str] = Field(default_factory=list)
    summary: str
    resolution_status: ContradictionResolutionStatus = ContradictionResolutionStatus.UNRESOLVED
    detected_at: datetime = Field(default_factory=_utcnow)


class ClaimEvaluation(BaseModel):
    """Full traceable evaluation of a claim in the graph."""

    claim: ClaimRecord
    raw_supporting_count: int = Field(ge=0)
    independent_supporting_count: int = Field(ge=0)
    raw_challenging_count: int = Field(ge=0)
    independent_challenging_count: int = Field(ge=0)
    duplicate_sources_collapsed: int = Field(ge=0)
    supporting_edges: list[EvidenceEdge] = Field(default_factory=list)
    challenging_edges: list[EvidenceEdge] = Field(default_factory=list)
    qualifying_edges: list[EvidenceEdge] = Field(default_factory=list)
    independence_clusters: list[IndependenceCluster] = Field(default_factory=list)
    contradictions: list[ContradictionRecord] = Field(default_factory=list)
    freshness_status: FreshnessStatus = FreshnessStatus.FRESH
    freshness_notes: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    uncertainty: float = Field(ge=0.0, le=1.0)
    confidence_interval: tuple[float, float] = (0.0, 1.0)
    uncertainty_reasons: list[str] = Field(default_factory=list)
    verification_status: ClaimStatus = ClaimStatus.UNVERIFIED
    is_hypothesis: bool = True


class DossierConclusion(BaseModel):
    """A single conclusion in a ResearchDossier with mandatory evidence links."""

    claim_id: str
    statement: str
    conclusion_type: str = Field(
        description="'factual' when backed by supporting evidence, 'hypothesis' when unsupported."
    )
    lifecycle_stage: ClaimLifecycleStage
    verification_status: ClaimStatus
    confidence: float = Field(ge=0.0, le=1.0)
    uncertainty: float = Field(ge=0.0, le=1.0)
    freshness_status: FreshnessStatus
    independent_supporting_count: int = Field(ge=0)
    independent_challenging_count: int = Field(ge=0)
    duplicate_sources_collapsed: int = Field(ge=0)
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    challenging_evidence_ids: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    contradiction_ids: list[str] = Field(default_factory=list)
    uncertainty_reasons: list[str] = Field(default_factory=list)


class ResearchDossier(BaseModel):
    """Traceable research dossier produced from the claim-evidence graph."""

    schema_version: str = SCHEMA_VERSION
    dossier_id: str = Field(default_factory=lambda: _new_id("dos"))
    title: str
    research_question: str
    generated_at: datetime = Field(default_factory=_utcnow)
    factual_conclusions: list[DossierConclusion] = Field(default_factory=list)
    hypotheses: list[DossierConclusion] = Field(default_factory=list)
    contradictions: list[ContradictionRecord] = Field(default_factory=list)
    stale_or_expired_claim_ids: list[str] = Field(default_factory=list)
    total_sources_referenced: int = Field(default=0, ge=0)
    total_duplicate_sources_collapsed: int = Field(default=0, ge=0)
    traceability_passed: bool = True
    summary: str = ""


class FreshnessSweepReport(BaseModel):
    """Result of sweeping freshness and expiry across the claim-evidence graph."""

    evaluated_at: datetime
    total_claims: int = Field(ge=0)
    fresh_count: int = Field(ge=0)
    expiring_soon_count: int = Field(ge=0)
    stale_count: int = Field(ge=0)
    expired_count: int = Field(ge=0)
    stale_claim_ids: list[str] = Field(default_factory=list)
    expired_claim_ids: list[str] = Field(default_factory=list)
