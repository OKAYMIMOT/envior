"""P8-02 — Self-improvement proposal and prioritization engine data models.

Defines typed Pydantic v2 contracts for turning P8-01 detected weaknesses into
bounded work packages with root-cause analysis, candidate interventions,
documented rejected alternatives, baseline/target metrics, regression risk
assessments, dependencies, rollback plans, and human approval / protected-control
gates.

Reuses P8-01 contracts and ENVIOR L3-verified capability patterns
(instructor-data-models, instructor-api-subsystem, instructor-container-blueprint,
resend-python-container-blueprint, openai-swarm-data-models,
qdrant-client-data-models, unleash-client-python-container-blueprint,
stripe-python-api-subsystem).
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from packages.common_models.self_improvement_signals import (
    L3_VERIFIED_CAPABILITIES,
    ConfidenceLevel,
    DetectionReport,
    EffortSize,
    ImprovementProposal,
    MeasuredEvidence,
    SeverityLevel,
    SignalCategory,
)

P8_02_REUSED_L3_CAPABILITIES: list[str] = list(L3_VERIFIED_CAPABILITIES.keys())


class ApprovalStatus(StrEnum):
    """Lifecycle state of a work package's human approval gate."""

    AUTO_APPROVED = "auto_approved"
    PENDING_REVIEW = "pending_review"
    BLOCKED_PROTECTED_CONTROL = "blocked_protected_control"
    APPROVED = "approved"
    REJECTED = "rejected"


class ProtectedControlCategory(StrEnum):
    """Protected ENVIOR control surfaces that cannot be modified without review."""

    AUTHENTICATION_RBAC = "authentication_rbac"
    SECURITY_SANDBOX = "security_sandbox"
    VERIFICATION_GATE = "verification_gate"
    MODEL_ROUTING_POLICY = "model_routing_policy"
    DATABASE_MIGRATIONS = "database_migrations"
    CONTROL_PLANE_ENTRYPOINT = "control_plane_entrypoint"
    BILLING_QUOTAS = "billing_quotas"
    CI_RELEASE_GATE = "ci_release_gate"


class MetricTarget(BaseModel):
    """Measurable baseline metric and target metric for a self-improvement proposal."""

    metric_name: str = Field(..., min_length=1)
    baseline_value: float
    target_value: float
    unit: str = Field(default="ratio", min_length=1)
    direction: Literal["increase", "decrease"]
    minimum_improvement_delta: float = Field(..., gt=0.0)
    measurement_source: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_target_direction(self) -> MetricTarget:
        if self.direction == "increase" and self.target_value <= self.baseline_value:
            raise ValueError(
                "For direction='increase', target_value must be strictly greater than baseline_value."
            )
        if self.direction == "decrease" and self.target_value >= self.baseline_value:
            raise ValueError(
                "For direction='decrease', target_value must be strictly less than baseline_value."
            )
        return self


class RootCauseAnalysis(BaseModel):
    """Structured root-cause analysis derived from measured evidence."""

    primary_cause: str = Field(..., min_length=1)
    contributing_factors: list[str] = Field(..., min_length=1)
    affected_components: list[str] = Field(..., min_length=1)
    evidence_ids: list[str] = Field(..., min_length=1)
    confidence: ConfidenceLevel
    hypothesis_summary: str = Field(..., min_length=1)


class CandidateIntervention(BaseModel):
    """Candidate engineering intervention (either selected or explicitly rejected)."""

    intervention_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    selected: bool = False
    rejection_reason: str | None = None
    estimated_effort: EffortSize
    estimated_risk: SeverityLevel
    expected_impact_score: float = Field(..., ge=0.0, le=1.0)
    target_files_or_modules: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_rejection_reason(self) -> CandidateIntervention:
        if not self.selected and (not self.rejection_reason or not self.rejection_reason.strip()):
            raise ValueError(
                "Rejected candidate interventions must document a non-empty rejection_reason."
            )
        return self


