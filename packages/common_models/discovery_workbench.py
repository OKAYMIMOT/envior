"""UI-18 — Discovery Workbench canonical Pydantic v2 contracts.

Reuses existing ENVIOR models from:
- `packages.common_models.intelligence_environment` (`DiscoverySourceMode`, `IntelligenceExperienceMode`)
- `packages.common_models.opportunity_validation` (`EvidenceType`, `EvidencePolarity`, `FindingStatus`)

Enforces Section 8.4 truthfulness guarantees:
- Explicit separation of `live` vs `simulated` vs `unverified` research sources
- No fabricated citations, placeholder domains, fixed reliability scores, or synthetic market values
- Evidence-backed corroboration, explicit contradictions, unknowns, research history, and Project Brief Studio handoff
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.intelligence_environment import (
    DiscoverySourceMode,
    IntelligenceExperienceMode,
)
from packages.common_models.opportunity_validation import (
    EvidencePolarity,
    EvidenceType,
    FindingStatus,
)


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


class SourceFreshness(StrEnum):
    """Freshness classification derived from source collection/publication timestamp."""

    FRESH = "fresh"
    AGING = "aging"
    STALE = "stale"
    UNKNOWN = "unknown"


class SourceCredibilityTier(StrEnum):
    """Source provenance/credibility classification without invented numeric scores."""

    PRIMARY_EMPIRICAL = "primary_empirical"
    PEER_REVIEWED = "peer_reviewed"
    OFFICIAL_DOCS = "official_docs"
    SECONDARY_REPORT = "secondary_report"
    COMMUNITY_SIGNAL = "community_signal"
    UNVERIFIED = "unverified"


class FeasibilityStatus(StrEnum):
    """Truthful feasibility assessment status — never fabricated when data is absent."""

    NOT_EVALUATED = "not_evaluated"
    SUPPORTED = "supported"
    CONSTRAINED = "constrained"
    UNFEASIBLE = "unfeasible"
    INSUFFICIENT_DATA = "insufficient_data"


class ClaimSupportState(StrEnum):
    """Computed claim verification state from mapped evidence."""

    UNSUPPORTED = "unsupported"
    SINGLE_SOURCE = "single_source"
    CORROBORATED = "corroborated"
    CONTESTED = "contested"
    CONTRADICTED = "contradicted"
    SIMULATED_ONLY = "simulated_only"


class HandoffReadinessStatus(StrEnum):
    """Readiness of an opportunity for handoff into Project Brief Studio."""

    READY = "ready"
    BLOCKED_SIMULATED_ONLY = "blocked_simulated_only"
    BLOCKED_INSUFFICIENT_EVIDENCE = "blocked_insufficient_evidence"
    BLOCKED_UNRESOLVED_CONTRADICTIONS = "blocked_unresolved_contradictions"
    HANDED_OFF = "handed_off"


class ResearchQuestion(BaseModel):
    """Structured research question or falsifiable hypothesis."""

    question_id: str = Field(default_factory=lambda: _new_id("rq"))
    question: str = Field(min_length=3, max_length=600)
    hypothesis: str = Field(default="", max_length=1000)
    falsification_criteria: str = Field(default="", max_length=600)
    status: FindingStatus = FindingStatus.HYPOTHESIS
    linked_claim_ids: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=_utcnow_iso)


class DiscoverySourceRecord(BaseModel):
    """Provenance-bearing source record with explicit live vs simulated labeling."""

    source_id: str = Field(default_factory=lambda: _new_id("src"))
    title: str = Field(min_length=2, max_length=240)
    source_url: str = Field(default="", max_length=512)
    source_domain: str = Field(default="", max_length=160)
    publisher: str = Field(default="", max_length=160)
    source_mode: DiscoverySourceMode = DiscoverySourceMode.UNVERIFIED
    credibility_tier: SourceCredibilityTier = SourceCredibilityTier.UNVERIFIED
    freshness: SourceFreshness = SourceFreshness.UNKNOWN
    published_at: str | None = None
    collected_at: str = Field(default_factory=_utcnow_iso)
    snapshot_ref: str = Field(default="", max_length=160)
    notes: str = Field(default="", max_length=1000)


class EvidenceClaimMapping(BaseModel):
    """Extracted evidence item mapped to a claim with explicit polarity and provenance."""

    evidence_id: str = Field(default_factory=lambda: _new_id("ev"))
    source_id: str = Field(min_length=1, max_length=128)
    evidence_type: EvidenceType = EvidenceType.DESK_RESEARCH
    polarity: EvidencePolarity = EvidencePolarity.SUPPORTING
    excerpt: str = Field(min_length=3, max_length=1200)
    sample_size: int | None = Field(default=None, ge=0)
    is_real_world_validation: bool = False
    source_mode: DiscoverySourceMode = DiscoverySourceMode.UNVERIFIED
    recorded_at: str = Field(default_factory=_utcnow_iso)


class DiscoveryClaim(BaseModel):
    """Structured claim with independent corroboration and contradiction visibility."""

    claim_id: str = Field(default_factory=lambda: _new_id("clm"))
    statement: str = Field(min_length=5, max_length=1000)
    question_id: str | None = None
    evidence: list[EvidenceClaimMapping] = Field(default_factory=list)
    support_state: ClaimSupportState = ClaimSupportState.UNSUPPORTED
    independent_live_sources: int = Field(default=0, ge=0)
    contradicting_evidence_count: int = Field(default=0, ge=0)
    has_real_world_evidence: bool = False
    recorded_at: str = Field(default_factory=_utcnow_iso)


class FeasibilityAssessment(BaseModel):
    """Market or technical feasibility grounded strictly in cited sources (no synthetic values)."""

    market_status: FeasibilityStatus = FeasibilityStatus.NOT_EVALUATED
    market_summary: str = Field(default="", max_length=1000)
    market_source_ids: list[str] = Field(default_factory=list)
    technical_status: FeasibilityStatus = FeasibilityStatus.NOT_EVALUATED
    technical_summary: str = Field(default="", max_length=1000)
    technical_source_ids: list[str] = Field(default_factory=list)
    reusable_capability_ids: list[str] = Field(default_factory=list)
    updated_at: str | None = None


class ResearchHistoryEvent(BaseModel):
    """Immutable audit entry in an opportunity's research history."""

    event_id: str = Field(default_factory=lambda: _new_id("evt"))
    event_type: str = Field(min_length=1, max_length=80)
    summary: str = Field(min_length=1, max_length=500)
    actor: str = Field(default="researcher", max_length=120)
    recorded_at: str = Field(default_factory=_utcnow_iso)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DiscoveryOpportunity(BaseModel):
    """Full Discovery Workbench opportunity workspace record."""

    opportunity_id: str = Field(default_factory=lambda: _new_id("opp"))
    title: str = Field(min_length=2, max_length=240)
    problem_statement: str = Field(min_length=5, max_length=2000)
    target_segment: str = Field(default="", max_length=240)
    project_id: str | None = Field(default=None, max_length=128)
    status: FindingStatus = FindingStatus.HYPOTHESIS
    source_mode: DiscoverySourceMode = DiscoverySourceMode.UNVERIFIED
    contains_simulated_data: bool = False
    research_questions: list[ResearchQuestion] = Field(default_factory=list)
    sources: list[DiscoverySourceRecord] = Field(default_factory=list)
    claims: list[DiscoveryClaim] = Field(default_factory=list)
    feasibility: FeasibilityAssessment = Field(default_factory=FeasibilityAssessment)
    unknowns: list[str] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence_rationale: str = Field(
        default="Not evaluated — add live corroborating evidence before assigning confidence.",
        max_length=500,
    )
    handoff_readiness: HandoffReadinessStatus = (
        HandoffReadinessStatus.BLOCKED_INSUFFICIENT_EVIDENCE
    )
    handoff_blockers: list[str] = Field(default_factory=list)
    linked_brief_id: str | None = None
    linked_brief_project_id: str | None = None
    history: list[ResearchHistoryEvent] = Field(default_factory=list)
    created_at: str = Field(default_factory=_utcnow_iso)
    updated_at: str = Field(default_factory=_utcnow_iso)


