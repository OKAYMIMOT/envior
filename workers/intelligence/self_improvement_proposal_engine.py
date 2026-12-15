"""P8-02 — Self-improvement proposal and prioritization engine.

Turns P8-01 detected weaknesses (ImprovementProposal / DetectionReport) into
bounded work packages containing:
- Root-cause analysis linked to measured evidence
- Selected candidate intervention plus documented rejected alternatives
- Expected measurable outcome with baseline metric and target metric
- Regression risk assessment and protected-control detection
- Explicit dependencies
- Verifiable rollback plan
- Human approval threshold and protected-control review gate
- Deterministic priority scoring and ranking
"""

from __future__ import annotations

import hashlib
from typing import Any

from packages.common_models.self_improvement_proposals import (
    P8_02_REUSED_L3_CAPABILITIES,
    ApprovalGate,
    ApprovalRecord,
    ApprovalStatus,
    BoundedWorkPackage,
    CandidateIntervention,
    HumanApprovalPolicy,
    MetricTarget,
    PrioritizationResult,
    PrioritizationWeights,
    ProposalDependency,
    ProposalGenerationRequest,
    ProtectedControlCategory,
    RegressionRiskAssessment,
    RollbackPlan,
    RootCauseAnalysis,
)
from packages.common_models.self_improvement_signals import (
    EffortSize,
    ImprovementProposal,
    MeasuredEvidence,
    SeverityLevel,
    SignalCategory,
)

_EFFORT_ORDER: dict[EffortSize, int] = {
    EffortSize.XS: 0,
    EffortSize.S: 1,
    EffortSize.M: 2,
    EffortSize.L: 3,
    EffortSize.XL: 4,
}

_PROTECTED_CONTROL_RULES: tuple[tuple[ProtectedControlCategory, tuple[str, ...]], ...] = (
    (
        ProtectedControlCategory.AUTHENTICATION_RBAC,
        ("auth", "rbac", "permission", "jwt", "oauth", "session", "token_policy"),
    ),
    (
        ProtectedControlCategory.SECURITY_SANDBOX,
        ("sandbox", "security", "policy_guard", "secret", "firewall", "isolation"),
    ),
    (
        ProtectedControlCategory.VERIFICATION_GATE,
        ("verifier", "verification", "adversarial_review", "promotion_gate"),
    ),
    (
        ProtectedControlCategory.MODEL_ROUTING_POLICY,
        ("model_routing", "model_policy", "select_allowed_model"),
    ),
    (
        ProtectedControlCategory.DATABASE_MIGRATIONS,
        ("db/", "database", "migration", "alembic", "schema_migration"),
    ),
    (
        ProtectedControlCategory.CONTROL_PLANE_ENTRYPOINT,
        ("control-plane/app/main.py", "apps/control-plane/app/main.py"),
    ),
    (
        ProtectedControlCategory.BILLING_QUOTAS,
        ("billing", "quota", "stripe", "budget_enforcement"),
    ),
    (
        ProtectedControlCategory.CI_RELEASE_GATE,
        (".github/workflows", "release_gate", "ci_gate", "branch_protection"),
    ),
)

_INCREASE_CATEGORIES: frozenset[SignalCategory] = frozenset(
    {
        SignalCategory.LOW_RETRIEVAL_PRECISION,
        SignalCategory.USER_FEEDBACK,
    }
)

