"""UI-14 — Intelligence Environment canonical Pydantic v2 contracts.

Defines the shared data contracts for the connected ENVIOR Intelligence
Environment spanning Repository Explorer (UI-15), Capability Explorer (UI-16),
Engineering Memory (UI-17), Discovery Workbench (UI-18), and Shared Provenance.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


class IntelligenceTab(StrEnum):
    """Canonical tabs within the connected Intelligence Environment."""

    OVERVIEW = "overview"
    REPOSITORIES = "repositories"
    CAPABILITIES = "capabilities"
    MEMORY = "memory"
    DISCOVERY = "discovery"
    PROVENANCE = "provenance"


class IntelligenceExperienceMode(StrEnum):
    """Unified progressive-disclosure modes operating on one source of truth."""

    GUIDED = "guided"
    BUILDER = "builder"
    EXPERT = "expert"


class RepositoryAnalysisState(StrEnum):
    """Explicitly distinguishes discovered repositories from analyzed ones."""

    DISCOVERED = "discovered"
    INGESTING = "ingesting"
    ANALYZED = "analyzed"
    FAILED = "failed"
    STALE = "stale"


class MaturityLevel(StrEnum):
    """Documented ENVIOR capability maturity levels (L0-L5)."""

    L0 = "L0"
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"
    L4 = "L4"
    L5 = "L5"


class MemoryValidationState(StrEnum):
    """Truthful validation state for Engineering Memory items."""

    PROPOSED = "proposed"
    VERIFIED = "verified"
    CONTRADICTED = "contradicted"
    STALE = "stale"
    ARCHIVED = "archived"


class DiscoverySourceMode(StrEnum):
    """Separates live-source research from simulated/fixture research."""

    LIVE = "live"
    SIMULATED = "simulated"
    UNVERIFIED = "unverified"


class ProvenanceEntityKind(StrEnum):
    """Kinds of nodes connected in the shared provenance graph."""

    ARCHITECTURE_NODE = "architecture_node"
    CAPABILITY = "capability"
    REPOSITORY = "repository"
    MEMORY = "memory"
    DISCOVERY = "discovery"
    VERIFICATION_EVIDENCE = "verification_evidence"


class MaturityDefinition(BaseModel):
    """Documented definition and evidence requirements for a maturity level."""

    level: MaturityLevel
    label: str
    summary: str
    required_evidence: list[str] = Field(default_factory=list)
    score_alone_sufficient: bool = False


class ProvenanceRecord(BaseModel):
    """Section 8.5 Shared Provenance record for any reused capability or decision."""

    provenance_id: str = Field(min_length=1, max_length=128)
    entity_id: str = Field(min_length=1, max_length=128)
    entity_kind: ProvenanceEntityKind
    original_source: str = Field(min_length=1, max_length=512)
    exact_version_or_commit: str = Field(default="unknown", max_length=128)
    license_and_constraints: str = Field(default="unknown", max_length=256)
    extraction_or_analysis_version: str = Field(default="unknown", max_length=64)
    evidence_and_tests: list[str] = Field(default_factory=list)
    compatibility_assessment: str = Field(default="not_evaluated", max_length=256)
    modifications_or_adapters: list[str] = Field(default_factory=list)
    projects_using: list[str] = Field(default_factory=list)
    outcomes_and_failures: list[str] = Field(default_factory=list)
    source_files: list[str] = Field(default_factory=list)
    linked_entity_ids: list[str] = Field(default_factory=list)
    recorded_at: str = Field(default_factory=_utcnow_iso)
    actor_or_agent: str = Field(default="system", max_length=128)


class RepositorySummary(BaseModel):
    """Repository Explorer record distinguishing analyzed from discovered repos."""

    repository_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    source_host: str = Field(default="github.com", max_length=128)
    source_url: str = Field(default="", max_length=512)
    pinned_commit: str = Field(default="", max_length=64)
    snapshot_id: str = Field(default="", max_length=128)
    license: str = Field(default="unknown", max_length=64)
    compliance_status: str = Field(default="unreviewed", max_length=64)
    analysis_state: RepositoryAnalysisState = RepositoryAnalysisState.DISCOVERED
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    extracted_capability_ids: list[str] = Field(default_factory=list)
    security_findings_count: int = Field(default=0, ge=0)
    quality_findings_count: int = Field(default=0, ge=0)
    analyzer_version: str = Field(default="", max_length=64)
    last_analyzed_at: str | None = None


class CapabilitySummary(BaseModel):
    """Capability Explorer record with explicit maturity evidence and provenance."""

    capability_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=1000)
    maturity: MaturityLevel = MaturityLevel.L0
    maturity_evidence: list[str] = Field(default_factory=list)
    source_repository_id: str = Field(default="", max_length=128)
    source_commit: str = Field(default="", max_length=64)
    source_files: list[str] = Field(default_factory=list)
    license: str = Field(default="unknown", max_length=64)
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    compatibility_status: str = Field(default="not_evaluated", max_length=64)
    missing_adapters: list[str] = Field(default_factory=list)
    prior_project_usage: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    quarantined: bool = False


class MemorySummary(BaseModel):
    """Engineering Memory record exposing uncertainty, conflicts, and staleness."""

    memory_id: str = Field(min_length=1, max_length=128)
    statement: str = Field(min_length=1, max_length=1000)
    context_and_applicability: str = Field(default="", max_length=500)
    source_project_id: str = Field(default="", max_length=128)
    source_run_id: str = Field(default="", max_length=128)
    supporting_evidence: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    validation_state: MemoryValidationState = MemoryValidationState.PROPOSED
    contradictions: list[str] = Field(default_factory=list)
    known_limitations: list[str] = Field(default_factory=list)
    applied_in_projects: list[str] = Field(default_factory=list)
    changed_outcome: bool | None = None
    version: str = Field(default="1.0.0", max_length=32)
    recorded_at: str = Field(default_factory=_utcnow_iso)


class DiscoverySummary(BaseModel):
    """Discovery Workbench record separating live research from simulated fixtures."""

    opportunity_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=240)
    problem_statement: str = Field(default="", max_length=1000)
    hypotheses: list[str] = Field(default_factory=list)
    source_mode: DiscoverySourceMode = DiscoverySourceMode.UNVERIFIED
    source_count: int = Field(default=0, ge=0)
    source_freshness: str = Field(default="unknown", max_length=64)
    corroborating_evidence: list[str] = Field(default_factory=list)
    contradictory_evidence: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    linked_brief_project_id: str | None = None
    recorded_at: str = Field(default_factory=_utcnow_iso)


class IntelligenceSearchHit(BaseModel):
    """Unified cross-catalog search result item."""

    entity_id: str
    entity_kind: ProvenanceEntityKind
    title: str
    subtitle: str
    status_badge: str
    is_simulated: bool = False
    is_stale_or_conflicted: bool = False
    provenance_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class IntelligenceSearchRequest(BaseModel):
    """Request payload for cross-catalog intelligence search."""

    query: str = Field(default="", max_length=240)
    tabs: list[IntelligenceTab] = Field(default_factory=list)
    maturity: MaturityLevel | None = None
    include_simulated: bool = True
    only_analyzed_repositories: bool = False


class IntelligenceSearchResponse(BaseModel):
    """Unified cross-catalog search results with truthful counts."""

    query: str
    total_hits: int
    simulated_hits: int
    hits: list[IntelligenceSearchHit] = Field(default_factory=list)


class AttachCapabilityRequest(BaseModel):
    """Attach a capability to a project's Blueprint with explicit provenance."""

    project_id: str = Field(min_length=1, max_length=128)
    capability_id: str = Field(min_length=1, max_length=128)
    architecture_node_id: str = Field(min_length=1, max_length=128)
    adapter_notes: str = Field(default="", max_length=500)
    actor: str = Field(default="engineer", max_length=128)


