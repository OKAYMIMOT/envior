"""P10-01 — Engineering digital twin data models.

Defines typed Pydantic v2 contracts for a continuously updated graph of project
architecture, dependencies, data flows, permissions, deployment topology, tests,
known failure modes, SLOs, resource/cost profiles, incidents, changes, and
ownership.

Reuses ENVIOR existing graph/provenance primitives (`packages.common_models.knowledge_graph`)
and L3-verified ENVIOR capabilities:
- instructor-container-blueprint
- instructor-data-models
- instructor-api-subsystem
- resend-python-container-blueprint
- openai-swarm-data-models
- qdrant-client-data-models
- unleash-client-python-container-blueprint
- stripe-python-api-subsystem
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator

from packages.common_models.knowledge_graph import (
    ProvenanceRecord,
    ProvenanceSourceType,
    ValidityInterval,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Deployment topology and containerized service node blueprints in the twin graph.",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 contracts for twin nodes, edges, evidence links, SLOs, and queries.",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane endpoints for live twin sync, impact, bottleneck, and migration queries.",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Operational alert and stale-relationship notification payload structure.",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Component ownership, incident attribution, and change-impact actor schemas.",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Deterministic graph-fact fingerprinting and evidence hash provenance metadata.",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Permission boundary modeling and gated migration rollout stage controls.",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Resource and monthly cost profile accounting per service and deployment target.",
    },
}


class TwinNodeKind(StrEnum):
    """Supported node categories in the engineering digital twin."""

    COMPONENT = "component"
    SERVICE = "service"
    MODULE = "module"
    INTERFACE = "interface"
    DATA_STORE = "data_store"
    DEPENDENCY = "dependency"
    PERMISSION = "permission"
    DEPLOYMENT_TARGET = "deployment_target"
    TEST_SUITE = "test_suite"
    INCIDENT = "incident"
    CHANGE = "change"


class TwinEdgeKind(StrEnum):
    """Supported directed relationship types in the engineering digital twin."""

    DEPENDS_ON = "depends_on"
    DATA_FLOW = "data_flow"
    EXPOSES = "exposes"
    REQUIRES_PERMISSION = "requires_permission"
    DEPLOYED_TO = "deployed_to"
    VERIFIED_BY = "verified_by"
    AFFECTED_BY = "affected_by"
    OWNED_BY = "owned_by"
    FAILOVER_TO = "failover_to"


class EvidenceKind(StrEnum):
    """Origin of evidence backing a digital twin fact."""

    SOURCE_CODE = "source_code"
    RUNTIME_TELEMETRY = "runtime_telemetry"
    TEST_EXECUTION = "test_execution"
    DEPLOYMENT_MANIFEST = "deployment_manifest"
    INCIDENT_RECORD = "incident_record"
    ARCHITECTURE_SPEC = "architecture_spec"


class FreshnessStatus(StrEnum):
    """Freshness state of a node or relationship in the twin."""

    FRESH = "fresh"
    STALE = "stale"
    EXPIRED = "expired"
    UNVERIFIED = "unverified"


class RiskLevel(StrEnum):
    """Qualitative risk level for change impact and migration analysis."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class TwinEvidenceLink(BaseModel):
    """Immutable link from a digital twin fact to source or runtime evidence."""

    evidence_id: str = Field(..., min_length=1, max_length=128)
    evidence_kind: EvidenceKind
    source_uri: str = Field(default="", max_length=512)
    commit_sha: str = Field(default="", max_length=64)
    file_path: str = Field(default="", max_length=512)
    runtime_collector: str = Field(default="", max_length=128)
    observed_at: datetime = Field(default_factory=_utcnow)
    evidence_hash: str = Field(default="", max_length=128)
    provenance: ProvenanceRecord | None = None
    summary: str = Field(default="", max_length=512)

    def ensure_hash(self) -> str:
        """Compute a deterministic SHA-256 fingerprint if evidence_hash is empty."""
        if self.evidence_hash:
            return self.evidence_hash
        raw = "|".join(
            [
                self.evidence_id,
                self.evidence_kind.value,
                self.source_uri,
                self.commit_sha,
                self.file_path,
                self.runtime_collector,
            ]
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def to_provenance(self) -> ProvenanceRecord:
        """Return existing ProvenanceRecord or derive one for knowledge-graph compatibility."""
        if self.provenance is not None:
            return self.provenance
        source_map: dict[EvidenceKind, ProvenanceSourceType] = {
            EvidenceKind.SOURCE_CODE: ProvenanceSourceType.REPO_ANALYSIS,
            EvidenceKind.TEST_EXECUTION: ProvenanceSourceType.TEST_EXECUTION,
            EvidenceKind.DEPLOYMENT_MANIFEST: ProvenanceSourceType.REPO_ANALYSIS,
            EvidenceKind.RUNTIME_TELEMETRY: ProvenanceSourceType.TEST_EXECUTION,
            EvidenceKind.INCIDENT_RECORD: ProvenanceSourceType.MANUAL_REVIEW,
            EvidenceKind.ARCHITECTURE_SPEC: ProvenanceSourceType.MANUAL_REVIEW,
        }
        return ProvenanceRecord(
            source_type=source_map.get(self.evidence_kind, ProvenanceSourceType.REPO_ANALYSIS),
            source_uri=self.source_uri,
            commit_sha=self.commit_sha,
            file_path=self.file_path,
            evidence_hash=self.ensure_hash(),
            recorded_by=self.runtime_collector or "envior-digital-twin",
            recorded_at=self.observed_at,
        )


class SLOProfile(BaseModel):
    """Service-level objective targets and live operational telemetry."""

    availability_target_pct: float = Field(default=99.9, ge=0.0, le=100.0)
    p95_latency_ms: float = Field(default=250.0, gt=0.0)
    observed_p95_latency_ms: float = Field(default=0.0, ge=0.0)
    observed_error_rate_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    error_budget_remaining_pct: float = Field(default=100.0, ge=0.0, le=100.0)
    saturation_pct: float = Field(default=0.0, ge=0.0, le=100.0)


class ResourceCostProfile(BaseModel):
    """Resource footprint, throughput capacity, and monthly cost estimate."""

    cpu_cores: float = Field(default=0.5, ge=0.0)
    memory_mb: int = Field(default=512, ge=0)
    monthly_cost_usd: float = Field(default=0.0, ge=0.0)
    requests_per_second: float = Field(default=0.0, ge=0.0)
    max_rps_capacity: float = Field(default=100.0, gt=0.0)


class FailureMode(BaseModel):
    """Known failure mode documented or observed for a component."""

    mode_id: str = Field(..., min_length=1, max_length=128)
    description: str = Field(..., min_length=1, max_length=512)
    severity: RiskLevel = RiskLevel.MEDIUM
    blast_radius: str = Field(default="component", max_length=128)
    mitigation: str = Field(default="", max_length=512)
    last_tested_at: datetime | None = None


class TwinNode(BaseModel):
    """A node in the live engineering digital twin graph."""

    node_id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=256)
    kind: TwinNodeKind = TwinNodeKind.COMPONENT
    trust_zone: str = Field(default="internal", max_length=64)
    owner: str = Field(default="unassigned", max_length=128)
    version: str = Field(default="0.1.0", max_length=64)
    tags: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    slo: SLOProfile | None = None
    resource_cost: ResourceCostProfile | None = None
    failure_modes: list[FailureMode] = Field(default_factory=list)
    evidence_links: list[TwinEvidenceLink] = Field(default_factory=list)
    last_verified_at: datetime | None = None
    ttl_seconds: int = Field(default=86400, ge=1)
    validity: ValidityInterval = Field(default_factory=ValidityInterval)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("node_id")
    @classmethod
    def _strip_node_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("node_id must not be blank")
        return cleaned


