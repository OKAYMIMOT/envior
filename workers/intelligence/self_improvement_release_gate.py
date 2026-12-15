"""P8-04 — Self-improvement evaluation and release gate engine.

Proves that a self-improvement candidate measurably improves ENVIOR before
allowing gradual, reversible production rollout:
1. Baseline vs. candidate benchmark comparison (target metric + guardrails).
2. Full relevant regression suite verification.
3. Security and verifier review (enforcing independent adversarial review
   whenever verifier or release-gate code is modified).
4. Performance and cost regression budget comparison.
5. Human approval enforcement (mandatory for high/critical risk, verifier
   changes, protected control touches, or when explicitly required).
6. Failed candidate rejection with automatic learning record retention.
7. Gradual, reversible rollout automation (shadow -> canary_10 -> canary_50
   -> full_production) with automatic or explicit rollback to rollback_ref.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from packages.common_models.engineering_task_benchmark import PromotionVerdict
from packages.common_models.self_improvement_proposals import ApprovalStatus
from packages.common_models.self_improvement_release_gate import (
    DEFAULT_ROLLOUT_SEQUENCE,
    P8_04_REUSED_L3_CAPABILITIES,
    ROLLOUT_STAGE_TRAFFIC_PERCENT,
    BenchmarkComparisonInput,
    BenchmarkComparisonResult,
    EvaluationGateReport,
    EvaluationGateRequest,
    GateStatus,
    HumanApprovalDecisionRequest,
    HumanApprovalRecord,
    LearningRecord,
    PerformanceCostComparisonInput,
    PerformanceCostComparisonResult,
    RegressionSuiteInput,
    RegressionSuiteResult,
    RolloutAdvanceRequest,
    RolloutPlan,
    RolloutRollbackRequest,
    RolloutStage,
    RolloutStatus,
    RolloutStepEvent,
    SecurityAndVerifierReviewInput,
    SecurityAndVerifierReviewResult,
)
from packages.common_models.self_improvement_signals import SeverityLevel

_VERIFIER_PATH_TOKENS: tuple[str, ...] = (
    "verifier",
    "verification_center",
    "security_verification",
    "browser_verification",
    "performance_verification",
    "release_gate",
    "self_improvement_release_gate",
)


def _is_verifier_file(path: str) -> bool:
    normalized = path.replace("\\", "/").lower()
    return any(token in normalized for token in _VERIFIER_PATH_TOKENS)


class SelfImprovementReleaseGateEngine:
    """Stateless evaluator for all P8-04 release gate checks."""

    def evaluate_benchmark(self, data: BenchmarkComparisonInput) -> BenchmarkComparisonResult:
        """Verify candidate improves target metric and violates zero guardrails."""
        tm = data.target_metric
        baseline = tm.baseline_value
        candidate = data.candidate_target_value

        if tm.direction == "increase":
            observed_delta = round(candidate - baseline, 6)
            target_improved = candidate > baseline
            meets_target_value = candidate >= tm.target_value
        else:
            observed_delta = round(baseline - candidate, 6)
            target_improved = candidate < baseline
            meets_target_value = candidate <= tm.target_value

        meets_minimum_delta = observed_delta >= tm.minimum_improvement_delta

        reasons: list[str] = []
        if not target_improved:
            reasons.append(
                f"Target metric '{tm.metric_name}' did not improve in direction '{tm.direction}' "
                f"(baseline={baseline}, candidate={candidate})."
            )
        elif not meets_minimum_delta:
            reasons.append(
                f"Target metric '{tm.metric_name}' improvement delta {observed_delta} is below "
                f"minimum_improvement_delta {tm.minimum_improvement_delta}."
            )

        guardrail_violations: list[str] = []
        for g in data.guardrails:
            if g.direction == "increase":
                regression = round(g.baseline_value - g.candidate_value, 6)
            else:
                regression = round(g.candidate_value - g.baseline_value, 6)
            if regression > g.max_regression_tolerance:
                violation = (
                    f"Guardrail '{g.metric_name}' regressed by {regression} {g.unit} "
                    f"(baseline={g.baseline_value}, candidate={g.candidate_value}, "
                    f"max_tolerance={g.max_regression_tolerance})."
                )
                guardrail_violations.append(violation)
                reasons.append(violation)

        passed = target_improved and meets_minimum_delta and len(guardrail_violations) == 0
        return BenchmarkComparisonResult(
            target_metric_name=tm.metric_name,
            baseline_value=baseline,
            target_value=tm.target_value,
            candidate_value=candidate,
            observed_delta=observed_delta,
            target_improved=target_improved,
            meets_minimum_delta=meets_minimum_delta,
            meets_target_value=meets_target_value,
            guardrail_violations=guardrail_violations,
            passed=passed,
            reasons=reasons,
        )

    def evaluate_regression_suite(self, data: RegressionSuiteInput) -> RegressionSuiteResult:
        """Verify full relevant regression suite passes with zero failed tests."""
        pass_rate = round(data.passed_tests / data.total_tests, 6)
        reasons: list[str] = []
        if data.failed_tests > 0:
            reasons.append(
                f"Regression suite '{data.suite_name}' has {data.failed_tests} failed test(s)."
            )
        if data.passed_tests == 0:
            reasons.append(
                f"Regression suite '{data.suite_name}' recorded zero passing tests."
            )
        passed = data.failed_tests == 0 and data.passed_tests > 0
        return RegressionSuiteResult(
            suite_name=data.suite_name,
            total_tests=data.total_tests,
            passed_tests=data.passed_tests,
            failed_tests=data.failed_tests,
            pass_rate=pass_rate,
            passed=passed,
            reasons=reasons,
        )

    def evaluate_security_and_verifier(
        self, data: SecurityAndVerifierReviewInput
    ) -> SecurityAndVerifierReviewResult:
        """Verify security scan, verifier review, and independent adversarial review."""
        touches_verifier = data.touches_verifier or any(
            _is_verifier_file(path) for path in data.touched_files
        )
        blocking_reasons: list[str] = []

        security_passed = (
            data.security_scan_passed
            and data.critical_vulnerabilities == 0
            and data.high_vulnerabilities == 0
        )
        if not data.security_scan_passed:
            blocking_reasons.append("Security scan failed.")
        if data.critical_vulnerabilities > 0:
            blocking_reasons.append(
                f"Found {data.critical_vulnerabilities} critical security vulnerability(ies)."
            )
        if data.high_vulnerabilities > 0:
            blocking_reasons.append(
                f"Found {data.high_vulnerabilities} high security vulnerability(ies)."
            )

        verifier_passed = data.verifier_review_passed
        if not verifier_passed:
            blocking_reasons.append("Verifier review did not pass.")

        independent_required = touches_verifier
        independent_satisfied = True
        if independent_required:
            reviewer = (data.adversarial_reviewer_id or "").strip()
            author = data.author_agent_id.strip()
            if not data.adversarial_review_completed:
                independent_satisfied = False
                blocking_reasons.append(
                    "Verifier changes require a completed independent adversarial review."
                )
            if not reviewer:
                independent_satisfied = False
                blocking_reasons.append(
                    "Verifier changes require a non-empty adversarial_reviewer_id."
                )
            elif reviewer.lower() == author.lower():
                independent_satisfied = False
                blocking_reasons.append(
                    f"Adversarial reviewer '{reviewer}' must be independent from author '{author}'."
                )
            if data.adversarial_findings:
                independent_satisfied = False
                blocking_reasons.append(
                    f"Unresolved adversarial review findings ({len(data.adversarial_findings)}): "
                    + "; ".join(data.adversarial_findings)
                )

        passed = security_passed and verifier_passed and independent_satisfied
        return SecurityAndVerifierReviewResult(
            touches_verifier=touches_verifier,
            independent_adversarial_review_required=independent_required,
            independent_adversarial_review_satisfied=independent_satisfied,
            security_passed=security_passed,
            verifier_passed=verifier_passed,
            passed=passed,
            blocking_reasons=blocking_reasons,
        )

    def evaluate_performance_cost(
        self, data: PerformanceCostComparisonInput
    ) -> PerformanceCostComparisonResult:
        """Verify candidate latency and cost stay within regression budgets."""
        latency_delta_pct = round(
            (
                (data.candidate_p95_latency_ms - data.baseline_p95_latency_ms)
                / data.baseline_p95_latency_ms
            )
            * 100.0,
            4,
        )
        if data.baseline_cost_per_task_usd == 0.0:
            cost_delta_pct = 0.0 if data.candidate_cost_per_task_usd == 0.0 else 100.0
        else:
            cost_delta_pct = round(
                (
                    (data.candidate_cost_per_task_usd - data.baseline_cost_per_task_usd)
                    / data.baseline_cost_per_task_usd
                )
                * 100.0,
                4,
            )

        reasons: list[str] = []
        latency_within_budget = latency_delta_pct <= data.max_latency_regression_pct
        if not latency_within_budget:
            reasons.append(
                f"p95 latency regressed by {latency_delta_pct}% "
                f"(budget={data.max_latency_regression_pct}%)."
            )

        cost_within_budget = cost_delta_pct <= data.max_cost_regression_pct
        if not cost_within_budget:
            reasons.append(
                f"Cost per task regressed by {cost_delta_pct}% "
                f"(budget={data.max_cost_regression_pct}%)."
            )

        passed = latency_within_budget and cost_within_budget
        return PerformanceCostComparisonResult(
            latency_delta_pct=latency_delta_pct,
            cost_delta_pct=cost_delta_pct,
            latency_within_budget=latency_within_budget,
            cost_within_budget=cost_within_budget,
            passed=passed,
            reasons=reasons,
        )


class ReleaseGateRegistry:
    """In-memory registry for P8-04 evaluations, rollouts, and learning records."""

    def __init__(self, engine: SelfImprovementReleaseGateEngine | None = None) -> None:
        self._engine = engine or SelfImprovementReleaseGateEngine()
        self._evaluations: dict[str, EvaluationGateReport] = {}
        self._learning_records: dict[str, LearningRecord] = {}

    def _create_learning_record(
        self,
        *,
        evaluation_id: str,
        proposal_id: str,
        outcome: str,
        failure_categories: list[str],
        blocking_reasons: list[str],
        target_metric_name: str,
        observed_delta: float,
        lessons_summary: str,
    ) -> LearningRecord:
        record = LearningRecord(
            record_id=f"lr-{uuid4().hex[:12]}",
            evaluation_id=evaluation_id,
            proposal_id=proposal_id,
            outcome=outcome,  # type: ignore[arg-type]
            failure_categories=failure_categories,
            blocking_reasons=blocking_reasons,
            target_metric_name=target_metric_name,
            observed_delta=observed_delta,
            lessons_summary=lessons_summary,
        )
        self._learning_records[record.record_id] = record
        return record

    def _init_rollout_plan(self, report: EvaluationGateReport) -> RolloutPlan:
        return RolloutPlan(
            rollout_id=f"ro-{uuid4().hex[:12]}",
            evaluation_id=report.evaluation_id,
            proposal_id=report.proposal_id,
            current_stage=RolloutStage.NOT_STARTED,
            status=RolloutStatus.IDLE,
            current_traffic_percent=0,
            reversible=True,
            rollback_ref=report.rollback_ref,
            stage_sequence=list(DEFAULT_ROLLOUT_SEQUENCE),
            events=[],
        )

    def evaluate_and_store(self, request: EvaluationGateRequest) -> EvaluationGateReport:
        """Run all release gate checks, store the report, and retain learning records on failure."""
        evaluation_id = f"eval-{uuid4().hex[:12]}"
        benchmark_res = self._engine.evaluate_benchmark(request.benchmark)
        regression_res = self._engine.evaluate_regression_suite(request.regression_suite)
        sec_ver_res = self._engine.evaluate_security_and_verifier(request.security_verifier_review)
        perf_cost_res = self._engine.evaluate_performance_cost(request.performance_cost)

        blocking_reasons: list[str] = []
        failure_categories: list[str] = []

        if not benchmark_res.passed:
            failure_categories.append("benchmark_comparison")
            blocking_reasons.extend(benchmark_res.reasons)
        if not regression_res.passed:
            failure_categories.append("regression_suite")
            blocking_reasons.extend(regression_res.reasons)
        if not sec_ver_res.passed:
            failure_categories.append("security_and_verifier_review")
            blocking_reasons.extend(sec_ver_res.blocking_reasons)
        if not perf_cost_res.passed:
            failure_categories.append("performance_cost_comparison")
            blocking_reasons.extend(perf_cost_res.reasons)

        must_human_approve = (
            request.require_human_approval
            or request.risk_level in {SeverityLevel.HIGH, SeverityLevel.CRITICAL}
            or sec_ver_res.touches_verifier
            or len(request.touched_protected_controls) > 0
        )

        learning_record_id: str | None = None
        rollout_plan: RolloutPlan | None = None

        if blocking_reasons:
            verdict = PromotionVerdict.BLOCKED
            gate_status = GateStatus.FAILED
            human_approval = HumanApprovalRecord(
                required=must_human_approve,
                status=ApprovalStatus.REJECTED,
                decision_note="Automatically rejected by P8-04 release gate checks.",
                decided_at=datetime.now(UTC).isoformat(),
            )
            record = self._create_learning_record(
                evaluation_id=evaluation_id,
                proposal_id=request.proposal_id,
                outcome="rejected_candidate",
                failure_categories=failure_categories,
                blocking_reasons=blocking_reasons,
                target_metric_name=benchmark_res.target_metric_name,
                observed_delta=benchmark_res.observed_delta,
                lessons_summary=(
                    f"Candidate {request.candidate_commit_sha[:8]} rejected in "
                    f"{', '.join(failure_categories)}: {blocking_reasons[0]}"
                ),
            )
            learning_record_id = record.record_id
        elif must_human_approve:
            verdict = PromotionVerdict.NEEDS_REVIEW
            gate_status = GateStatus.PENDING_APPROVAL
            human_approval = HumanApprovalRecord(
                required=True,
                status=ApprovalStatus.PENDING_REVIEW,
            )
        else:
            verdict = PromotionVerdict.APPROVED
            gate_status = GateStatus.PASSED
            human_approval = HumanApprovalRecord(
                required=False,
                status=ApprovalStatus.AUTO_APPROVED,
                decision_note="Low-risk candidate passed all automated release gate checks.",
                decided_at=datetime.now(UTC).isoformat(),
            )

        report = EvaluationGateReport(
            evaluation_id=evaluation_id,
            proposal_id=request.proposal_id,
            workspace_id=request.workspace_id,
            candidate_commit_sha=request.candidate_commit_sha,
            rollback_ref=request.rollback_ref,
            verdict=verdict,
            gate_status=gate_status,
            benchmark_result=benchmark_res,
            regression_result=regression_res,
            security_verifier_result=sec_ver_res,
            performance_cost_result=perf_cost_res,
            human_approval=human_approval,
            blocking_reasons=blocking_reasons,
            learning_record_id=learning_record_id,
            rollout_plan=rollout_plan,
            reused_l3_capabilities=list(P8_04_REUSED_L3_CAPABILITIES),
        )
        if report.verdict == PromotionVerdict.APPROVED:
            report.rollout_plan = self._init_rollout_plan(report)

        self._evaluations[evaluation_id] = report
        return report

    def record_human_approval(
        self, evaluation_id: str, decision: HumanApprovalDecisionRequest
    ) -> EvaluationGateReport:
        """Approve or reject a pending self-improvement evaluation."""
        report = self._evaluations.get(evaluation_id)
        if report is None:
            raise KeyError(f"Evaluation '{evaluation_id}' not found.")
        if report.gate_status == GateStatus.FAILED:
            raise ValueError(
                f"Cannot record human approval for already-failed evaluation '{evaluation_id}'."
            )

        now = datetime.now(UTC).isoformat()
        if decision.approved:
            report.human_approval = HumanApprovalRecord(
                required=True,
                status=ApprovalStatus.APPROVED,
                reviewer_id=decision.reviewer_id,
                decision_note=decision.decision_note,
                decided_at=now,
            )
            report.verdict = PromotionVerdict.APPROVED
            report.gate_status = GateStatus.PASSED
            if report.rollout_plan is None:
                report.rollout_plan = self._init_rollout_plan(report)
        else:
            reason = f"Human reviewer '{decision.reviewer_id}' rejected: {decision.decision_note}"
            report.human_approval = HumanApprovalRecord(
                required=True,
                status=ApprovalStatus.REJECTED,
                reviewer_id=decision.reviewer_id,
                decision_note=decision.decision_note,
                decided_at=now,
            )
            report.verdict = PromotionVerdict.BLOCKED
            report.gate_status = GateStatus.FAILED
            report.blocking_reasons.append(reason)
            record = self._create_learning_record(
                evaluation_id=report.evaluation_id,
                proposal_id=report.proposal_id,
                outcome="rejected_candidate",
                failure_categories=["human_approval"],
                blocking_reasons=[reason],
                target_metric_name=report.benchmark_result.target_metric_name,
                observed_delta=report.benchmark_result.observed_delta,
                lessons_summary=reason,
            )
            report.learning_record_id = record.record_id
        return report

    def advance_rollout(
        self, evaluation_id: str, request: RolloutAdvanceRequest
    ) -> EvaluationGateReport:
        """Advance an approved rollout by one gradual stage, or auto-rollback on guardrail breach."""
        report = self._evaluations.get(evaluation_id)
        if report is None:
            raise KeyError(f"Evaluation '{evaluation_id}' not found.")
        if report.verdict != PromotionVerdict.APPROVED or report.rollout_plan is None:
            raise ValueError(
                f"Evaluation '{evaluation_id}' is not approved for production rollout."
            )

        plan = report.rollout_plan
        if plan.status == RolloutStatus.ROLLED_BACK:
            raise ValueError(
                f"Rollout '{plan.rollout_id}' was already rolled back and cannot be advanced."
            )
        if plan.status == RolloutStatus.COMPLETED:
            raise ValueError(
                f"Rollout '{plan.rollout_id}' has already reached full production."
            )

        if not request.guardrail_healthy:
            return self.rollback_release(
                evaluation_id,
                RolloutRollbackRequest(
                    actor=request.actor,
                    reason=(
                        f"Automatic rollback during stage '{plan.current_stage.value}' "
                        f"due to unhealthy rollout guardrails. {request.note}".strip()
                    ),
                ),
            )

        if plan.current_stage == RolloutStage.NOT_STARTED:
            next_stage = plan.stage_sequence[0]
        else:
            idx = plan.stage_sequence.index(plan.current_stage)
            next_stage = plan.stage_sequence[idx + 1]

        traffic = ROLLOUT_STAGE_TRAFFIC_PERCENT[next_stage]
        plan.current_stage = next_stage
        plan.current_traffic_percent = traffic
        plan.status = (
            RolloutStatus.COMPLETED
            if next_stage == plan.stage_sequence[-1]
            else RolloutStatus.IN_PROGRESS
        )
        plan.events.append(
            RolloutStepEvent(
                stage=next_stage,
                traffic_percent=traffic,
                status="applied",
                actor=request.actor,
                note=request.note or f"Advanced rollout to {next_stage.value} ({traffic}%).",
            )
        )
        return report

    def rollback_release(
        self, evaluation_id: str, request: RolloutRollbackRequest
    ) -> EvaluationGateReport:
        """Reverse an active or completed rollout back to rollback_ref and record learning."""
        report = self._evaluations.get(evaluation_id)
        if report is None:
            raise KeyError(f"Evaluation '{evaluation_id}' not found.")
        if report.rollout_plan is None:
            raise ValueError(f"Evaluation '{evaluation_id}' has no rollout plan to roll back.")

        plan = report.rollout_plan
        if plan.status == RolloutStatus.ROLLED_BACK:
            raise ValueError(f"Rollout '{plan.rollout_id}' is already rolled back.")

        previous_stage = plan.current_stage
        plan.current_stage = RolloutStage.ROLLED_BACK
        plan.current_traffic_percent = 0
        plan.status = RolloutStatus.ROLLED_BACK
        plan.rollback_reason = request.reason
        plan.events.append(
            RolloutStepEvent(
                stage=RolloutStage.ROLLED_BACK,
                traffic_percent=0,
                status="rolled_back",
                actor=request.actor,
                note=(
                    f"Rolled back from {previous_stage.value} to {plan.rollback_ref}: "
                    f"{request.reason}"
                ),
            )
        )
        record = self._create_learning_record(
            evaluation_id=report.evaluation_id,
            proposal_id=report.proposal_id,
            outcome="rolled_back_release",
            failure_categories=["production_rollout"],
            blocking_reasons=[request.reason],
            target_metric_name=report.benchmark_result.target_metric_name,
            observed_delta=report.benchmark_result.observed_delta,
            lessons_summary=(
                f"Release rolled back from {previous_stage.value} to {plan.rollback_ref}: "
                f"{request.reason}"
            ),
        )
        report.learning_record_id = record.record_id
        return report

    def get_evaluation(self, evaluation_id: str) -> EvaluationGateReport | None:
        return self._evaluations.get(evaluation_id)

    def list_evaluations(self) -> list[dict[str, Any]]:
        return [
            {
                "evaluation_id": r.evaluation_id,
                "proposal_id": r.proposal_id,
                "verdict": r.verdict.value,
                "gate_status": r.gate_status.value,
                "rollout_stage": (
                    r.rollout_plan.current_stage.value if r.rollout_plan else None
                ),
                "learning_record_id": r.learning_record_id,
                "evaluated_at": r.evaluated_at,
            }
            for r in self._evaluations.values()
        ]

    def list_learning_records(self) -> list[LearningRecord]:
        return list(self._learning_records.values())
