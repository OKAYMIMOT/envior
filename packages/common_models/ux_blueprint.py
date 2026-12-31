"""Canonical data contracts for UI-09 — Interactive Architecture Blueprint.

Implements Section 7.3 (Blueprint) of the ENVIOR UI/UX Master Specification:
typed nodes and edges with stable identities, provenance, security/requirement/
provenance/risk overlays, subsystem collapse, dependency highlighting, version
diffing, accessible table projections, and standard architecture exports.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

BLUEPRINT_SCHEMA_VERSION = "1.0.0"
UNKNOWN_VALUE = "unknown"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class BlueprintNodeType(StrEnum):
    """Canonical architecture domains represented in a Project Blueprint."""

    FRONTEND_SURFACE = "frontend_surface"
    BACKEND_SERVICE = "backend_service"
    DATA_STORE = "data_store"
    API_EVENT_FLOW = "api_event_flow"
    EXTERNAL_INTEGRATION = "external_integration"
    AI_MODEL_PROVIDER = "ai_model_provider"
    AUTH_BOUNDARY = "auth_boundary"
    SECRETS_BOUNDARY = "secrets_boundary"
    RUNTIME_DEPLOYMENT = "runtime_deployment"
    OBSERVABILITY_TEST = "observability_test"


class BlueprintSourceType(StrEnum):
    """Provenance origin of an architecture component."""

    REUSED = "reused"
    GENERATED = "generated"
    EXTERNAL = "external"
    USER_PROVIDED = "user_provided"
    UNKNOWN = "unknown"


class BlueprintVerificationState(StrEnum):
    """Canonical verification statuses (never collapses NOT_RUN/BLOCKED/WAIVED into PASS)."""

    PASS = "PASS"
    FAIL = "FAIL"
    NOT_RUN = "NOT_RUN"
    BLOCKED = "BLOCKED"
    WAIVED = "WAIVED"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class EdgeDirection(StrEnum):
    """Data-flow direction on a Blueprint edge."""

    UNIDIRECTIONAL = "unidirectional"
    BIDIRECTIONAL = "bidirectional"
    UNKNOWN = "unknown"


class BlueprintOverlayKind(StrEnum):
    """Supported analytical overlays on the Blueprint graph and table."""

    SECURITY_BOUNDARY = "security_boundary"
    REQUIREMENT_COVERAGE = "requirement_coverage"
    CAPABILITY_PROVENANCE = "capability_provenance"
    RISK_VERIFICATION = "risk_verification"


class BlueprintExportFormat(StrEnum):
    """Standard architecture export formats."""

    MERMAID = "mermaid"
    JSON = "json"
    C4_STRUCTURIZR = "c4_structurizr"


class BlueprintChangeEntry(BaseModel):
    """Auditable change history entry for a Blueprint node or revision."""

    revision: int = Field(..., ge=1)
    timestamp: datetime = Field(default_factory=_utcnow)
    actor: str = Field(default="system", min_length=1)
    summary: str = Field(..., min_length=1)


class BlueprintNode(BaseModel):
    """Typed Blueprint architecture node matching Master Spec 7.3 contract.

    Unknown metadata defaults explicitly to ``"unknown"`` so the UI never
    invents or fabricates unverified values.
    """

    id: str = Field(..., min_length=1)
    type: BlueprintNodeType
    name: str = Field(..., min_length=1)
    subsystem: str = Field(default="core", min_length=1)
    description: str = Field(default=UNKNOWN_VALUE)
    responsibility: str = Field(default=UNKNOWN_VALUE)
    interfaces: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    data_ownership: str = Field(default=UNKNOWN_VALUE)
    security_classification: str = Field(default=UNKNOWN_VALUE)
    source_type: BlueprintSourceType = Field(default=BlueprintSourceType.UNKNOWN)
    source_reference: str = Field(default=UNKNOWN_VALUE)
    pinned_version_or_commit: str = Field(default=UNKNOWN_VALUE)
    requirements: list[str] = Field(default_factory=list)
    tests: list[str] = Field(default_factory=list)
    maturity: str = Field(default=UNKNOWN_VALUE)
    verification_state: BlueprintVerificationState = Field(
        default=BlueprintVerificationState.NOT_RUN
    )
    risks: list[str] = Field(default_factory=list)
    alternatives: list[str] = Field(default_factory=list)
    change_history: list[BlueprintChangeEntry] = Field(default_factory=list)


class BlueprintEdge(BaseModel):
    """Typed Blueprint architecture edge matching Master Spec 7.3 contract."""

    id: str = Field(..., min_length=1)
    source_id: str = Field(..., min_length=1)
    target_id: str = Field(..., min_length=1)
    relationship_type: str = Field(default="depends_on", min_length=1)
    direction: EdgeDirection = Field(default=EdgeDirection.UNIDIRECTIONAL)
    protocol_or_contract: str = Field(default=UNKNOWN_VALUE)
    data_classification: str = Field(default=UNKNOWN_VALUE)
    failure_behavior: str = Field(default=UNKNOWN_VALUE)
    verification_state: BlueprintVerificationState = Field(
        default=BlueprintVerificationState.NOT_RUN
    )


class BlueprintSubsystemSummary(BaseModel):
    """Subsystem grouping metadata for expand/collapse controls."""

    subsystem_id: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    node_ids: list[str] = Field(default_factory=list)
    node_count: int = 0
    collapsed: bool = False


class BlueprintOverlayAnnotation(BaseModel):
    """Per-entity overlay badge/highlight for graph and table views."""

    entity_id: str = Field(..., min_length=1)
    entity_kind: str = Field(default="node")  # "node" | "edge"
    overlay: BlueprintOverlayKind
    severity: str = Field(
        default="info"
    )  # "info" | "verified" | "warning" | "critical" | "unknown"
    label: str = Field(..., min_length=1)
    detail: str = Field(default="")


class BlueprintOverlayReport(BaseModel):
    """Computed overlay annotations across the active Blueprint."""

    overlay: BlueprintOverlayKind
    annotations: list[BlueprintOverlayAnnotation] = Field(default_factory=list)
    summary: dict[str, int] = Field(default_factory=dict)


class BlueprintDependencyHighlight(BaseModel):
    """Upstream and downstream dependency graph for a selected Blueprint node."""

    node_id: str = Field(..., min_length=1)
    upstream_node_ids: list[str] = Field(default_factory=list)
    downstream_node_ids: list[str] = Field(default_factory=list)
    connecting_edge_ids: list[str] = Field(default_factory=list)


class BlueprintTableRow(BaseModel):
    """Accessible tabular representation of a Blueprint node."""

    id: str
    name: str
    type: BlueprintNodeType
    subsystem: str
    source_type: BlueprintSourceType
    source_reference: str
    pinned_version_or_commit: str
    maturity: str
    verification_state: BlueprintVerificationState
    security_classification: str
    requirement_count: int
    test_count: int
    risk_count: int
    dependency_count: int


class BlueprintDiff(BaseModel):
    """Version comparison between two Blueprint revisions."""

    project_id: str
    from_revision: int
    to_revision: int
    added_node_ids: list[str] = Field(default_factory=list)
    removed_node_ids: list[str] = Field(default_factory=list)
    modified_node_ids: list[str] = Field(default_factory=list)
    added_edge_ids: list[str] = Field(default_factory=list)
    removed_edge_ids: list[str] = Field(default_factory=list)
    modified_edge_ids: list[str] = Field(default_factory=list)
    field_changes: dict[str, dict[str, dict[str, Any]]] = Field(default_factory=dict)


class BlueprintExportResult(BaseModel):
    """Standard architecture export payload."""

    project_id: str
    revision: int
    format: BlueprintExportFormat
    media_type: str
    content: str


class BlueprintDocument(BaseModel):
    """Complete versioned Project Blueprint model."""

    schema_version: str = Field(default=BLUEPRINT_SCHEMA_VERSION)
    project_id: str = Field(..., min_length=1)
    project_name: str = Field(..., min_length=1)
    revision: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    l3_capabilities_reused: list[str] = Field(default_factory=list)
    nodes: list[BlueprintNode] = Field(default_factory=list)
    edges: list[BlueprintEdge] = Field(default_factory=list)
    subsystems: list[BlueprintSubsystemSummary] = Field(default_factory=list)
    collapsed_subsystems: list[str] = Field(default_factory=list)
    revision_notes: str = Field(default="Initial Blueprint revision")
