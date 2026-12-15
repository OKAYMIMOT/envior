"""UI-22 — Evolution: Engineering Control Plane data models.

Defines typed Pydantic v2 contracts for ENVIOR's controlled self-improvement
interface (Master Specification Section 10):
- Monitored telemetry domains (with explicit ``Not instrumented`` default)
- 9-stage controlled improvement lifecycle (Observe -> Diagnose -> Propose ->
  Experiment -> Evaluate -> Approve -> Release -> Monitor -> Rolled Back)
- Safe self-modification guardrails (isolated branches/envs, immutable approval
  policy, server-side RBAC, rollback plans, failed experiments as evidence,
  and evidence-gated learning claims)
- Evaluation dashboard strictly separating model benchmarks from engineering
  product-quality evaluations
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated container blueprint for self-evolution experiment runs",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 contracts for proposals, domains, and evaluations",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane endpoints for evolution lifecycle & UI",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Approval, release, and rollback notification transport blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent reliability telemetry and handoff attribution models",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Retrieval relevance & engineering memory quality signal contracts",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Gradual feature-flagged release & reversible rollback control",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Resource/cost estimate and benchmark cost-accounting patterns",
    },
}


class EvolutionTab(StrEnum):
    """Primary sub-views within the Evolution Engineering Control Plane."""

    DOMAINS = "domains"
    PROPOSALS = "proposals"
    EVALUATIONS = "evaluations"
    GUARDRAILS = "guardrails"


class MonitoredDomainId(StrEnum):
    """The 11 canonical monitored domains from Master Spec Section 10.1."""

    REPOSITORY_INGESTION = "repository_ingestion"
    CAPABILITY_EXTRACTION = "capability_extraction"
    COMPATIBILITY_COMPOSITION = "compatibility_composition"
    ENGINEERING_MEMORY = "engineering_memory"
    DISCOVERY_EVIDENCE = "discovery_evidence"
    PROJECT_FACTORY = "project_factory"
    INDEPENDENT_VERIFIER = "independent_verifier"
    AGENT_RELIABILITY = "agent_reliability"
    MODEL_QUALITY_COST = "model_quality_cost"
    UI_USABILITY_ACCESSIBILITY = "ui_usability_accessibility"
    RUNTIME_SECURITY_INFRA = "runtime_security_infra"


class DomainInstrumentationState(StrEnum):
    """Telemetry instrumentation state — never fabricate scores when uninstrumented."""

    NOT_INSTRUMENTED = "not_instrumented"
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    CRITICAL = "critical"


class ImprovementStage(StrEnum):
    """Controlled self-improvement lifecycle stages (Spec Section 10.2)."""

    OBSERVE = "observe"
    DIAGNOSE = "diagnose"
    PROPOSE = "propose"
    EXPERIMENT = "experiment"
    EVALUATE = "evaluate"
    APPROVE = "approve"
    RELEASE = "release"
    MONITOR = "monitor"
    ROLLED_BACK = "rolled_back"
    FAILED_EVIDENCE = "failed_evidence"
    REJECTED = "rejected"


class BenchmarkKind(StrEnum):
    """Strict separation between model benchmarks and product-quality evaluations."""

    MODEL_BENCHMARK = "model_benchmark"
    ENGINEERING_PRODUCT_QUALITY = "engineering_product_quality"


class MonitoredDomainSnapshot(BaseModel):
    """Operational telemetry snapshot for one of the 11 monitored domains."""

    domain_id: MonitoredDomainId
    label: str
    description: str
    state: DomainInstrumentationState = DomainInstrumentationState.NOT_INSTRUMENTED
    status_label: str = "Not instrumented"
    score: float | None = Field(default=None, ge=0.0, le=100.0)
    sample_count: int = Field(default=0, ge=0)
    telemetry_source: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    observed_at: datetime | None = None


class ApprovalPolicySpec(BaseModel):
    """Immutable approval policy attached to an evolution proposal."""

    required_permission: str = "env:deploy"
    requires_human_approval: bool = True
    requires_isolated_experiment: bool = True
    requires_independent_verification: bool = True
    requires_rollback_plan: bool = True
    policy_immutable: bool = True


class ProposalAuditEntry(BaseModel):
    """Immutable audit log entry for every state transition or blocked action."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    actor: str
    role: str
    action: str
    from_stage: str | None = None
    to_stage: str | None = None
    outcome: str = "allowed"
    detail: str = ""


class LearningClaimRecord(BaseModel):
    """Evidence-backed learning claim (Spec §10.3: must prove changed future result)."""

    claim_id: str
    proposal_id: str
    evaluation_run_id: str
    summary: str
    baseline_pass_rate: float = Field(ge=0.0, le=1.0)
    candidate_pass_rate: float = Field(ge=0.0, le=1.0)
    measured_delta: float
    verified_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    verified_by: str


class FailedExperimentEvidence(BaseModel):
    """Immutable evidence record created whenever an experiment fails (Spec §10.3)."""

    evidence_id: str
    proposal_id: str
    branch_name: str
    failure_summary: str
    failure_categories: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    recorded_by: str = "system"


