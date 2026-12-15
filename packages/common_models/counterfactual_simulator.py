"""Canonical Pydantic schemas for P10-02 Counterfactual Architecture & Failure Simulator.

Reuses P3-01 ComponentDataFlowDiagram models and P4-05 FaultScenarioType /
IsolationContext / RetryPolicy models to simulate provider outages, dependency
failures, traffic growth, budget cuts, and data migration scenarios while
explicitly distinguishing actual simulation from model reasoning and validating
predictions against controlled fault tests.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.architecture_options import ComponentDataFlowDiagram
from packages.common_models.fault_injection import (
    FaultScenarioType,
    IsolationContext,
    RetryPolicy,
)

COUNTERFACTUAL_SIMULATOR_SCHEMA_VERSION = "1.0.0"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class CounterfactualScenarioType(StrEnum):
    """Canonical counterfactual scenarios required by P10-02."""

    PROVIDER_OUTAGE = "provider_outage"
    DEPENDENCY_FAILURE = "dependency_failure"
    TRAFFIC_GROWTH = "traffic_growth"
    BUDGET_CUT = "budget_cut"
    DATA_MIGRATION = "data_migration"


ALL_COUNTERFACTUAL_SCENARIOS: tuple[CounterfactualScenarioType, ...] = tuple(
    CounterfactualScenarioType
)


class EvidenceSourceMode(StrEnum):
    """Explicit epistemic distinction between simulation, reasoning, and fault testing."""

    ACTUAL_SIMULATION = "actual_simulation"
    MODEL_REASONING = "model_reasoning"
    CONTROLLED_FAULT_TEST = "controlled_fault_test"


class ComponentCapacityProfile(BaseModel):
    """Operational profile for an architecture component used in deterministic simulation."""

    model_config = ConfigDict(frozen=True)

    rps_capacity: float = Field(default=500.0, gt=0.0)
    monthly_cost_usd: float = Field(default=120.0, ge=0.0)
    baseline_latency_ms: float = Field(default=25.0, ge=0.0)
    critical: bool = True
    has_fallback: bool = False
    stateful: bool = False
    data_volume_gb: float = Field(default=0.0, ge=0.0)
    migration_throughput_mbps: float = Field(default=100.0, gt=0.0)
    redundancy_factor: int = Field(default=1, ge=1)


class CounterfactualArchitectureInput(BaseModel):
    """Architecture snapshot submitted to the counterfactual simulator."""

    project_slug: str = Field(min_length=1)
    architecture_id: str = Field(default_factory=lambda: _new_id("arch"))
    architecture_name: str = Field(min_length=1, default="proposed-architecture")
    diagram: ComponentDataFlowDiagram
    component_profiles: dict[str, ComponentCapacityProfile] = Field(default_factory=dict)
    baseline_rps: float = Field(default=100.0, gt=0.0)
    monthly_budget_usd: float = Field(default=1000.0, gt=0.0)
    target_availability_pct: float = Field(default=99.5, ge=0.0, le=100.0)
    target_p95_latency_ms: float = Field(default=250.0, gt=0.0)
    reused_capabilities: list[str] = Field(default_factory=list)


class CounterfactualScenarioSpec(BaseModel):
    """Specification for a single counterfactual scenario run."""

    scenario_type: CounterfactualScenarioType
    target_component_id: str | None = None
    traffic_multiplier: float = Field(default=10.0, gt=0.0)
    budget_multiplier: float = Field(default=0.5, gt=0.0, le=2.0)
    migration_window_minutes: float = Field(default=60.0, gt=0.0)
    description: str = Field(default="")


class SimulationClaim(BaseModel):
    """Individual analytical or simulated finding with explicit evidence mode."""

    claim_id: str = Field(default_factory=lambda: _new_id("claim"))
    evidence_mode: EvidenceSourceMode
    statement: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    basis: str = Field(min_length=1)


class ImpactPrediction(BaseModel):
    """Quantitative and qualitative impact forecast for a counterfactual scenario."""

    affected_components: list[str] = Field(default_factory=list)
    bottleneck_components: list[str] = Field(default_factory=list)
    blast_radius_pct: float = Field(ge=0.0, le=100.0)
    predicted_availability_pct: float = Field(ge=0.0, le=100.0)
    predicted_p95_latency_ms: float = Field(ge=0.0)
    predicted_monthly_cost_usd: float = Field(ge=0.0)
    estimated_recovery_time_ms: float = Field(ge=0.0)
    predicted_recoverable: bool = True
    predicted_data_loss_risk: bool = False
    sla_breached: bool = False
    degradation_severity: str = Field(
        default="low",
        pattern="^(none|low|medium|high|critical)$",
    )
    mitigations: list[str] = Field(default_factory=list)


class CounterfactualScenarioResult(BaseModel):
    """Result of evaluating one counterfactual scenario."""

    scenario_id: str = Field(default_factory=lambda: _new_id("cf"))
    scenario_type: CounterfactualScenarioType
    target_component_id: str | None = None
    primary_evidence_mode: EvidenceSourceMode
    prediction: ImpactPrediction
    claims: list[SimulationClaim] = Field(default_factory=list)
    tested_aspects: list[str] = Field(default_factory=list)
    reasoned_aspects: list[str] = Field(default_factory=list)
    mapped_fault_scenario: FaultScenarioType | None = None


class FaultValidationComparison(BaseModel):
    """Validation of a simulator prediction against a controlled P4-05 fault test."""

    scenario_id: str = Field(min_length=1)
    scenario_type: CounterfactualScenarioType
    fault_scenario: FaultScenarioType
    fault_report_id: str = Field(min_length=1)
    evidence_mode: EvidenceSourceMode = EvidenceSourceMode.CONTROLLED_FAULT_TEST
    predicted_recoverable: bool
    observed_recoverable: bool
    predicted_recovery_time_ms: float = Field(ge=0.0)
    observed_recovery_time_ms: float = Field(ge=0.0)
    predicted_data_loss_risk: bool
    observed_silent_data_loss: bool
    prediction_accurate: bool
    calibration_delta_ms: float
    validation_notes: list[str] = Field(default_factory=list)


class CounterfactualSimulationRequest(BaseModel):
    """Request payload for running a counterfactual simulation suite."""

    architecture: CounterfactualArchitectureInput
    scenarios: list[CounterfactualScenarioSpec] = Field(default_factory=list)
    validate_with_fault_tests: bool = False
    isolation: IsolationContext = Field(default_factory=IsolationContext)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)


class FaultValidationRequest(BaseModel):
    """Request payload for validating an existing simulation report with controlled fault tests."""

    isolation: IsolationContext = Field(default_factory=IsolationContext)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)


class CounterfactualSimulationReport(BaseModel):
    """Full counterfactual architecture simulation and fault-validation report."""

    report_id: str = Field(default_factory=lambda: _new_id("cfsim"))
    schema_version: str = Field(default=COUNTERFACTUAL_SIMULATOR_SCHEMA_VERSION)
    project_slug: str = Field(min_length=1)
    architecture_id: str = Field(min_length=1)
    architecture_name: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=_utcnow)
    reused_capabilities: list[str] = Field(default_factory=list)
    scenarios: list[CounterfactualScenarioResult] = Field(default_factory=list)
    fault_validations: list[FaultValidationComparison] = Field(default_factory=list)
    actual_simulation_count: int = Field(default=0, ge=0)
    model_reasoning_count: int = Field(default=0, ge=0)
    controlled_fault_test_count: int = Field(default=0, ge=0)
    validation_accuracy_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    overall_resilience_score: float = Field(default=0.0, ge=0.0, le=100.0)
    summary_recommendations: list[str] = Field(default_factory=list)


class ArchitectureComparisonRequest(BaseModel):
    """Compare two or more candidate architectures under identical counterfactual scenarios."""

    architectures: list[CounterfactualArchitectureInput] = Field(min_length=2)
    scenarios: list[CounterfactualScenarioSpec] = Field(default_factory=list)


class ArchitectureRankingEntry(BaseModel):
    """Ranked summary for one candidate architecture in a counterfactual comparison."""

    rank: int = Field(ge=1)
    architecture_id: str
    architecture_name: str
    report_id: str
    overall_resilience_score: float = Field(ge=0.0, le=100.0)
    sla_breach_count: int = Field(ge=0)
    total_bottlenecks: int = Field(ge=0)
    baseline_monthly_cost_usd: float = Field(ge=0.0)


class ArchitectureComparisonResult(BaseModel):
    """Side-by-side counterfactual comparison result across candidate architectures."""

    comparison_id: str = Field(default_factory=lambda: _new_id("cfcmp"))
    created_at: datetime = Field(default_factory=_utcnow)
    winner_architecture_id: str
    rankings: list[ArchitectureRankingEntry] = Field(default_factory=list)
    reports: list[CounterfactualSimulationReport] = Field(default_factory=list)