class RegressionRiskAssessment(BaseModel):
    """Assessment of regression risk, blast radius, guardrails, and protected controls."""

    risk_score: float = Field(..., ge=0.0, le=1.0)
    risk_level: SeverityLevel
    blast_radius: list[str] = Field(..., min_length=1)
    potential_regressions: list[str] = Field(..., min_length=1)
    guardrail_metrics: list[str] = Field(..., min_length=1)
    mitigation_steps: list[str] = Field(..., min_length=1)
    touches_protected_control: bool = False
    protected_controls_touched: list[ProtectedControlCategory] = Field(default_factory=list)

    @model_validator(mode="after")
    def _sync_protected_control_flags(self) -> RegressionRiskAssessment:
        if self.protected_controls_touched and not self.touches_protected_control:
            raise ValueError(
                "touches_protected_control must be True when protected_controls_touched is non-empty."
            )
        if self.touches_protected_control and not self.protected_controls_touched:
            raise ValueError(
                "protected_controls_touched must list at least one category when touches_protected_control is True."
            )
        return self


class ProposalDependency(BaseModel):
    """Explicit prerequisite or dependency for a bounded work package."""

    dependency_id: str = Field(..., min_length=1)
    dependency_type: Literal["module", "capability", "proposal", "benchmark", "approval"]
    name: str = Field(..., min_length=1)
    blocking: bool = True
    reason: str = Field(..., min_length=1)


class RollbackPlan(BaseModel):
    """Concrete, verifiable rollback plan for reversing a self-improvement change."""

    strategy: Literal["git_revert", "feature_flag_disable", "config_restore", "canary_abort"]
    trigger_conditions: list[str] = Field(..., min_length=1)
    steps: list[str] = Field(..., min_length=1)
    verification_checks: list[str] = Field(..., min_length=1)
    max_recovery_minutes: int = Field(..., gt=0, le=1440)
    automated_rollback_supported: bool = True


class HumanApprovalPolicy(BaseModel):
    """Configurable thresholds governing when human approval is mandatory."""

    high_risk_threshold: float = Field(default=0.60, ge=0.0, le=1.0)
    min_approvers_for_high_risk: int = Field(default=1, ge=1, le=5)
    min_approvers_for_protected_control: int = Field(default=2, ge=1, le=5)
    allow_auto_approve_low_risk: bool = True
    max_effort_for_auto_approve: EffortSize = EffortSize.S


class ApprovalRecord(BaseModel):
    """Immutable audit record of a human reviewer's decision."""

    reviewer_id: str = Field(..., min_length=1)
    decision: Literal["approved", "rejected"]
    rationale: str = Field(..., min_length=1)
    reviewed_protected_controls: bool = False
    decided_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ApprovalGate(BaseModel):
    """Enforcement gate preventing unreviewed high-risk or protected-control changes."""

    requires_human_approval: bool
    required_approvals: int = Field(default=0, ge=0)
    approvals_received: list[ApprovalRecord] = Field(default_factory=list)
    status: ApprovalStatus
    reasons: list[str] = Field(default_factory=list)
    protected_control_review_required: bool = False
    can_execute: bool = False

    @model_validator(mode="after")
    def _enforce_gate_invariants(self) -> ApprovalGate:
        if self.protected_control_review_required:
            if not self.requires_human_approval:
                raise ValueError(
                    "Protected-control changes must always set requires_human_approval=True."
                )
            if self.required_approvals < 1:
                raise ValueError(
                    "Protected-control changes must require at least 1 explicit reviewer."
                )
            if self.status == ApprovalStatus.AUTO_APPROVED:
                raise ValueError("Protected-control changes can never be auto_approved.")

        if self.requires_human_approval and self.status == ApprovalStatus.AUTO_APPROVED:
            raise ValueError("A gate requiring human approval cannot have status=auto_approved.")

        if self.can_execute:
            if self.status in (
                ApprovalStatus.PENDING_REVIEW,
                ApprovalStatus.BLOCKED_PROTECTED_CONTROL,
                ApprovalStatus.REJECTED,
            ):
                raise ValueError(f"can_execute cannot be True when status is '{self.status}'.")
            if self.requires_human_approval:
                valid_approvals = [
                    rec
                    for rec in self.approvals_received
                    if rec.decision == "approved"
                    and (
                        not self.protected_control_review_required
                        or rec.reviewed_protected_controls
                    )
                ]
                if len(valid_approvals) < self.required_approvals:
                    raise ValueError(
                        "can_execute cannot be True before required approvals are recorded."
                    )
        return self