_CATEGORY_RCA_TEMPLATES: dict[SignalCategory, tuple[str, list[str]]] = {
    SignalCategory.REPEATED_FAILED_TASKS: (
        "Recurring pre-condition or contract mismatch causes repeated task execution failures.",
        [
            "Missing pre-execution input schema or dependency validation",
            "Insufficient regression coverage for the failing task signature",
        ],
    ),
    SignalCategory.HIGH_REPAIR_REWORK_RATE: (
        "Ambiguous task specifications or incomplete context packs trigger multi-round repair loops.",
        [
            "Suboptimal context pack symbol selection prior to code generation",
            "Late detection of lint/test contract violations after patch generation",
        ],
    ),
    SignalCategory.LOW_RETRIEVAL_PRECISION: (
        "Retrieval ranking and filtering admit noisy or stale chunks into context packs.",
        [
            "Unbalanced lexical vs. semantic retrieval weights",
            "Missing component-scoped relevance thresholds",
        ],
    ),
    SignalCategory.EXPENSIVE_MODEL_ROUTING: (
        "Model router escalates routine tasks to high-cost tiers without cache or budget damping.",
        [
            "Overly aggressive complexity escalation thresholds",
            "Low prompt/context cache hit reuse on repeated patterns",
        ],
    ),
    SignalCategory.UI_TASK_ABANDONMENT: (
        "User workflow friction or unclear progressive disclosure causes mid-task drop-off.",
        [
            "High cognitive load or unclear error recovery states in the primary flow",
            "Missing accessibility or latency feedback during long-running steps",
        ],
    ),
    SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE: (
        "Verification assertions are miscalibrated against ground-truth acceptance criteria.",
        [
            "Brittle heuristic assertions producing false positives or missed defects",
            "Drift between verifier rule definitions and current runtime contracts",
        ],
    ),
    SignalCategory.PRODUCTION_INCIDENT: (
        "Unhandled runtime fault or missing circuit-breaker allowed an operational failure.",
        [
            "Insufficient fault-injection and boundary error handling",
            "Lack of automated degradation or fast rollback triggers",
        ],
    ),
    SignalCategory.USER_FEEDBACK: (
        "Repeated user friction signals indicate a gap between output behavior and user expectations.",
        [
            "Missing acceptance criteria covering real user edge cases",
            "Unclear status reporting or workflow defaults",
        ],
    ),
}

_CATEGORY_GUARDRAILS: dict[SignalCategory, list[str]] = {
    SignalCategory.REPEATED_FAILED_TASKS: [
        "overall_task_success_rate",
        "regression_suite_pass_rate",
    ],
    SignalCategory.HIGH_REPAIR_REWORK_RATE: [
        "first_pass_verification_rate",
        "mean_task_latency_seconds",
    ],
    SignalCategory.LOW_RETRIEVAL_PRECISION: [
        "retrieval_recall_at_k",
        "context_pack_build_latency_ms",
    ],
    SignalCategory.EXPENSIVE_MODEL_ROUTING: [
        "verified_outcome_quality_score",
        "task_completion_rate",
    ],
    SignalCategory.UI_TASK_ABANDONMENT: [
        "wcag_accessibility_score",
        "ui_page_load_latency_ms",
    ],
    SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE: [
        "verifier_false_negative_rate",
        "verifier_false_positive_rate",
    ],
    SignalCategory.PRODUCTION_INCIDENT: [
        "service_availability_slo",
        "error_budget_burn_rate",
    ],
    SignalCategory.USER_FEEDBACK: [
        "task_completion_rate",
        "regression_suite_pass_rate",
    ],
}

_CATEGORY_CAPABILITIES: dict[SignalCategory, list[str]] = {
    SignalCategory.REPEATED_FAILED_TASKS: [
        "instructor-data-models",
        "openai-swarm-data-models",
    ],
    SignalCategory.HIGH_REPAIR_REWORK_RATE: [
        "instructor-data-models",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
    ],
    SignalCategory.LOW_RETRIEVAL_PRECISION: [
        "qdrant-client-data-models",
        "instructor-data-models",
    ],
    SignalCategory.EXPENSIVE_MODEL_ROUTING: [
        "stripe-python-api-subsystem",
        "unleash-client-python-container-blueprint",
    ],
    SignalCategory.UI_TASK_ABANDONMENT: [
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
    ],
    SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE: [
        "instructor-container-blueprint",
        "unleash-client-python-container-blueprint",
    ],
    SignalCategory.PRODUCTION_INCIDENT: [
        "resend-python-container-blueprint",
        "unleash-client-python-container-blueprint",
        "instructor-container-blueprint",
    ],
    SignalCategory.USER_FEEDBACK: [
        "resend-python-container-blueprint",
        "instructor-api-subsystem",
    ],
}


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


def _stable_id(prefix: str, seed: str) -> str:
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def _normalize_path(path: str) -> str:
    return path.strip().replace("\\", "/").lower()


def detect_protected_controls(components: list[str]) -> list[ProtectedControlCategory]:
    """Identify any protected ENVIOR control surfaces touched by the given components."""
    matched: list[ProtectedControlCategory] = []
    normalized = [_normalize_path(comp) for comp in components]
    for category, tokens in _PROTECTED_CONTROL_RULES:
        if any(token in comp for comp in normalized for token in tokens):
            matched.append(category)
    return matched