class TwinEdge(BaseModel):
    """A directed relationship in the live engineering digital twin graph."""

    edge_id: str = Field(..., min_length=1, max_length=256)
    source_id: str = Field(..., min_length=1, max_length=128)
    target_id: str = Field(..., min_length=1, max_length=128)
    kind: TwinEdgeKind = TwinEdgeKind.DEPENDS_ON
    protocol: str = Field(default="", max_length=64)
    data_classification: str = Field(default="", max_length=64)
    crosses_trust_boundary: bool = False
    weight: float = Field(default=1.0, gt=0.0)
    evidence_links: list[TwinEvidenceLink] = Field(default_factory=list)
    last_verified_at: datetime | None = None
    ttl_seconds: int = Field(default=86400, ge=1)
    validity: ValidityInterval = Field(default_factory=ValidityInterval)
    metadata: dict[str, Any] = Field(default_factory=dict)


class StaleFactItem(BaseModel):
    """Visibility record for a stale, expired, or unverified node/edge."""

    fact_type: str = Field(..., pattern="^(node|edge)$")
    fact_id: str
    kind: str
    status: FreshnessStatus
    reason: str
    last_verified_at: datetime | None = None
    age_seconds: float | None = None
    ttl_seconds: int


class StaleFactReport(BaseModel):
    """Summary of all stale, expired, or unverified facts in a twin."""

    project_id: str
    evaluated_at: datetime = Field(default_factory=_utcnow)
    total_nodes: int = 0
    total_edges: int = 0
    stale_nodes: list[StaleFactItem] = Field(default_factory=list)
    stale_edges: list[StaleFactItem] = Field(default_factory=list)
    freshness_ratio: float = Field(default=1.0, ge=0.0, le=1.0)


