"""Canonical versioned schemas for Architecture Option Generator (P3-01).

Defines structured models for architecture alternatives, component/data-flow
diagrams, stack and version selection, trust boundaries, persistence and
integration plans, deployment topology, reliability/recovery design,
cost/complexity estimates, trade-off/risk reports, architecture decision
records (ADRs), comparison matrices, and user approval workflows.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

ARCHITECTURE_OPTION_SCHEMA_VERSION = "1.0.0"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class ArchitectureStyle(StrEnum):
    MODULAR_REUSE = "modular_reuse"
    MONOLITH_FIRST = "monolith_first"
    SERVICE_ORIENTED = "service_oriented"


class OptionApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ComponentNode(BaseModel):
    """A component, service, module, interface, or data store in the architecture."""

    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    node_type: str = Field(default="module")
    trust_zone: str = Field(default="internal")
    source: str = Field(default="custom")  # "catalog_reuse" | "custom"
    capability_name: str | None = None
    maturity: str = Field(default="L0")


class DataFlowEdge(BaseModel):
    """Directed data or control flow between two architecture components."""

    source: str = Field(..., min_length=1)
    target: str = Field(..., min_length=1)
    relation: str = Field(default="depends_on")
    protocol: str = Field(default="in_process")
    crosses_trust_boundary: bool = False
    data_classification: str = Field(default="internal")


class ComponentDataFlowDiagram(BaseModel):
    """Structured component and data-flow graph with deterministic Mermaid view."""

    nodes: list[ComponentNode] = Field(default_factory=list)
    edges: list[DataFlowEdge] = Field(default_factory=list)
    mermaid: str = Field(default="")


class StackSelection(BaseModel):
    """Selected technology stack and pinned versions."""

    language: str = Field(default="python")
    runtime_version: str = Field(default="3.12")
    framework: str = Field(default="fastapi")
    framework_version: str = Field(default="0.115.x")
    packages: dict[str, str] = Field(default_factory=dict)
    container_base: str = Field(default="python:3.12-slim")


class TrustBoundary(BaseModel):
    """Explicit security boundary separating two trust zones."""

    name: str = Field(..., min_length=1)
    source_zone: str = Field(..., min_length=1)
    target_zone: str = Field(..., min_length=1)
    controls: list[str] = Field(default_factory=list)
    crossing_edges: list[str] = Field(default_factory=list)


class PersistencePlan(BaseModel):
    """Data persistence, schema migration, and backup plan."""

    primary_store: str = Field(default="postgresql:16")
    vector_store: str | None = None
    cache_store: str | None = None
    migration_strategy: str = Field(default="alembic versioned migrations")
    backup_policy: str = Field(default="daily automated snapshots with 14-day retention")
    entities: list[str] = Field(default_factory=list)


class IntegrationPlanItem(BaseModel):
    """External integration mapping and fallback design."""

    name: str = Field(..., min_length=1)
    provider: str = Field(default="")
    kind: str = Field(default="api")
    auth_method: str = Field(default="api_key")
    capability_reused: str | None = None
    fallback_strategy: str = Field(default="circuit breaker with retry and degraded response")


class DeploymentTopology(BaseModel):
    """Target deployment layout, scaling, and runtime units."""

    model: str = Field(..., min_length=1)
    hosting_target: str = Field(default="container_platform")
    environments: list[str] = Field(default_factory=lambda: ["dev", "staging", "prod"])
    scaling_strategy: str = Field(default="horizontal_autoscale")
    multi_az: bool = False
    units: list[dict[str, Any]] = Field(default_factory=list)


class ReliabilityRecoveryDesign(BaseModel):
    """Availability target, RPO/RTO, failure modes, and recovery strategy."""

    target_availability_pct: float = Field(default=99.5, gt=0.0, le=100.0)
    rto_minutes: int = Field(default=30, ge=1)
    rpo_minutes: int = Field(default=15, ge=0)
    failure_modes: list[str] = Field(default_factory=list)
    retry_and_fallback: list[str] = Field(default_factory=list)
    health_checks: list[str] = Field(default_factory=list)


class CostComplexityEstimate(BaseModel):
    """Estimated monthly infrastructure cost, complexity, and delivery effort."""

    monthly_cost_usd_min: float = Field(..., ge=0.0)
    monthly_cost_usd_max: float = Field(..., ge=0.0)
    cost_tier: str = Field(default="medium")  # "low" | "medium" | "high"
    complexity_score: int = Field(..., ge=1, le=10)
    operational_overhead: str = Field(default="medium")
    estimated_delivery_days: int = Field(..., ge=1)
    uncertainty_notes: list[str] = Field(default_factory=list)


class RiskItem(BaseModel):
    """Structured architecture risk with severity and mitigation."""

    severity: str = Field(default="medium")  # "low" | "medium" | "high" | "critical"
    description: str = Field(..., min_length=1)
    mitigation: str = Field(..., min_length=1)


class TradeOffRiskReport(BaseModel):
    """Structured trade-offs, risks, lock-in, and reuse ratio."""

    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    risks: list[RiskItem] = Field(default_factory=list)
    reversibility: str = Field(default="medium")  # "high" | "medium" | "low"
    lock_in_level: str = Field(default="low")  # "low" | "medium" | "high"
    reuse_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


class ConstraintCheckResult(BaseModel):
    """Result of evaluating a single mandatory or advisory constraint."""

    constraint_id: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    mandatory: bool = True
    satisfied: bool = True
    reason: str = Field(default="")


class ArchitectureDecisionRecord(BaseModel):
    """Lightweight Architecture Decision Record (ADR) for traceability."""

    adr_id: str = Field(default_factory=lambda: _new_id("adr"), min_length=1)
    title: str = Field(..., min_length=1)
    status: str = Field(default="proposed")  # "proposed" | "accepted" | "superseded" | "rejected"
    context: str = Field(..., min_length=1)
    decision: str = Field(..., min_length=1)
    consequences: list[str] = Field(default_factory=list)
    alternatives_considered: list[str] = Field(default_factory=list)
    linked_option_id: str | None = None
    decided_by: str = Field(default="envior-architecture-generator")
    decided_at: datetime = Field(default_factory=_utcnow)


class ArchitectureOption(BaseModel):
    """A complete candidate project architecture option."""

    option_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    style: ArchitectureStyle
    summary: str = Field(..., min_length=1)
    viable: bool = True
    mandatory_constraints_satisfied: bool = True
    constraint_checks: list[ConstraintCheckResult] = Field(default_factory=list)
    reused_capabilities: list[dict[str, Any]] = Field(default_factory=list)
    custom_work: list[str] = Field(default_factory=list)
    dependencies: dict[str, Any] = Field(default_factory=dict)
    diagram: ComponentDataFlowDiagram
    stack: StackSelection
    trust_boundaries: list[TrustBoundary] = Field(default_factory=list)
    persistence: PersistencePlan
    integrations: list[IntegrationPlanItem] = Field(default_factory=list)
    deployment: DeploymentTopology
    reliability: ReliabilityRecoveryDesign
    cost_complexity: CostComplexityEstimate
    trade_off_risk: TradeOffRiskReport
    score: float = 0.0
    assumptions: list[str] = Field(default_factory=list)


class ArchitectureComparisonRow(BaseModel):
    """Single row in the side-by-side architecture comparison matrix."""

    option_id: str
    name: str
    style: ArchitectureStyle
    viable: bool
    score: float
    reuse_ratio: float
    reused_capability_count: int
    custom_work_count: int
    monthly_cost_usd_min: float
    monthly_cost_usd_max: float
    complexity_score: int
    operational_overhead: str
    trust_boundary_count: int
    target_availability_pct: float
    recommended: bool = False


class ArchitectureComparisonMatrix(BaseModel):
    """Side-by-side comparison matrix for user decision-making."""

    option_set_id: str
    recommended_option_id: str | None = None
    viable_count: int = 0
    rows: list[ArchitectureComparisonRow] = Field(default_factory=list)


class ArchitectureOptionSet(BaseModel):
    """Generated set of architecture alternatives, comparison, ADRs, and approval state."""

    schema_version: str = ARCHITECTURE_OPTION_SCHEMA_VERSION
    option_set_id: str = Field(default_factory=lambda: _new_id("archset"), min_length=1)
    project_id: str = Field(..., min_length=1)
    project_name: str = Field(..., min_length=1)
    generated_at: datetime = Field(default_factory=_utcnow)
    verified_pool_size: int = 0
    viable_count: int = 0
    options: list[ArchitectureOption] = Field(default_factory=list)
    no_viable_explanation: str | None = None
    recommended_option_id: str | None = None
    comparison: ArchitectureComparisonMatrix
    adrs: list[ArchitectureDecisionRecord] = Field(default_factory=list)
    approval_status: OptionApprovalStatus = OptionApprovalStatus.PENDING
    approved_option_id: str | None = None
    approved_by: str | None = None
    approved_at: datetime | None = None
    approval_notes: str = Field(default="")