class SelfImprovementProposalEngine:
    """Engine that converts P8-01 proposals into prioritized bounded work packages."""

    def generate(self, request: ProposalGenerationRequest) -> PrioritizationResult:
        """Build, score, gate, and rank bounded work packages from detected weaknesses."""
        input_proposals: list[ImprovementProposal] = list(request.proposals)
        if request.detection_report is not None:
            seen_ids = {p.proposal_id for p in input_proposals}
            for prop in request.detection_report.proposals:
                if prop.proposal_id not in seen_ids:
                    input_proposals.append(prop)
                    seen_ids.add(prop.proposal_id)

        scored_packages: list[tuple[float, BoundedWorkPackage]] = []
        for prop in input_proposals:
            pkg = self._build_work_package(
                proposal=prop,
                policy=request.approval_policy,
                weights=request.weights,
            )
            scored_packages.append((pkg.priority_score, pkg))

        scored_packages.sort(
            key=lambda item: (
                item[0],
                not item[1].regression_risk.touches_protected_control,
                item[1].package_id,
            ),
            reverse=True,
        )

        ranked_packages: list[BoundedWorkPackage] = []
        for rank, (_, pkg) in enumerate(scored_packages, start=1):
            ranked_packages.append(pkg.model_copy(update={"priority_rank": rank}))

        auto_approved = sum(
            1 for p in ranked_packages if p.approval_gate.status == ApprovalStatus.AUTO_APPROVED
        )
        human_required = sum(
            1 for p in ranked_packages if p.approval_gate.requires_human_approval
        )
        protected_gated = sum(
            1 for p in ranked_packages if p.approval_gate.protected_control_review_required
        )

        plan_seed = (
            f"{request.run_label}:{','.join(p.package_id for p in ranked_packages)}"
        )
        return PrioritizationResult(
            plan_id=_stable_id("p8plan", plan_seed),
            run_label=request.run_label,
            total_packages=len(ranked_packages),
            auto_approved_count=auto_approved,
            human_approval_required_count=human_required,
            protected_control_gated_count=protected_gated,
            work_packages=ranked_packages,
            reused_l3_capabilities=list(P8_02_REUSED_L3_CAPABILITIES),
        )

    def _build_work_package(
        self,
        proposal: ImprovementProposal,
        policy: HumanApprovalPolicy,
        weights: PrioritizationWeights,
    ) -> BoundedWorkPackage:
        primary_evidence = proposal.evidence_links[0]
        rca = self._build_root_cause_analysis(proposal)
        selected, rejected = self._build_interventions(proposal)
        expected_outcome = self._build_expected_outcome(proposal, primary_evidence)
        regression_risk = self._build_regression_risk(proposal, selected)
        approval_gate = self._build_approval_gate(proposal, regression_risk, policy)
        dependencies = self._build_dependencies(proposal, regression_risk, approval_gate)
        rollback_plan = self._build_rollback_plan(proposal, regression_risk)
        priority_score = self._compute_priority_score(proposal, regression_risk, weights)

        package_id = _stable_id(
            "p8pkg",
            f"{proposal.proposal_id}:{proposal.cluster_id}:{selected.intervention_id}",
        )
        reused = _CATEGORY_CAPABILITIES.get(
            proposal.category,
            ["instructor-data-models", "instructor-api-subsystem"],
        )

        return BoundedWorkPackage(
            package_id=package_id,
            source_proposal_id=proposal.proposal_id,
            source_cluster_id=proposal.cluster_id,
            category=proposal.category,
            title=f"Bounded improvement: {proposal.title}",
            scope_summary=(
                f"Address {proposal.category.value} in "
                f"{', '.join(proposal.affected_components)} via '{selected.title}'."
            ),
            non_goals=[
                "Do not refactor unrelated subsystems outside the listed affected components.",
                "Do not relax existing verification, security, or model-routing guardrails.",
            ],
            root_cause_analysis=rca,
            selected_intervention=selected,
            rejected_alternatives=rejected,
            expected_outcome=expected_outcome,
            regression_risk=regression_risk,
            dependencies=dependencies,
            rollback_plan=rollback_plan,
            approval_gate=approval_gate,
            priority_score=priority_score,
            priority_rank=1,
            evidence_links=list(proposal.evidence_links),
            reused_capabilities=reused,
        )

    def _build_root_cause_analysis(
        self, proposal: ImprovementProposal
    ) -> RootCauseAnalysis:
        primary_cause, contributing = _CATEGORY_RCA_TEMPLATES[proposal.category]
        evidence_ids = [ev.evidence_id for ev in proposal.evidence_links]
        primary_ev = proposal.evidence_links[0]
        hypothesis = (
            f"Evidence {primary_ev.evidence_id} shows {primary_ev.metric_name}="
            f"{primary_ev.observed_value:.4g} ({primary_ev.unit}) against threshold "
            f"{primary_ev.threshold_value:.4g} across {len(evidence_ids)} evidence record(s) "
            f"in {', '.join(proposal.affected_components)}."
        )
        return RootCauseAnalysis(
            primary_cause=primary_cause,
            contributing_factors=list(contributing),
            affected_components=list(proposal.affected_components),
            evidence_ids=evidence_ids,
            confidence=proposal.estimates.confidence.level,
            hypothesis_summary=hypothesis,
        )

    def _build_interventions(
        self, proposal: ImprovementProposal
    ) -> tuple[CandidateIntervention, list[CandidateIntervention]]:
        components = list(proposal.affected_components)
        impact = proposal.estimates.impact.score
        effort = proposal.estimates.effort.size
        risk = proposal.estimates.risk.level

        selected = CandidateIntervention(
            intervention_id=_stable_id("intv-sel", f"{proposal.proposal_id}:targeted"),
            title=f"Targeted bounded fix for {proposal.category.value}",
            description=proposal.recommended_focus,
            selected=True,
            rejection_reason=None,
            estimated_effort=effort,
            estimated_risk=risk,
            expected_impact_score=round(_clamp(impact), 4),
            target_files_or_modules=components,
        )

        rejected_broad = CandidateIntervention(
            intervention_id=_stable_id("intv-rej1", f"{proposal.proposal_id}:rewrite"),
            title=f"Full subsystem rewrite for {components[0]}",
            description=(
                f"Replace the entire {components[0]} subsystem with a greenfield implementation."
            ),
            selected=False,
            rejection_reason=(
                "Rejected: disproportionate blast radius, high regression risk, and violates "
                "bounded small-PR discipline."
            ),
            estimated_effort=EffortSize.XL,
            estimated_risk=SeverityLevel.CRITICAL,
            expected_impact_score=round(_clamp(impact + 0.05), 4),
            target_files_or_modules=components,
        )

        rejected_noop = CandidateIntervention(
            intervention_id=_stable_id("intv-rej2", f"{proposal.proposal_id}:threshold"),
            title="Relax detection or verification thresholds without code changes",
            description=(
                "Increase tolerance thresholds so the weakness signal no longer triggers."
            ),
            selected=False,
            rejection_reason=(
                "Rejected: masks the underlying defect and violates non-negotiable quality "
                "rules against removing necessary verification."
            ),
            estimated_effort=EffortSize.XS,
            estimated_risk=SeverityLevel.HIGH,
            expected_impact_score=0.05,
            target_files_or_modules=components,
        )

        return selected, [rejected_broad, rejected_noop]

    def _build_expected_outcome(
        self,
        proposal: ImprovementProposal,
        primary_ev: MeasuredEvidence,
    ) -> MetricTarget:
        baseline = float(primary_ev.observed_value)
        threshold = float(primary_ev.threshold_value)

        if proposal.category in _INCREASE_CATEGORIES:
            direction = "increase"
            if primary_ev.unit == "ratio":
                desired = max(threshold + 0.05, baseline + 0.10)
                target = min(0.99, desired)
                if target <= baseline:
                    target = min(1.0, baseline + 0.01)
            else:
                # e.g., user satisfaction score out of 5.0
                desired = max(threshold + 0.5, baseline + 0.6)
                target = min(5.0, desired)
                if target <= baseline:
                    target = baseline + 0.1
            delta = max(0.001, round(target - baseline, 4))
        else:
            direction = "decrease"
            if primary_ev.unit == "ratio":
                desired = min(threshold * 0.80, baseline * 0.70)
                target = max(0.0, desired)
                if target >= baseline:
                    target = max(0.0, baseline - 0.01)
            else:
                desired = min(threshold * 0.80, baseline * 0.65)
                target = max(0.0, desired)
                if target >= baseline:
                    target = baseline - 0.5
            delta = max(0.001, round(baseline - target, 4))

        return MetricTarget(
            metric_name=primary_ev.metric_name,
            baseline_value=round(baseline, 4),
            target_value=round(target, 4),
            unit=primary_ev.unit,
            direction=direction,
            minimum_improvement_delta=delta,
            measurement_source=primary_ev.source_system.value,
        )

    def _build_regression_risk(
        self,
        proposal: ImprovementProposal,
        selected: CandidateIntervention,
    ) -> RegressionRiskAssessment:
        all_paths = list(
            dict.fromkeys([*proposal.affected_components, *selected.target_files_or_modules])
        )
        protected_controls = detect_protected_controls(all_paths)
        if (
            proposal.category == SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE
            and ProtectedControlCategory.VERIFICATION_GATE not in protected_controls
        ):
            protected_controls.append(ProtectedControlCategory.VERIFICATION_GATE)

        touches_protected = bool(protected_controls) or proposal.estimates.risk.protected_path_touched
        if touches_protected and not protected_controls:
            protected_controls = [ProtectedControlCategory.SECURITY_SANDBOX]

        risk_score = proposal.estimates.risk.score
        risk_level = proposal.estimates.risk.level
        if touches_protected and risk_score < 0.65:
            risk_score = 0.65
            risk_level = SeverityLevel.HIGH

        guardrails = list(
            _CATEGORY_GUARDRAILS.get(
                proposal.category,
                ["regression_suite_pass_rate", "error_rate"],
            )
        )
        potential_regressions = [
            f"Unintended behavioral regression in {all_paths[0]} callers",
            f"Degradation of guardrail metric '{guardrails[0]}'",
        ]
        if touches_protected:
            potential_regressions.append(
                "Potential weakening of protected control invariants: "
                + ", ".join(c.value for c in protected_controls)
            )

        mitigation_steps = [
            "Execute full unit and integration regression suite in an isolated self-dev workspace.",
            "Compare baseline vs. candidate metrics against held-out benchmark cases before merge.",
        ]
        if touches_protected:
            mitigation_steps.append(
                "Require independent security/verifier human review before any merge or rollout."
            )

        return RegressionRiskAssessment(
            risk_score=round(_clamp(risk_score), 4),
            risk_level=risk_level,
            blast_radius=all_paths,
            potential_regressions=potential_regressions,
            guardrail_metrics=guardrails,
            mitigation_steps=mitigation_steps,
            touches_protected_control=touches_protected,
            protected_controls_touched=protected_controls,
        )

    def _build_approval_gate(
        self,
        proposal: ImprovementProposal,
        regression_risk: RegressionRiskAssessment,
        policy: HumanApprovalPolicy,
    ) -> ApprovalGate:
        reasons: list[str] = []
        protected = regression_risk.touches_protected_control
        high_risk = (
            regression_risk.risk_level in (SeverityLevel.HIGH, SeverityLevel.CRITICAL)
            or regression_risk.risk_score >= policy.high_risk_threshold
        )
        effort_exceeds_auto = (
            _EFFORT_ORDER[proposal.estimates.effort.size]
            > _EFFORT_ORDER[policy.max_effort_for_auto_approve]
        )

        if protected:
            controls_str = ", ".join(c.value for c in regression_risk.protected_controls_touched)
            reasons.append(f"Touches protected control(s): {controls_str}.")
        if high_risk:
            reasons.append(
                f"Risk score {regression_risk.risk_score:.2f} ({regression_risk.risk_level.value}) "
                f"meets/exceeds high-risk threshold {policy.high_risk_threshold:.2f}."
            )
        if not policy.allow_auto_approve_low_risk:
            reasons.append("Policy disables automatic approval for all self-improvement proposals.")
        elif effort_exceeds_auto:
            reasons.append(
                f"Estimated effort '{proposal.estimates.effort.size.value}' exceeds "
                f"auto-approve ceiling '{policy.max_effort_for_auto_approve.value}'."
            )

        if protected:
            return ApprovalGate(
                requires_human_approval=True,
                required_approvals=max(
                    policy.min_approvers_for_protected_control,
                    policy.min_approvers_for_high_risk,
                ),
                approvals_received=[],
                status=ApprovalStatus.BLOCKED_PROTECTED_CONTROL,
                reasons=reasons,
                protected_control_review_required=True,
                can_execute=False,
            )

        if high_risk or not policy.allow_auto_approve_low_risk or effort_exceeds_auto:
            return ApprovalGate(
                requires_human_approval=True,
                required_approvals=policy.min_approvers_for_high_risk,
                approvals_received=[],
                status=ApprovalStatus.PENDING_REVIEW,
                reasons=reasons,
                protected_control_review_required=False,
                can_execute=False,
            )

        return ApprovalGate(
            requires_human_approval=False,
            required_approvals=0,
            approvals_received=[],
            status=ApprovalStatus.AUTO_APPROVED,
            reasons=["Low risk, bounded effort, and no protected controls touched."],
            protected_control_review_required=False,
            can_execute=True,
        )

    def _build_dependencies(
        self,
        proposal: ImprovementProposal,
        regression_risk: RegressionRiskAssessment,
        approval_gate: ApprovalGate,
    ) -> list[ProposalDependency]:
        deps: list[ProposalDependency] = [
            ProposalDependency(
                dependency_id=_stable_id("dep-bench", proposal.proposal_id),
                dependency_type="benchmark",
                name=f"baseline-benchmark:{proposal.category.value}",
                blocking=True,
                reason="Baseline metric measurement must be reproducible prior to candidate change.",
            )
        ]

        for cap in _CATEGORY_CAPABILITIES.get(proposal.category, [])[:2]:
            deps.append(
                ProposalDependency(
                    dependency_id=_stable_id("dep-cap", f"{proposal.proposal_id}:{cap}"),
                    dependency_type="capability",
                    name=cap,
                    blocking=False,
                    reason="Reuse L3-verified ENVIOR capability rather than rebuilding.",
                )
            )

        if approval_gate.requires_human_approval:
            dep_name = (
                "protected-control-human-review"
                if regression_risk.touches_protected_control
                else "human-approval-gate"
            )
            deps.append(
                ProposalDependency(
                    dependency_id=_stable_id("dep-appr", proposal.proposal_id),
                    dependency_type="approval",
                    name=dep_name,
                    blocking=True,
                    reason=(
                        f"Requires {approval_gate.required_approvals} explicit human approval(s) "
                        "before execution."
                    ),
                )
            )

        return deps

    def _build_rollback_plan(
        self,
        proposal: ImprovementProposal,
        regression_risk: RegressionRiskAssessment,
    ) -> RollbackPlan:
        if regression_risk.touches_protected_control:
            strategy = "git_revert"
            max_minutes = 10
        elif proposal.category in (
            SignalCategory.EXPENSIVE_MODEL_ROUTING,
            SignalCategory.LOW_RETRIEVAL_PRECISION,
        ):
            strategy = "feature_flag_disable"
            max_minutes = 5
        else:
            strategy = "git_revert"
            max_minutes = 15

        guardrail = regression_risk.guardrail_metrics[0]
        return RollbackPlan(
            strategy=strategy,
            trigger_conditions=[
                f"Guardrail metric '{guardrail}' regresses beyond tolerance.",
                "Any unit, integration, or security verification suite check fails post-change.",
            ],
            steps=[
                f"Trigger {strategy} for work package targeting {proposal.affected_components[0]}.",
                "Restore previous verified configuration/commit snapshot.",
                "Re-run smoke and regression verification suite to confirm baseline restoration.",
            ],
            verification_checks=[
                "pytest targeted regression suite passes 100%",
                f"Guardrail metric '{guardrail}' returns within baseline bounds",
            ],
            max_recovery_minutes=max_minutes,
            automated_rollback_supported=not regression_risk.touches_protected_control,
        )

    def _compute_priority_score(
        self,
        proposal: ImprovementProposal,
        regression_risk: RegressionRiskAssessment,
        weights: PrioritizationWeights,
    ) -> float:
        impact = proposal.estimates.impact.score
        confidence = proposal.estimates.confidence.score
        risk = regression_risk.risk_score
        effort = proposal.estimates.effort.score

        total_w = (
            weights.impact_weight
            + weights.confidence_weight
            + weights.risk_penalty_weight
            + weights.effort_penalty_weight
        )
        if total_w <= 0.0:
            return 0.0

        raw = (
            weights.impact_weight * impact
            + weights.confidence_weight * confidence
            + weights.risk_penalty_weight * (1.0 - risk)
            + weights.effort_penalty_weight * (1.0 - effort)
        ) / total_w
        return round(_clamp(raw), 4)