class EvolutionProposal(BaseModel):
    """Controlled self-improvement proposal with all 12 required Spec §10.2 fields."""

    proposal_id: str
    title: str
    stage: ImprovementStage = ImprovementStage.PROPOSE
    version: int = Field(default=1, ge=1)
    created_by: str = "engineer"
    # Spec §10.2 required fields:
    problem_statement: str
    evidence_refs: list[str] = Field(default_factory=list)
    affected_subsystem: str
    owners: list[str] = Field(default_factory=list)
    root_cause_hypothesis: str
    proposed_change: str
    expected_benefit: str
    success_criteria: list[str] = Field(default_factory=list)
    risks_and_regressions: list[str] = Field(default_factory=list)
    scope_files_and_services: list[str] = Field(default_factory=list)
    required_tests: list[str] = Field(default_factory=list)
    evaluation_dataset: str
    resource_cost_estimate: str | None = None
    approval_policy: ApprovalPolicySpec = Field(default_factory=ApprovalPolicySpec)
    rollback_plan: str
    rollback_tested: bool = False
    result_summary: str | None = None
    post_release_observation: str | None = None
    # Isolation, verification & governance state:
    isolated_branch: str | None = None
    isolated_environment: bool = False
    touches_production_config: bool = False
    touches_production_data: bool = False
    tests_passed: bool = False
    independent_verification_passed: bool = False
    human_approved_by: str | None = None
    human_approved_at: datetime | None = None
    linked_workspace_id: str | None = None
    linked_evaluation_id: str | None = None
    learning_claims: list[LearningClaimRecord] = Field(default_factory=list)
    audit_trail: list[ProposalAuditEntry] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class EvaluationBenchmarkRun(BaseModel):
    """Actual benchmark evaluation run (Spec §10.4)."""

    run_id: str
    benchmark_kind: BenchmarkKind
    dataset_id: str
    dataset_version: str
    task_definition: str
    baseline_label: str
    candidate_label: str
    evaluation_method: str
    baseline_pass_rate: float = Field(ge=0.0, le=1.0)
    candidate_pass_rate: float = Field(ge=0.0, le=1.0)
    pass_rate_delta: float = 0.0
    failure_categories: dict[str, int] = Field(default_factory=dict)
    human_review_required: bool = False
    human_review_status: str = "not_required"
    human_reviewer: str | None = None
    cost_usd: float | None = Field(default=None, ge=0.0)
    latency_ms: float | None = Field(default=None, ge=0.0)
    statistical_limitations: str = "Small sample size; interpret delta cautiously."
    decision: str = "pending"
    release_status: str = "not_released"
    proposal_id: str | None = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SafeModificationStatus(BaseModel):
    """Summary of enforced safe self-modification invariants (Spec §10.3)."""

    isolated_experiments_enforced: bool = True
    production_config_and_data_protected: bool = True
    destructive_actions_require_authorization: bool = True
    approval_policy_self_modification_blocked: bool = True
    independent_verification_before_promotion: bool = True
    human_approval_required_for_promotion: bool = True
    rollback_required_and_reversible: bool = True
    failed_experiments_preserved_as_evidence: bool = True
    learning_claims_require_measured_delta: bool = True
    blocked_policy_mutation_attempts: int = 0
    protected_branches: list[str] = Field(default_factory=list)
    protected_policy_paths: list[str] = Field(default_factory=list)


class EvaluationDashboardSnapshot(BaseModel):
    """Evaluation dashboard with strict separation of model vs product quality."""

    model_benchmark_runs: list[EvaluationBenchmarkRun] = Field(default_factory=list)
    engineering_quality_runs: list[EvaluationBenchmarkRun] = Field(default_factory=list)
    separation_notice: str = (
        "Model benchmark results are kept strictly separate from engineering "
        "product-quality results. A faster model is not necessarily a better "
        "engineering model."
    )


class EvolutionControlPlaneSnapshot(BaseModel):
    """Top-level read model for the UI-22 Evolution Engineering Control Plane."""

    active_tab: EvolutionTab = EvolutionTab.DOMAINS
    simulated_telemetry: bool = False
    monitored_domains: list[MonitoredDomainSnapshot] = Field(default_factory=list)
    instrumented_domain_count: int = 0
    uninstrumented_domain_count: int = 0
    proposals: list[EvolutionProposal] = Field(default_factory=list)
    failed_experiment_evidence: list[FailedExperimentEvidence] = Field(default_factory=list)
    evaluation_dashboard: EvaluationDashboardSnapshot = Field(
        default_factory=EvaluationDashboardSnapshot
    )
    safe_modification_status: SafeModificationStatus = Field(
        default_factory=SafeModificationStatus
    )
    upstream_p8_counts: dict[str, int] = Field(default_factory=dict)
    l3_capabilities_reused: list[str] = Field(
        default_factory=lambda: list(L3_VERIFIED_CAPABILITIES.keys())
    )
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