class ChangeImpactResult(BaseModel):
    """Answer to 'What breaks if I change this dependency / feature?'."""

    project_id: str
    target_node_id: str
    evaluated_at: datetime = Field(default_factory=_utcnow)
    affected_components: list[str] = Field(default_factory=list)
    affected_tests: list[str] = Field(default_factory=list)
    affected_permissions: list[str] = Field(default_factory=list)
    affected_deployments: list[str] = Field(default_factory=list)
    affected_data_flows: list[str] = Field(default_factory=list)
    known_failure_modes: list[FailureMode] = Field(default_factory=list)
    impact_paths: list[list[str]] = Field(default_factory=list)
    stale_relationships_in_scope: list[StaleFactItem] = Field(default_factory=list)
    evidence_backed_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    risk_score: float = Field(default=0.0, ge=0.0, le=100.0)
    risk_level: RiskLevel = RiskLevel.LOW


class BottleneckCandidate(BaseModel):
    """Ranked operational bottleneck candidate."""

    node_id: str
    name: str
    kind: TwinNodeKind
    bottleneck_score: float = Field(..., ge=0.0, le=100.0)
    saturation_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    latency_ratio: float = Field(default=0.0, ge=0.0)
    rps_utilization_pct: float = Field(default=0.0, ge=0.0)
    inbound_dependents: int = Field(default=0, ge=0)
    monthly_cost_usd: float = Field(default=0.0, ge=0.0)
    reasons: list[str] = Field(default_factory=list)


class BottleneckAnalysisResult(BaseModel):
    """Answer to 'Which service is the bottleneck?'."""

    project_id: str
    evaluated_at: datetime = Field(default_factory=_utcnow)
    bottlenecks: list[BottleneckCandidate] = Field(default_factory=list)


class MigrationStage(BaseModel):
    """One ordered rollout stage in a safe migration plan."""

    stage_number: int = Field(..., ge=1)
    node_ids: list[str] = Field(default_factory=list)
    required_tests: list[str] = Field(default_factory=list)
    rollback_checkpoint: str
    warnings: list[str] = Field(default_factory=list)


