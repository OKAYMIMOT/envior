"""UI-16 — Capability Explorer canonical Pydantic v2 contracts.

Reuses canonical ENVIOR contracts from `capability_contract.py` (P2-01) and
`intelligence_environment.py` (UI-14) to power Section 8.2 Capability Explorer:
search/filter, multi-capability comparison, source file & commit inspection,
interfaces/dependencies/tests/usage/limitations, deterministic compatibility &
missing adapters, prior project usage/outcomes, and Blueprint attachment with
explicit provenance.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from packages.common_models.capability_contract import (
    DependencySpec,
    InterfaceContract,
    OperationalBurden,
    PerformanceProfile,
    SetupProfile,
    SourceSymbolRef,
    TrustProfile,
)
from packages.common_models.intelligence_environment import (
    BlueprintCapabilityAttachment,
    IntelligenceExperienceMode,
    MaturityDefinition,
    MaturityLevel,
    ProvenanceRecord,
)


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


class CompatibilityOutcome(StrEnum):
    """Explicit deterministic compatibility outcomes (never a raw boolean)."""

    VERIFIED = "verified"
    ADAPTER_REQUIRED = "adapter_required"
    UNVERIFIED = "unverified"
    INCOMPATIBLE = "incompatible"
    BLOCKED = "blocked"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    NOT_EVALUATED = "not_evaluated"


class CapabilitySecurityStatus(StrEnum):
    """Truthful security posture for a capability."""

    CLEAN = "clean"
    FINDINGS_OPEN = "findings_open"
    QUARANTINED = "quarantined"


class CapabilityCompatibilityReport(BaseModel):
    """Compatibility evaluation and missing adapter diagnosis against a target stack."""

    outcome: CompatibilityOutcome = CompatibilityOutcome.NOT_EVALUATED
    target_stack: dict[str, str] = Field(default_factory=dict)
    reasons: list[str] = Field(default_factory=list)
    missing_adapters: list[str] = Field(default_factory=list)
    declared_required_adapters: list[str] = Field(default_factory=list)


class CapabilityMaturityEvidence(BaseModel):
    """Explicit maturity definition and evidence checklist (score alone is insufficient)."""

    level: MaturityLevel
    label: str
    summary: str
    score_alone_sufficient: bool = False
    required_evidence: list[str] = Field(default_factory=list)
    satisfied_evidence: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    evidence_verified: bool = False


class PriorProjectUsageRecord(BaseModel):
    """Historical usage and verified outcome of a capability in a prior ENVIOR project."""

    project_id: str = Field(min_length=1, max_length=128)
    architecture_node_id: str = Field(default="", max_length=128)
    outcome: str = Field(default="attached", max_length=64)
    verification_status: str = Field(default="NOT_RUN", max_length=64)
    notes: str = Field(default="", max_length=500)
    recorded_at: str = Field(default_factory=_utcnow_iso)


class CapabilityScorecardView(BaseModel):
    """Transparent scorecard and hard policy gates computed by capability_catalog."""

    overall_score: float = Field(default=0.0, ge=0.0, le=100.0)
    dimensions: dict[str, float] = Field(default_factory=dict)
    hard_gate_blockers: list[str] = Field(default_factory=list)
    reuse_allowed: bool = False


class CapabilityExplorerCard(BaseModel):
    """Searchable summary card for UI-16 Capability Explorer list and filter grid."""

    capability_id: str
    name: str
    version: str = "1.0.0"
    level: str = "component"
    summary: str = ""
    maturity: MaturityLevel = MaturityLevel.L0
    maturity_label: str = "L0 — Discovered"
    maturity_evidence_verified: bool = False
    completeness_status: str = "incomplete"
    source_repository: str = ""
    source_commit: str = ""
    source_file_count: int = 0
    license: str = "unknown"
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    interface_highlights: list[str] = Field(default_factory=list)
    tests_passed: bool = False
    evidence_count: int = 0
    critical_findings: int = 0
    quarantined: bool = False
    quarantine_reason: str = ""
    security_status: CapabilitySecurityStatus = CapabilitySecurityStatus.CLEAN
    scorecard: CapabilityScorecardView = Field(default_factory=CapabilityScorecardView)
    compatibility: CapabilityCompatibilityReport = Field(
        default_factory=CapabilityCompatibilityReport
    )
    prior_project_count: int = 0
    limitations_count: int = 0
    created_at: str | None = None


class CapabilityTestEvidence(BaseModel):
    """Test, benchmark, and verification evidence for a capability."""

    tests_passed: bool = False
    test_refs: list[str] = Field(default_factory=list)
    benchmarks: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    validation_date: str | None = None


class CapabilityExplorerDetail(BaseModel):
    """Full Section 8.2 / 4.1 Capability Inspector view with provenance and usage."""

    card: CapabilityExplorerCard
    maturity_evidence: CapabilityMaturityEvidence
    source_files: list[SourceSymbolRef] = Field(default_factory=list)
    attribution: str = ""
    interfaces: InterfaceContract = Field(default_factory=InterfaceContract)
    runtime: str = ""
    supported_stacks: list[str] = Field(default_factory=list)
    version_constraints: dict[str, str] = Field(default_factory=dict)
    dependencies: list[DependencySpec] = Field(default_factory=list)
    tests: CapabilityTestEvidence = Field(default_factory=CapabilityTestEvidence)
    usage_instructions: SetupProfile = Field(default_factory=SetupProfile)
    adaptation_points: list[str] = Field(default_factory=list)
    required_adapters: list[str] = Field(default_factory=list)
    trust_profile: TrustProfile = Field(default_factory=TrustProfile)
    performance_profile: PerformanceProfile = Field(default_factory=PerformanceProfile)
    operational_burden: OperationalBurden = OperationalBurden.MEDIUM
    limitations: list[str] = Field(default_factory=list)
    missing_contract_fields: list[str] = Field(default_factory=list)
    prior_project_usage: list[PriorProjectUsageRecord] = Field(default_factory=list)
    provenance: ProvenanceRecord


class CapabilityExplorerListResponse(BaseModel):
    """Filtered Capability Explorer response with truthful counts and facets."""

    query: str = ""
    experience_mode: IntelligenceExperienceMode = IntelligenceExperienceMode.BUILDER
    active_project_id: str | None = None
    total_count: int = 0
    filtered_count: int = 0
    l3_plus_count: int = 0
    quarantined_count: int = 0
    reuse_allowed_count: int = 0
    available_maturities: list[str] = Field(default_factory=list)
    available_licenses: list[str] = Field(default_factory=list)
    available_languages: list[str] = Field(default_factory=list)
    available_frameworks: list[str] = Field(default_factory=list)
    available_levels: list[str] = Field(default_factory=list)
    maturity_definitions: list[MaturityDefinition] = Field(default_factory=list)
    capabilities: list[CapabilityExplorerCard] = Field(default_factory=list)
    reused_l3_capabilities: dict[str, dict[str, str]] = Field(default_factory=dict)


class CapabilityCompareRequest(BaseModel):
    """Compare two or more capabilities side-by-side with optional target stack."""

    capability_ids: list[str] = Field(min_length=2, max_length=6)
    target_stack: dict[str, str] = Field(default_factory=dict)


class CapabilityComparisonMatrixRow(BaseModel):
    """One structured comparison dimension across selected capabilities."""

    dimension: str
    values: dict[str, str] = Field(default_factory=dict)
    differs: bool = False


class CapabilityComparisonResponse(BaseModel):
    """Structured multi-capability comparison response."""

    capability_ids: list[str] = Field(default_factory=list)
    target_stack: dict[str, str] = Field(default_factory=dict)
    capabilities: list[CapabilityExplorerDetail] = Field(default_factory=list)
    shared_languages: list[str] = Field(default_factory=list)
    shared_frameworks: list[str] = Field(default_factory=list)
    shared_dependencies: list[str] = Field(default_factory=list)
    matrix: list[CapabilityComparisonMatrixRow] = Field(default_factory=list)
    policy_warnings: list[str] = Field(default_factory=list)


class AttachBlueprintCapabilityRequest(BaseModel):
    """Add a capability to a project's Blueprint with explicit provenance."""

    project_id: str = Field(min_length=1, max_length=128)
    capability_id: str = Field(min_length=1, max_length=128)
    architecture_node_id: str = Field(min_length=1, max_length=128)
    adapter_notes: str = Field(default="", max_length=500)
    actor: str = Field(default="engineer", max_length=128)
    target_stack: dict[str, str] = Field(default_factory=dict)


class AttachBlueprintCapabilityResponse(BaseModel):
    """Result of attaching a capability to a project's Blueprint with provenance."""

    attachment: BlueprintCapabilityAttachment
    provenance: ProvenanceRecord
    compatibility: CapabilityCompatibilityReport
    warnings: list[str] = Field(default_factory=list)