class DiscoveryWorkbenchKPIs(BaseModel):
    """Truthful KPI counters explicitly separating live vs simulated research."""

    total_opportunities: int = 0
    live_opportunities: int = 0
    simulated_opportunities: int = 0
    unverified_opportunities: int = 0
    live_sources: int = 0
    simulated_sources: int = 0
    corroborated_claims: int = 0
    contested_or_contradicted_claims: int = 0
    handed_off_to_brief: int = 0


class DiscoveryWorkbenchState(BaseModel):
    """Canonical UI-18 Discovery Workbench workspace state."""

    experience_mode: IntelligenceExperienceMode = IntelligenceExperienceMode.BUILDER
    active_project_id: str | None = None
    include_simulated: bool = True
    selected_opportunity_id: str | None = None
    kpis: DiscoveryWorkbenchKPIs = Field(default_factory=DiscoveryWorkbenchKPIs)
    opportunities: list[DiscoveryOpportunity] = Field(default_factory=list)
    reused_l3_capabilities: dict[str, dict[str, str]] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Request / Response Payloads
# ---------------------------------------------------------------------------


class CreateOpportunityRequest(BaseModel):
    """Create a new Discovery Workbench opportunity workspace."""

    title: str = Field(min_length=2, max_length=240)
    problem_statement: str = Field(min_length=5, max_length=2000)
    target_segment: str = Field(default="", max_length=240)
    project_id: str | None = Field(default=None, max_length=128)
    unknowns: list[str] = Field(default_factory=list)
    actor: str = Field(default="researcher", max_length=120)