class MigrationPlanResult(BaseModel):
    """Answer to 'What is the safest migration path?'."""

    project_id: str
    evaluated_at: datetime = Field(default_factory=_utcnow)
    target_node_ids: list[str] = Field(default_factory=list)
    stages: list[MigrationStage] = Field(default_factory=list)
    untested_nodes: list[str] = Field(default_factory=list)
    stale_facts_in_path: list[StaleFactItem] = Field(default_factory=list)
    safe_to_proceed: bool = True


class TwinSnapshot(BaseModel):
    """Serializable snapshot of a project's live engineering digital twin."""

    project_id: str
    project_name: str
    version: int = 1
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    nodes: list[TwinNode] = Field(default_factory=list)
    edges: list[TwinEdge] = Field(default_factory=list)
    trust_boundaries: dict[str, list[str]] = Field(default_factory=dict)
    stale_summary: StaleFactReport | None = None
    l3_capabilities_reused: list[str] = Field(
        default_factory=lambda: sorted(L3_VERIFIED_CAPABILITIES.keys())
    )


# ---------------------------------------------------------------------------
# API Request Contracts
# ---------------------------------------------------------------------------


class CreateTwinRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    project_name: str = Field(..., min_length=1, max_length=256)


class UpsertNodeRequest(BaseModel):
    node_id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=256)
    kind: TwinNodeKind = TwinNodeKind.COMPONENT
    trust_zone: str = Field(default="internal", max_length=64)
    owner: str = Field(default="unassigned", max_length=128)
    version: str = Field(default="0.1.0", max_length=64)
    tags: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    slo: SLOProfile | None = None
    resource_cost: ResourceCostProfile | None = None
    failure_modes: list[FailureMode] = Field(default_factory=list)
    evidence_links: list[TwinEvidenceLink] = Field(default_factory=list)
    last_verified_at: datetime | None = None
    ttl_seconds: int = Field(default=86400, ge=1)
    validity: ValidityInterval | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class UpsertEdgeRequest(BaseModel):
    source_id: str = Field(..., min_length=1, max_length=128)
    target_id: str = Field(..., min_length=1, max_length=128)
    kind: TwinEdgeKind = TwinEdgeKind.DEPENDS_ON
    edge_id: str | None = None
    protocol: str = Field(default="", max_length=64)
    data_classification: str = Field(default="", max_length=64)
    weight: float = Field(default=1.0, gt=0.0)
    evidence_links: list[TwinEvidenceLink] = Field(default_factory=list)
    last_verified_at: datetime | None = None
    ttl_seconds: int = Field(default=86400, ge=1)
    validity: ValidityInterval | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class SyncArchitectureRequest(BaseModel):
    proposed_architecture: dict[str, Any] = Field(default_factory=dict)
    implementation_evidence: dict[str, Any] | None = None
    commit_sha: str = Field(default="", max_length=64)
    source_uri: str = Field(default="", max_length=512)
    owner: str = Field(default="envior-foundry", max_length=128)


class RecordRuntimeObservationRequest(BaseModel):
    node_id: str = Field(..., min_length=1, max_length=128)
    observed_p95_latency_ms: float | None = Field(default=None, ge=0.0)
    observed_error_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    saturation_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    requests_per_second: float | None = Field(default=None, ge=0.0)
    monthly_cost_usd: float | None = Field(default=None, ge=0.0)
    runtime_collector: str = Field(default="envior-telemetry", max_length=128)
    source_uri: str = Field(default="", max_length=512)
    observed_at: datetime | None = None


class ChangeImpactRequest(BaseModel):
    target_node_id: str = Field(..., min_length=1, max_length=128)
    max_depth: int = Field(default=6, ge=1, le=20)
    as_of: datetime | None = None


class MigrationPathRequest(BaseModel):
    target_node_ids: list[str] = Field(..., min_length=1)
    as_of: datetime | None = None