class PrioritizationWeights(BaseModel):
    """Weights used to rank bounded work packages."""

    impact_weight: float = Field(default=0.35, ge=0.0, le=1.0)
    confidence_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    risk_penalty_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    effort_penalty_weight: float = Field(default=0.15, ge=0.0, le=1.0)


class BoundedWorkPackage(BaseModel):
    """Complete P8-02 bounded self-improvement proposal ready for prioritization & review."""

    package_id: str = Field(..., min_length=1)
    source_proposal_id: str = Field(..., min_length=1)
    source_cluster_id: str = Field(..., min_length=1)
    category: SignalCategory
    title: str = Field(..., min_length=1)
    scope_summary: str = Field(..., min_length=1)
    non_goals: list[str] = Field(..., min_length=1)
    root_cause_analysis: RootCauseAnalysis
    selected_intervention: CandidateIntervention
    rejected_alternatives: list[CandidateIntervention] = Field(..., min_length=1)
    expected_outcome: MetricTarget
    regression_risk: RegressionRiskAssessment
    dependencies: list[ProposalDependency] = Field(default_factory=list)
    rollback_plan: RollbackPlan
    approval_gate: ApprovalGate
    priority_score: float = Field(..., ge=0.0, le=1.0)
    priority_rank: int = Field(..., ge=1)
    evidence_links: list[MeasuredEvidence] = Field(..., min_length=1)
    reused_capabilities: list[str] = Field(
        default_factory=lambda: list(P8_02_REUSED_L3_CAPABILITIES)
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def _validate_package_acceptance_rules(self) -> BoundedWorkPackage:
        if not self.selected_intervention.selected:
            raise ValueError("selected_intervention must have selected=True.")

        for alt in self.rejected_alternatives:
            if alt.selected:
                raise ValueError("rejected_alternatives entries must have selected=False.")

        high_risk = self.regression_risk.risk_level in (
            SeverityLevel.HIGH,
            SeverityLevel.CRITICAL,
        )
        if high_risk and not self.approval_gate.requires_human_approval:
            raise ValueError("High-risk proposals must require explicit human approval.")

        if self.regression_risk.touches_protected_control:
            if not self.approval_gate.protected_control_review_required:
                raise ValueError(
                    "Proposals touching protected controls must require protected-control review."
                )
            if not self.approval_gate.requires_human_approval:
                raise ValueError(
                    "Proposals touching protected controls must require explicit human approval."
                )

        return self


class ProposalGenerationRequest(BaseModel):
    """Input payload to generate and prioritize P8-02 bounded work packages."""

    run_label: str = Field(default="default", min_length=1)
    proposals: list[ImprovementProposal] = Field(default_factory=list)
    detection_report: DetectionReport | None = None
    approval_policy: HumanApprovalPolicy = Field(default_factory=HumanApprovalPolicy)
    weights: PrioritizationWeights = Field(default_factory=PrioritizationWeights)

    @model_validator(mode="after")
    def _require_input_proposals(self) -> ProposalGenerationRequest:
        if not self.proposals and self.detection_report is None:
            raise ValueError("Provide either 'proposals' or 'detection_report'.")
        return self


class PrioritizationResult(BaseModel):
    """Output of the P8-02 proposal and prioritization engine."""

    plan_id: str = Field(..., min_length=1)
    run_label: str = Field(..., min_length=1)
    total_packages: int = Field(..., ge=0)
    auto_approved_count: int = Field(..., ge=0)
    human_approval_required_count: int = Field(..., ge=0)
    protected_control_gated_count: int = Field(..., ge=0)
    work_packages: list[BoundedWorkPackage] = Field(default_factory=list)
    reused_l3_capabilities: list[str] = Field(
        default_factory=lambda: list(P8_02_REUSED_L3_CAPABILITIES)
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
