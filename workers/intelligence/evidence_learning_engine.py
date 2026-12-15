"""Evidence-Based Learning Engine for PR IA-19.

Improves future agent performance using verified successes and diagnosed
failures while enforcing strict evaluation gates, baseline comparisons,
regression detection, traceability, and rollback safety.
"""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from packages.common_models.evidence_learning_engine import (
    L3_VERIFIED_CAPABILITIES,
    AuditEntry,
    ExecutionOutcome,
    ExecutionPatternRecord,
    ExperimentMetrics,
    ExperimentStatus,
    FailureCategory,
    FailureCategorySummary,
    ImprovementSuggestion,
    ImprovementTarget,
    LearningExperiment,
    PromotionDecision,
    RegressionReport,
)

_FAILURE_TO_TARGET: dict[FailureCategory, ImprovementTarget] = {
    FailureCategory.PROMPT_AMBIGUITY: ImprovementTarget.PROMPT,
    FailureCategory.SCHEMA_VIOLATION: ImprovementTarget.PROMPT,
    FailureCategory.CONTEXT_GAP: ImprovementTarget.CONTEXT,
    FailureCategory.TOOL_MISUSE: ImprovementTarget.TOOL,
    FailureCategory.ROUTING_MISMATCH: ImprovementTarget.ROUTING,
    FailureCategory.TIMEOUT: ImprovementTarget.ROUTING,
    FailureCategory.OTHER: ImprovementTarget.PROMPT,
}


def _utc_now() -> datetime:
    return datetime.now(UTC)