class BlueprintCapabilityAttachment(BaseModel):
    """Recorded attachment linking an architecture node to a verified capability."""

    attachment_id: str
    project_id: str
    architecture_node_id: str
    capability_id: str
    provenance_id: str
    source_repository_id: str
    source_commit: str
    license: str
    maturity: MaturityLevel
    adapter_notes: str = ""
    attached_at: str = Field(default_factory=_utcnow_iso)
    actor: str = "engineer"


class ProvenanceChainResponse(BaseModel):
    """Resolved provenance chain from an architecture node or entity to evidence."""

    root_entity_id: str
    chain: list[ProvenanceRecord] = Field(default_factory=list)
    source_repositories: list[RepositorySummary] = Field(default_factory=list)
    capabilities: list[CapabilitySummary] = Field(default_factory=list)
    related_memories: list[MemorySummary] = Field(default_factory=list)
    related_discoveries: list[DiscoverySummary] = Field(default_factory=list)
    completeness_warnings: list[str] = Field(default_factory=list)


class IntelligenceOverviewMetrics(BaseModel):
    """Truthful aggregate metrics across the connected Intelligence Environment."""

    repositories_total: int = 0
    repositories_analyzed: int = 0
    repositories_discovered_only: int = 0
    capabilities_total: int = 0
    capabilities_l3_plus: int = 0
    capabilities_quarantined: int = 0
    memories_total: int = 0
    memories_conflicted_or_stale: int = 0
    discoveries_total: int = 0
    discoveries_live: int = 0
    discoveries_simulated: int = 0
    provenance_records_total: int = 0
    blueprint_attachments_total: int = 0


class IntelligenceEnvironmentState(BaseModel):
    """Canonical state returned for UI-14 Intelligence Environment."""

    active_tab: IntelligenceTab = IntelligenceTab.OVERVIEW
    experience_mode: IntelligenceExperienceMode = IntelligenceExperienceMode.BUILDER
    active_project_id: str | None = None
    query: str = ""
    include_simulated: bool = True
    metrics: IntelligenceOverviewMetrics = Field(default_factory=IntelligenceOverviewMetrics)
    maturity_definitions: list[MaturityDefinition] = Field(default_factory=list)
    repositories: list[RepositorySummary] = Field(default_factory=list)
    capabilities: list[CapabilitySummary] = Field(default_factory=list)
    memories: list[MemorySummary] = Field(default_factory=list)
    discoveries: list[DiscoverySummary] = Field(default_factory=list)
    provenance_records: list[ProvenanceRecord] = Field(default_factory=list)
    blueprint_attachments: list[BlueprintCapabilityAttachment] = Field(default_factory=list)
    disclosed_sections: list[str] = Field(default_factory=list)
    reused_l3_capabilities: dict[str, dict[str, str]] = Field(default_factory=dict)