class ProposalEngineRegistry:
    """In-memory registry for P8-02 plans, bounded work packages, and approval decisions."""

    def __init__(self, engine: SelfImprovementProposalEngine | None = None) -> None:
        self._engine = engine or SelfImprovementProposalEngine()
        self._plans: dict[str, PrioritizationResult] = {}
        self._packages: dict[str, BoundedWorkPackage] = {}

    def generate_and_store(self, request: ProposalGenerationRequest) -> PrioritizationResult:
        """Generate bounded work packages, store them, and return the prioritization result."""
        result = self._engine.generate(request)
        self._plans[result.plan_id] = result
        for pkg in result.work_packages:
            self._packages[pkg.package_id] = pkg
        return result

    def list_plans(self) -> list[dict[str, Any]]:
        """List summary metadata for all stored prioritization plans."""
        return [
            {
                "plan_id": plan.plan_id,
                "run_label": plan.run_label,
                "total_packages": plan.total_packages,
                "auto_approved_count": plan.auto_approved_count,
                "human_approval_required_count": plan.human_approval_required_count,
                "protected_control_gated_count": plan.protected_control_gated_count,
                "created_at": plan.created_at.isoformat(),
            }
            for plan in self._plans.values()
        ]

    def get_plan(self, plan_id: str) -> PrioritizationResult | None:
        return self._plans.get(plan_id)

    def list_packages(
        self,
        *,
        status: ApprovalStatus | None = None,
        requires_approval: bool | None = None,
        protected_only: bool = False,
    ) -> list[BoundedWorkPackage]:
        packages = list(self._packages.values())
        if status is not None:
            packages = [p for p in packages if p.approval_gate.status == status]
        if requires_approval is not None:
            packages = [
                p for p in packages if p.approval_gate.requires_human_approval == requires_approval
            ]
        if protected_only:
            packages = [p for p in packages if p.regression_risk.touches_protected_control]
        packages.sort(key=lambda p: (p.priority_score, -p.priority_rank), reverse=True)
        return packages

    def get_package(self, package_id: str) -> BoundedWorkPackage | None:
        return self._packages.get(package_id)

    def record_approval(
        self,
        package_id: str,
        record: ApprovalRecord,
    ) -> BoundedWorkPackage:
        """Record a human reviewer's approval or rejection and update execution clearance."""
        pkg = self._packages.get(package_id)
        if pkg is None:
            raise KeyError(f"Bounded work package '{package_id}' not found.")

        gate = pkg.approval_gate
        if any(existing.reviewer_id == record.reviewer_id for existing in gate.approvals_received):
            raise ValueError(
                f"Reviewer '{record.reviewer_id}' has already submitted a decision for '{package_id}'."
            )

        if (
            record.decision == "approved"
            and gate.protected_control_review_required
            and not record.reviewed_protected_controls
        ):
            raise ValueError(
                "Protected-control work packages require explicit protected-control review "
                "(reviewed_protected_controls=True)."
            )

        updated_records = [*gate.approvals_received, record]

        if record.decision == "rejected":
            new_status = ApprovalStatus.REJECTED
            can_execute = False
        else:
            valid_approvals = [
                rec
                for rec in updated_records
                if rec.decision == "approved"
                and (
                    not gate.protected_control_review_required
                    or rec.reviewed_protected_controls
                )
            ]
            if len(valid_approvals) >= gate.required_approvals:
                new_status = ApprovalStatus.APPROVED
                can_execute = True
            else:
                new_status = (
                    ApprovalStatus.BLOCKED_PROTECTED_CONTROL
                    if gate.protected_control_review_required
                    else ApprovalStatus.PENDING_REVIEW
                )
                can_execute = False

        updated_gate = ApprovalGate(
            requires_human_approval=gate.requires_human_approval,
            required_approvals=gate.required_approvals,
            approvals_received=updated_records,
            status=new_status,
            reasons=gate.reasons,
            protected_control_review_required=gate.protected_control_review_required,
            can_execute=can_execute,
        )
        updated_pkg = pkg.model_copy(update={"approval_gate": updated_gate})
        self._packages[package_id] = updated_pkg
        return updated_pkg

    def assert_executable(self, package_id: str) -> BoundedWorkPackage:
        """Verify that a work package has cleared all human & protected-control gates."""
        pkg = self._packages.get(package_id)
        if pkg is None:
            raise KeyError(f"Bounded work package '{package_id}' not found.")
        if not pkg.approval_gate.can_execute:
            raise PermissionError(
                f"Work package '{package_id}' cannot execute while status is "
                f"'{pkg.approval_gate.status.value}'."
            )
        return pkg