class EvidenceLearningEngine:
    """Manages evidence-backed learning from verified successes and diagnosed failures.

    Guarantees:
    - Unverified outputs are quarantined and never enter trusted knowledge.
    - Every improvement suggestion is traceable to source execution patterns.
    - Production behavior is never silently rewritten; promotion requires
      independent evaluation, baseline comparison, and measurable gain.
    - Regressions are detected and block promotion; promoted or failed
      experiments can be rolled back to their preserved baseline snapshot.
    """

    def __init__(self, initial_configs: dict[ImprovementTarget, dict[str, Any]] | None = None) -> None:
        self._success_patterns: dict[str, ExecutionPatternRecord] = {}
        self._failure_patterns: dict[str, ExecutionPatternRecord] = {}
        self._quarantined_patterns: dict[str, ExecutionPatternRecord] = {}
        self._suggestions: dict[str, ImprovementSuggestion] = {}
        self._experiments: dict[str, LearningExperiment] = {}
        self._active_configs: dict[ImprovementTarget, dict[str, Any]] = (
            deepcopy(initial_configs) if initial_configs else {}
        )
        self._last_promoted_by_target: dict[ImprovementTarget, str] = {}

    @property
    def reused_capabilities(self) -> dict[str, dict[str, str]]:
        """Return the L3-verified ENVIOR capabilities reused by this engine."""
        return L3_VERIFIED_CAPABILITIES

    def record_execution_pattern(self, record: ExecutionPatternRecord) -> bool:
        """Record an execution pattern.

        Returns True if accepted into trusted knowledge, or False if
        quarantined because the output is unverified or lacks evidence.
        """
        is_trusted = (
            record.verified
            and record.outcome != ExecutionOutcome.UNVERIFIED
            and len(record.evidence_refs) > 0
        )
        if not is_trusted:
            self._quarantined_patterns[record.pattern_id] = record
            return False

        if record.outcome == ExecutionOutcome.VERIFIED_SUCCESS:
            self._success_patterns[record.pattern_id] = record
        elif record.outcome == ExecutionOutcome.DIAGNOSED_FAILURE:
            self._failure_patterns[record.pattern_id] = record
        else:
            self._quarantined_patterns[record.pattern_id] = record
            return False

        return True

    def get_trusted_patterns(
        self, outcome: ExecutionOutcome | None = None
    ) -> list[ExecutionPatternRecord]:
        """Return trusted (verified) execution patterns only."""
        if outcome == ExecutionOutcome.VERIFIED_SUCCESS:
            return list(self._success_patterns.values())
        if outcome == ExecutionOutcome.DIAGNOSED_FAILURE:
            return list(self._failure_patterns.values())
        if outcome == ExecutionOutcome.UNVERIFIED:
            return []
        return list(self._success_patterns.values()) + list(self._failure_patterns.values())

    def get_quarantined_patterns(self) -> list[ExecutionPatternRecord]:
        """Return unverified patterns held out of trusted knowledge."""
        return list(self._quarantined_patterns.values())

    def identify_recurring_failures(
        self, min_occurrences: int = 2
    ) -> list[FailureCategorySummary]:
        """Identify recurring failure categories from diagnosed failures."""
        grouped: dict[FailureCategory, list[ExecutionPatternRecord]] = defaultdict(list)
        for pattern in self._failure_patterns.values():
            category = pattern.failure_category or FailureCategory.OTHER
            grouped[category].append(pattern)

        summaries: list[FailureCategorySummary] = []
        for category, records in grouped.items():
            if len(records) < min_occurrences:
                continue
            summaries.append(
                FailureCategorySummary(
                    failure_category=category,
                    occurrences=len(records),
                    pattern_ids=[r.pattern_id for r in records],
                    affected_agents=sorted({r.agent_id for r in records}),
                    recommended_target=_FAILURE_TO_TARGET[category],
                )
            )

        summaries.sort(key=lambda s: (-s.occurrences, s.failure_category.value))
        return summaries

    def suggest_improvements(
        self, min_occurrences: int = 2
    ) -> list[ImprovementSuggestion]:
        """Generate traceable prompt, context, tool, and routing improvement suggestions."""
        recurring = self.identify_recurring_failures(min_occurrences=min_occurrences)
        created: list[ImprovementSuggestion] = []

        for summary in recurring:
            target = summary.recommended_target
            suggestion_id = f"sug-{target.value}-{uuid4().hex[:8]}"
            proposed_change = self._build_proposed_change(summary)
            suggestion = ImprovementSuggestion(
                suggestion_id=suggestion_id,
                target=target,
                title=f"Mitigate recurring {summary.failure_category.value} via {target.value} update",
                rationale=(
                    f"Observed {summary.occurrences} diagnosed failures in category "
                    f"'{summary.failure_category.value}' across agents "
                    f"{', '.join(summary.affected_agents)}."
                ),
                proposed_change=proposed_change,
                source_pattern_ids=list(summary.pattern_ids),
                failure_category=summary.failure_category,
                requires_evaluation=True,
            )
            self._suggestions[suggestion_id] = suggestion
            created.append(suggestion)

        return created

    def _build_proposed_change(self, summary: FailureCategorySummary) -> dict[str, Any]:
        target = summary.recommended_target
        if target == ImprovementTarget.PROMPT:
            return {
                "action": "refine_prompt_constraints",
                "failure_category": summary.failure_category.value,
                "add_explicit_schema_and_examples": True,
            }
        if target == ImprovementTarget.CONTEXT:
            return {
                "action": "expand_context_pack",
                "failure_category": summary.failure_category.value,
                "include_verified_success_references": [
                    p.pattern_id for p in list(self._success_patterns.values())[:3]
                ],
            }
        if target == ImprovementTarget.TOOL:
            return {
                "action": "tighten_tool_validation",
                "failure_category": summary.failure_category.value,
                "enforce_precondition_checks": True,
            }
        return {
            "action": "adjust_model_routing",
            "failure_category": summary.failure_category.value,
            "prefer_higher_reliability_route": True,
        }

    def create_experiment(
        self,
        suggestion_id: str,
        baseline_config: dict[str, Any],
        candidate_config: dict[str, Any],
        baseline_metrics: ExperimentMetrics,
        min_improvement: float = 0.02,
        max_latency_regression_pct: float = 0.25,
        actor: str = "learning-engine",
    ) -> LearningExperiment:
        """Create a controlled experiment without mutating active production config."""
        if suggestion_id not in self._suggestions:
            raise KeyError(f"Unknown suggestion_id: {suggestion_id}")

        suggestion = self._suggestions[suggestion_id]
        experiment_id = f"exp-{suggestion.target.value}-{uuid4().hex[:8]}"
        experiment = LearningExperiment(
            experiment_id=experiment_id,
            suggestion_id=suggestion_id,
            target=suggestion.target,
            baseline_config=deepcopy(baseline_config),
            candidate_config=deepcopy(candidate_config),
            rollback_snapshot=deepcopy(baseline_config),
            baseline_metrics=baseline_metrics,
            status=ExperimentStatus.RUNNING,
            min_improvement=min_improvement,
            max_latency_regression_pct=max_latency_regression_pct,
            audit_trail=[
                AuditEntry(
                    action="experiment_created",
                    actor=actor,
                    details=f"Created controlled experiment for suggestion {suggestion_id}",
                )
            ],
        )
        self._experiments[experiment_id] = experiment
        return experiment

    def evaluate_experiment(
        self,
        experiment_id: str,
        candidate_metrics: ExperimentMetrics,
        evaluated_by: str = "independent-evaluator",
    ) -> LearningExperiment:
        """Compare candidate metrics against baseline and detect regressions."""
        experiment = self._get_experiment(experiment_id)
        regression = self._detect_regression(
            baseline=experiment.baseline_metrics,
            candidate=candidate_metrics,
            max_latency_regression_pct=experiment.max_latency_regression_pct,
        )

        experiment.candidate_metrics = candidate_metrics
        experiment.regression_report = regression
        experiment.evaluated_by = evaluated_by
        experiment.status = ExperimentStatus.EVALUATED
        experiment.updated_at = _utc_now()
        experiment.audit_trail.append(
            AuditEntry(
                action="experiment_evaluated",
                actor=evaluated_by,
                details=(
                    f"pass_rate_delta={regression.pass_rate_delta:+.4f}, "
                    f"score_delta={regression.score_delta:+.4f}, "
                    f"regression_detected={regression.detected}"
                ),
            )
        )
        return experiment

    def promote_experiment(
        self, experiment_id: str, actor: str = "release-gate"
    ) -> PromotionDecision:
        """Promote an experiment ONLY when evaluated, regression-free, and measurably better."""
        experiment = self._get_experiment(experiment_id)

        if experiment.status != ExperimentStatus.EVALUATED or experiment.candidate_metrics is None:
            raise ValueError(
                f"Experiment {experiment_id} must be independently evaluated before promotion."
            )

        regression = experiment.regression_report or self._detect_regression(
            baseline=experiment.baseline_metrics,
            candidate=experiment.candidate_metrics,
            max_latency_regression_pct=experiment.max_latency_regression_pct,
        )

        if regression.detected:
            experiment.status = ExperimentStatus.REJECTED
            experiment.updated_at = _utc_now()
            reason = f"Rejected due to regression: {'; '.join(regression.reasons)}"
            experiment.audit_trail.append(
                AuditEntry(action="experiment_rejected", actor=actor, details=reason)
            )
            return PromotionDecision(
                experiment_id=experiment_id,
                target=experiment.target,
                status=ExperimentStatus.REJECTED,
                promoted=False,
                reason=reason,
                pass_rate_delta=regression.pass_rate_delta,
                score_delta=regression.score_delta,
            )

        meets_gain = (
            regression.pass_rate_delta >= experiment.min_improvement
            or regression.score_delta >= experiment.min_improvement
        )
        if not meets_gain:
            experiment.status = ExperimentStatus.REJECTED
            experiment.updated_at = _utc_now()
            reason = (
                f"Rejected: improvement below threshold {experiment.min_improvement:.4f} "
                f"(pass_rate_delta={regression.pass_rate_delta:+.4f}, "
                f"score_delta={regression.score_delta:+.4f})."
            )
            experiment.audit_trail.append(
                AuditEntry(action="experiment_rejected", actor=actor, details=reason)
            )
            return PromotionDecision(
                experiment_id=experiment_id,
                target=experiment.target,
                status=ExperimentStatus.REJECTED,
                promoted=False,
                reason=reason,
                pass_rate_delta=regression.pass_rate_delta,
                score_delta=regression.score_delta,
            )

        # Preserve rollback snapshot and apply candidate config explicitly.
        if experiment.target in self._active_configs:
            experiment.rollback_snapshot = deepcopy(self._active_configs[experiment.target])
        self._active_configs[experiment.target] = deepcopy(experiment.candidate_config)
        self._last_promoted_by_target[experiment.target] = experiment_id

        experiment.status = ExperimentStatus.PROMOTED
        experiment.updated_at = _utc_now()
        reason = (
            f"Promoted with measurable improvement "
            f"(pass_rate_delta={regression.pass_rate_delta:+.4f}, "
            f"score_delta={regression.score_delta:+.4f})."
        )
        experiment.audit_trail.append(
            AuditEntry(action="experiment_promoted", actor=actor, details=reason)
        )
        return PromotionDecision(
            experiment_id=experiment_id,
            target=experiment.target,
            status=ExperimentStatus.PROMOTED,
            promoted=True,
            reason=reason,
            pass_rate_delta=regression.pass_rate_delta,
            score_delta=regression.score_delta,
        )

    def rollback_experiment(
        self, experiment_id: str, reason: str, actor: str = "operator"
    ) -> PromotionDecision:
        """Reverse a promoted or failed experiment back to its baseline snapshot."""
        experiment = self._get_experiment(experiment_id)
        self._active_configs[experiment.target] = deepcopy(experiment.rollback_snapshot)
        experiment.status = ExperimentStatus.ROLLED_BACK
        experiment.updated_at = _utc_now()
        experiment.audit_trail.append(
            AuditEntry(
                action="experiment_rolled_back",
                actor=actor,
                details=f"Rolled back to baseline snapshot: {reason}",
            )
        )
        return PromotionDecision(
            experiment_id=experiment_id,
            target=experiment.target,
            status=ExperimentStatus.ROLLED_BACK,
            promoted=False,
            rolled_back=True,
            reason=reason,
        )

    def detect_production_regression(
        self, target: ImprovementTarget, current_metrics: ExperimentMetrics
    ) -> RegressionReport | None:
        """Check live production metrics against the last promoted experiment's baseline."""
        exp_id = self._last_promoted_by_target.get(target)
        if not exp_id:
            return None
        experiment = self._experiments[exp_id]
        return self._detect_regression(
            baseline=experiment.baseline_metrics,
            candidate=current_metrics,
            max_latency_regression_pct=experiment.max_latency_regression_pct,
        )

    def get_active_config(self, target: ImprovementTarget) -> dict[str, Any]:
        """Return a defensive copy of the active production config for a target."""
        return deepcopy(self._active_configs.get(target, {}))

    def get_experiment(self, experiment_id: str) -> LearningExperiment:
        """Return a learning experiment by ID."""
        return self._get_experiment(experiment_id)

    def _get_experiment(self, experiment_id: str) -> LearningExperiment:
        if experiment_id not in self._experiments:
            raise KeyError(f"Unknown experiment_id: {experiment_id}")
        return self._experiments[experiment_id]

    @staticmethod
    def _detect_regression(
        baseline: ExperimentMetrics,
        candidate: ExperimentMetrics,
        max_latency_regression_pct: float,
    ) -> RegressionReport:
        pass_rate_delta = round(candidate.pass_rate - baseline.pass_rate, 6)
        score_delta = round(candidate.avg_score - baseline.avg_score, 6)
        error_rate_delta = round(candidate.error_rate - baseline.error_rate, 6)
        if baseline.latency_ms > 0:
            latency_delta_pct = round(
                (candidate.latency_ms - baseline.latency_ms) / baseline.latency_ms, 6
            )
        else:
            latency_delta_pct = 0.0

        reasons: list[str] = []
        if pass_rate_delta < 0:
            reasons.append(f"pass_rate regressed by {pass_rate_delta:+.4f}")
        if score_delta < 0:
            reasons.append(f"avg_score regressed by {score_delta:+.4f}")
        if error_rate_delta > 0:
            reasons.append(f"error_rate increased by {error_rate_delta:+.4f}")
        if latency_delta_pct > max_latency_regression_pct:
            reasons.append(
                f"latency regressed by {latency_delta_pct * 100:.1f}% "
                f"(limit {max_latency_regression_pct * 100:.1f}%)"
            )

        return RegressionReport(
            detected=len(reasons) > 0,
            reasons=reasons,
            pass_rate_delta=pass_rate_delta,
            score_delta=score_delta,
            error_rate_delta=error_rate_delta,
            latency_delta_pct=latency_delta_pct,
        )