class AddResearchQuestionRequest(BaseModel):
    """Add a research question and falsifiable hypothesis."""

    question: str = Field(min_length=3, max_length=600)
    hypothesis: str = Field(default="", max_length=1000)
    falsification_criteria: str = Field(default="", max_length=600)
    actor: str = Field(default="researcher", max_length=120)


class AddDiscoverySourceRequest(BaseModel):
    """Attach a source record with explicit live vs simulated mode and provenance."""

    title: str = Field(min_length=2, max_length=240)
    source_url: str = Field(default="", max_length=512)
    publisher: str = Field(default="", max_length=160)
    source_mode: DiscoverySourceMode = DiscoverySourceMode.UNVERIFIED
    credibility_tier: SourceCredibilityTier = SourceCredibilityTier.UNVERIFIED
    published_at: str | None = None
    snapshot_ref: str = Field(default="", max_length=160)
    notes: str = Field(default="", max_length=1000)
    actor: str = Field(default="researcher", max_length=120)


class AddClaimRequest(BaseModel):
    """Create a claim linked to an optional research question."""

    statement: str = Field(min_length=5, max_length=1000)
    question_id: str | None = None
    actor: str = Field(default="researcher", max_length=120)


class MapEvidenceRequest(BaseModel):
    """Map an evidence excerpt from an existing source to a claim."""

    source_id: str = Field(min_length=1, max_length=128)
    evidence_type: EvidenceType = EvidenceType.DESK_RESEARCH
    polarity: EvidencePolarity = EvidencePolarity.SUPPORTING
    excerpt: str = Field(min_length=3, max_length=1200)
    sample_size: int | None = Field(default=None, ge=0)
    actor: str = Field(default="researcher", max_length=120)


class UpdateFeasibilityRequest(BaseModel):
    """Update market and/or technical feasibility strictly backed by recorded sources."""

    market_status: FeasibilityStatus | None = None
    market_summary: str | None = Field(default=None, max_length=1000)
    market_source_ids: list[str] | None = None
    technical_status: FeasibilityStatus | None = None
    technical_summary: str | None = Field(default=None, max_length=1000)
    technical_source_ids: list[str] | None = None
    reusable_capability_ids: list[str] | None = None
    actor: str = Field(default="researcher", max_length=120)


class AddUnknownRequest(BaseModel):
    """Record an explicit open unknown or uncertainty."""

    unknown: str = Field(min_length=3, max_length=500)
    actor: str = Field(default="researcher", max_length=120)


class BriefHandoffRequest(BaseModel):
    """Hand off a validated opportunity into Project Brief Studio."""

    project_id: str | None = Field(default=None, max_length=128)
    brief_title: str | None = Field(default=None, max_length=180)
    intended_users: str = Field(default="", max_length=500)
    core_workflows: list[str] = Field(default_factory=list)
    allow_draft_with_warnings: bool = False
    actor: str = Field(default="researcher", max_length=120)


class BriefHandoffResponse(BaseModel):
    """Result of handing off a Discovery opportunity to Project Brief Studio."""

    opportunity_id: str
    brief_id: str
    brief_project_id: str | None = None
    brief_title: str
    handed_off_at: str = Field(default_factory=_utcnow_iso)
    source_mode: DiscoverySourceMode
    warnings: list[str] = Field(default_factory=list)
    synced_to_intelligence_environment: bool = False


class ExportDiscoveryReportResponse(BaseModel):
    """Exportable Discovery Workbench research report (JSON + Markdown)."""

    opportunity_id: str
    title: str
    source_mode: DiscoverySourceMode
    contains_simulated_data: bool
    exported_at: str = Field(default_factory=_utcnow_iso)
    markdown: str
    structured: dict[str, Any]
