"""LM-12 — Evidence-Based Routing and Learning Engine.

Uses independent task evaluation history to:
- Compare model/profile performance across task categories.
- Identify underperforming model/profile assignments.
- Recommend evidence-backed profile reassignments and routing/context/prompt updates.
- Run versioned canary evaluations against a retained baseline.
- Detect regressions and block unsafe promotions.
- Roll back promoted or degraded policies to the previous version.

Automatic model fine-tuning is explicitly prohibited in this phase.
"""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

from packages.common_models.evidence_routing_learning import (
    BenchmarkSnapshot,
    CanaryEvaluationResult,
    ExperimentStage,
    ModelProfilePerformance,
    RoutingChangeType,
    RoutingLearningExperiment,
    RoutingPolicyVersion,
    RoutingRecommendation,
    TaskEvaluationRecord,
)

_FORBIDDEN_FINETUNE_KEYS = frozenset(
    {"fine_tune", "auto_fine_tune", "train_weights", "lora_train", "sft_job"}
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class EvidenceRoutingLearningService:
    """Controlled evidence-based routing and specialist profile learning loop."""

    def __init__(
        self,
        initial_policy: RoutingPolicyVersion | None = None,
        min_samples_for_qualification: int = 3,
        underperformance_score_threshold: float = 0.75,
        max_failure_rate: float = 0.20,
        max_score_regression: float = 0.02,
        max_pass_rate_regression: float = 0.02,
        max_failure_rate_increase: float = 0.05,
    ) -> None:
        self._min_samples = max(2, min_samples_for_qualification)
        self._underperf_threshold = underperformance_score_threshold
        self._max_failure_rate = max_failure_rate
        self._max_score_regression = max_score_regression
        self._max_pass_rate_regression = max_pass_rate_regression
        self._max_failure_rate_increase = max_failure_rate_increase

        base_policy = initial_policy or RoutingPolicyVersion(
            version=1,
            profile_primary_models={
                "coordinator": "qwen2.5:7b-instruct",
                "coding": "qwen2.5-coder:14b",
                "debugging": "qwen2.5-coder:14b",
                "review": "qwen2.5:14b-instruct",
                "research": "qwen2.5:7b-instruct",
            },
            notes="Initial LM-12 baseline routing policy",
        )
        self._policy_history: dict[int, RoutingPolicyVersion] = {
            base_policy.version: deepcopy(base_policy)
        }
        self._active_version: int = base_policy.version
        self._records: list[TaskEvaluationRecord] = []
        self._experiments: dict[str, RoutingLearningExperiment] = {}

    # ------------------------------------------------------------------
    # Policy & history accessors
    # ------------------------------------------------------------------

    @property
    def active_policy(self) -> RoutingPolicyVersion:
        return deepcopy(self._policy_history[self._active_version])

    def get_policy_version(self, version: int) -> RoutingPolicyVersion | None:
        policy = self._policy_history.get(version)
        return deepcopy(policy) if policy else None

    def list_policy_versions(self) -> list[RoutingPolicyVersion]:
        return [
            deepcopy(self._policy_history[v])
            for v in sorted(self._policy_history.keys())
        ]

    # ------------------------------------------------------------------
    # Telemetry ingestion & performance aggregation
    # ------------------------------------------------------------------

    def record_evaluation(self, record: TaskEvaluationRecord) -> TaskEvaluationRecord:
        """Record a task evaluation outcome for routing learning."""
        self._records.append(record)
        return record

    def list_evaluations(
        self,
        profile_id: str | None = None,
        model_id: str | None = None,
        task_category: str | None = None,
    ) -> list[TaskEvaluationRecord]:
        results = self._records
        if profile_id is not None:
            results = [r for r in results if r.profile_id == profile_id]
        if model_id is not None:
            results = [r for r in results if r.model_id == model_id]
        if task_category is not None:
            results = [r for r in results if r.task_category == task_category]
        return list(results)

    def summarize_performance(
        self,
        profile_id: str | None = None,
        task_category: str | None = None,
    ) -> list[ModelProfilePerformance]:
        """Compare model/profile performance across task categories."""
        grouped: dict[tuple[str, str, str], list[TaskEvaluationRecord]] = defaultdict(list)
        for rec in self.list_evaluations(profile_id=profile_id, task_category=task_category):
            grouped[(rec.profile_id, rec.model_id, rec.task_category)].append(rec)

        summaries: list[ModelProfilePerformance] = []
        for (prof, mod, cat), items in sorted(grouped.items()):
            n = len(items)
            avg_score = sum(r.independent_eval_score for r in items) / n
            pass_rate = sum(1 for r in items if r.tests_passed) / n
            avg_lat = sum(r.latency_ms for r in items) / n
            avg_mem = sum(r.memory_mb for r in items) / n
            failures = [r for r in items if r.failure_category or r.final_outcome != "completed"]
            fail_rate = len(failures) / n
            fail_cats: dict[str, int] = defaultdict(int)
            for r in failures:
                fail_cats[r.failure_category or "unspecified_failure"] += 1

            independent_count = sum(1 for r in items if r.independent_evaluator_id)
            qualified = (
                n >= self._min_samples
                and independent_count >= self._min_samples
                and avg_score >= self._underperf_threshold
                and fail_rate <= self._max_failure_rate
            )
            underperforming = (
                n >= self._min_samples
                and (avg_score < self._underperf_threshold or fail_rate > self._max_failure_rate)
            )
            summaries.append(
                ModelProfilePerformance(
                    profile_id=prof,
                    model_id=mod,
                    task_category=cat,
                    sample_count=n,
                    avg_eval_score=round(avg_score, 4),
                    test_pass_rate=round(pass_rate, 4),
                    avg_latency_ms=round(avg_lat, 2),
                    avg_memory_mb=round(avg_mem, 2),
                    failure_rate=round(fail_rate, 4),
                    underperforming=underperforming,
                    qualified_for_promotion=qualified,
                    failure_categories=dict(fail_cats),
                )
            )
        return summaries

    def generate_recommendations(self) -> list[RoutingRecommendation]:
        """Recommend profile reassignments or routing updates from evaluation history."""
        summaries = self.summarize_performance()
        by_profile_cat: dict[tuple[str, str], list[ModelProfilePerformance]] = defaultdict(list)
        for s in summaries:
            by_profile_cat[(s.profile_id, s.task_category)].append(s)

        active = self.active_policy
        recommendations: list[RoutingRecommendation] = []

        for (prof, cat), perf_list in sorted(by_profile_cat.items()):
            current_model = active.profile_primary_models.get(prof)
            if not current_model:
                continue
            current_perf = next((p for p in perf_list if p.model_id == current_model), None)
            if current_perf is None:
                continue

            # Look for a qualified alternative model with measurably better score
            candidates = [
                p
                for p in perf_list
                if p.model_id != current_model
                and p.qualified_for_promotion
                and (p.avg_eval_score - current_perf.avg_eval_score) >= 0.05
            ]
            if candidates:
                best = max(candidates, key=lambda p: (p.avg_eval_score, p.test_pass_rate))
                supporting = [
                    r.record_id
                    for r in self._records
                    if r.profile_id == prof
                    and r.task_category == cat
                    and r.model_id in {current_model, best.model_id}
                ]
                recommendations.append(
                    RoutingRecommendation(
                        change_type=RoutingChangeType.PROFILE_REASSIGNMENT,
                        profile_id=prof,
                        task_category=cat,
                        current_model_id=current_model,
                        recommended_model_id=best.model_id,
                        rationale=(
                            f"Model {best.model_id} achieved avg_eval_score={best.avg_eval_score:.2f} "
                            f"over {best.sample_count} independently evaluated tasks vs "
                            f"{current_model} ({current_perf.avg_eval_score:.2f}) on {cat}."
                        ),
                        expected_score_delta=round(
                            best.avg_eval_score - current_perf.avg_eval_score, 4
                        ),
                        supporting_record_ids=supporting,
                        proposed_patch={"profile_primary_models": {prof: best.model_id}},
                    )
                )
            elif current_perf.underperforming:
                supporting = [
                    r.record_id
                    for r in self._records
                    if r.profile_id == prof
                    and r.task_category == cat
                    and r.model_id == current_model
                ]
                recommendations.append(
                    RoutingRecommendation(
                        change_type=RoutingChangeType.ROUTING_WEIGHT_ADJUSTMENT,
                        profile_id=prof,
                        task_category=cat,
                        current_model_id=current_model,
                        recommended_model_id=None,
                        rationale=(
                            f"Model {current_model} is underperforming on {prof}/{cat} "
                            f"(score={current_perf.avg_eval_score:.2f}, "
                            f"failure_rate={current_perf.failure_rate:.2f}); "
                            "increase quality/reliability routing weights."
                        ),
                        expected_score_delta=0.05,
                        supporting_record_ids=supporting,
                        proposed_patch={
                            "routing_weights": {
                                "quality": 0.60,
                                "latency": 0.15,
                                "memory": 0.10,
                                "reliability": 0.15,
                            }
                        },
                    )
                )

        return recommendations

    # ------------------------------------------------------------------
    # Controlled experiment lifecycle: propose -> canary -> promote / rollback
    # ------------------------------------------------------------------

    def propose_experiment(
        self,
        change_type: RoutingChangeType,
        profile_id: str,
        task_category: str,
        description: str,
        candidate_patch: dict[str, Any],
        canary_traffic_fraction: float = 0.10,
    ) -> RoutingLearningExperiment:
        """Propose a versioned routing/profile change with retained baseline."""
        if change_type == RoutingChangeType.AUTO_FINE_TUNE:
            raise ValueError(
                "Automatic model fine-tuning is prohibited in LM-12. "
                "Use routing, profile reassignment, context policy, or prompt contract updates."
            )
        if any(k in _FORBIDDEN_FINETUNE_KEYS for k in candidate_patch):
            raise ValueError("candidate_patch contains forbidden fine-tuning directives.")

        baseline = self.active_policy
        exp = RoutingLearningExperiment(
            change_type=change_type,
            profile_id=profile_id,
            task_category=task_category,
            description=description,
            baseline_version=baseline.version,
            baseline_policy=baseline,
            candidate_patch=deepcopy(candidate_patch),
            canary_traffic_fraction=canary_traffic_fraction,
            stage=ExperimentStage.PROPOSED,
            audit_trail=[
                f"{_utc_now().isoformat()} proposed against baseline v{baseline.version}"
            ],
        )
        self._experiments[exp.experiment_id] = exp
        return deepcopy(exp)

    def evaluate_canary(
        self,
        experiment_id: str,
        baseline: BenchmarkSnapshot,
        canary: BenchmarkSnapshot,
    ) -> RoutingLearningExperiment:
        """Benchmark canary against baseline and run regression detection."""
        exp = self._experiments.get(experiment_id)
        if exp is None:
            raise KeyError(f"Unknown experiment: {experiment_id}")

        score_delta = round(canary.avg_eval_score - baseline.avg_eval_score, 4)
        pass_rate_delta = round(canary.test_pass_rate - baseline.test_pass_rate, 4)
        latency_delta = round(canary.avg_latency_ms - baseline.avg_latency_ms, 2)
        failure_delta = round(canary.failure_rate - baseline.failure_rate, 4)

        reasons: list[str] = []
        if canary.sample_count < self._min_samples:
            reasons.append(
                f"Insufficient canary sample count ({canary.sample_count} < {self._min_samples}); "
                "one successful task cannot automatically qualify a model."
            )
        if not canary.independent_verified:
            reasons.append("Canary results are not independently verified.")
        if score_delta < -self._max_score_regression:
            reasons.append(
                f"Evaluation score regressed by {score_delta:.4f} "
                f"(limit -{self._max_score_regression:.4f})."
            )
        if pass_rate_delta < -self._max_pass_rate_regression:
            reasons.append(
                f"Test pass rate regressed by {pass_rate_delta:.4f} "
                f"(limit -{self._max_pass_rate_regression:.4f})."
            )
        if failure_delta > self._max_failure_rate_increase:
            reasons.append(
                f"Failure rate increased by {failure_delta:.4f} "
                f"(limit +{self._max_failure_rate_increase:.4f})."
            )

        # Require either quality/pass-rate gain or latency improvement without regression
        has_measurable_gain = (
            score_delta > 0.0 or pass_rate_delta > 0.0 or latency_delta < 0.0
        )
        if not reasons and not has_measurable_gain:
            reasons.append("Canary showed no measurable improvement over baseline.")

        regression_detected = any(
            "regressed" in r or "increased" in r for r in reasons
        )
        passed = len(reasons) == 0

        exp.canary_result = CanaryEvaluationResult(
            baseline=baseline,
            canary=canary,
            score_delta=score_delta,
            pass_rate_delta=pass_rate_delta,
            latency_delta_ms=latency_delta,
            failure_rate_delta=failure_delta,
            regression_detected=regression_detected,
            regression_reasons=reasons,
            passed=passed,
        )
        exp.stage = ExperimentStage.CANARY_PASSED if passed else ExperimentStage.CANARY_FAILED
        exp.updated_at = _utc_now()
        exp.audit_trail.append(
            f"{exp.updated_at.isoformat()} canary {'PASSED' if passed else 'FAILED'} "
            f"(score_delta={score_delta:+.4f}, pass_rate_delta={pass_rate_delta:+.4f})"
        )
        return deepcopy(exp)

    def promote_experiment(self, experiment_id: str) -> tuple[RoutingLearningExperiment, RoutingPolicyVersion]:
        """Promote a canary-verified experiment to a new active policy version."""
        exp = self._experiments.get(experiment_id)
        if exp is None:
            raise KeyError(f"Unknown experiment: {experiment_id}")
        if exp.stage != ExperimentStage.CANARY_PASSED or exp.canary_result is None or not exp.canary_result.passed:
            raise ValueError(
                f"Experiment {experiment_id} cannot be promoted in stage '{exp.stage}'. "
                "Canary evaluation must pass with no regressions first."
            )

        current = self.active_policy
        next_version = max(self._policy_history.keys()) + 1
        new_models = deepcopy(current.profile_primary_models)
        new_weights = deepcopy(current.routing_weights)
        new_context = deepcopy(current.context_policies)
        new_prompts = deepcopy(current.prompt_contracts)

        patch = exp.candidate_patch
        if "profile_primary_models" in patch:
            new_models.update(patch["profile_primary_models"])
        if "routing_weights" in patch:
            new_weights.update(patch["routing_weights"])
        if "context_policies" in patch:
            new_context.update(patch["context_policies"])
        if "prompt_contracts" in patch:
            new_prompts.update(patch["prompt_contracts"])

        promoted_policy = RoutingPolicyVersion(
            version=next_version,
            profile_primary_models=new_models,
            routing_weights=new_weights,
            context_policies=new_context,
            prompt_contracts=new_prompts,
            parent_version=current.version,
            source_experiment_id=exp.experiment_id,
            notes=f"Promoted from {exp.experiment_id}: {exp.description}",
        )
        self._policy_history[next_version] = promoted_policy
        self._active_version = next_version

        exp.stage = ExperimentStage.PROMOTED
        exp.promoted_version = next_version
        exp.updated_at = _utc_now()
        exp.audit_trail.append(
            f"{exp.updated_at.isoformat()} promoted to policy v{next_version}"
        )
        return deepcopy(exp), deepcopy(promoted_policy)

    def rollback_experiment(
        self, experiment_id: str, reason: str = "Operator or regression rollback"
    ) -> tuple[RoutingLearningExperiment, RoutingPolicyVersion]:
        """Roll back an experiment and restore the retained baseline policy."""
        exp = self._experiments.get(experiment_id)
        if exp is None:
            raise KeyError(f"Unknown experiment: {experiment_id}")

        baseline = self._policy_history.get(exp.baseline_version, exp.baseline_policy)
        next_version = max(self._policy_history.keys()) + 1
        restored_policy = RoutingPolicyVersion(
            version=next_version,
            profile_primary_models=deepcopy(baseline.profile_primary_models),
            routing_weights=deepcopy(baseline.routing_weights),
            context_policies=deepcopy(baseline.context_policies),
            prompt_contracts=deepcopy(baseline.prompt_contracts),
            parent_version=self._active_version,
            source_experiment_id=exp.experiment_id,
            notes=f"Rollback of {exp.experiment_id} to baseline v{baseline.version}: {reason}",
        )
        self._policy_history[next_version] = restored_policy
        self._active_version = next_version

        exp.stage = ExperimentStage.ROLLED_BACK
        exp.rolled_back_to_version = next_version
        exp.updated_at = _utc_now()
        exp.audit_trail.append(
            f"{exp.updated_at.isoformat()} rolled back to baseline v{baseline.version} "
            f"as active policy v{next_version} ({reason})"
        )
        return deepcopy(exp), deepcopy(restored_policy)

    def get_experiment(self, experiment_id: str) -> RoutingLearningExperiment | None:
        exp = self._experiments.get(experiment_id)
        return deepcopy(exp) if exp else None

    def list_experiments(self) -> list[RoutingLearningExperiment]:
        return [deepcopy(e) for e in self._experiments.values()]


# Shared singleton for live control-plane routes
_default_service = EvidenceRoutingLearningService()


def get_evidence_routing_learning_service() -> EvidenceRoutingLearningService:
    return _default_service
