"""Catalog-to-Memory Learning Bridge (P2-08).

Connects catalog capability records to actual per-project use outcomes,
normalizing for project context, enforcing a single-project failure guardrail,
detecting project-specific incompatibilities, and keeping every confidence
score change auditable and explainable.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from typing import Any

from packages.common_models.catalog_memory_bridge import (
    CapabilityConfidenceSnapshot,
    CapabilityOutcomeStatus,
    CapabilityUseOutcome,
    ContextualRecommendation,
    DefectSeverity,
    ProjectContext,
    ProjectIncompatibility,
    RecommendationTier,
    ScoreChangeReason,
)
from workers.intelligence.durable_memory import DurableEngineeringMemory
from workers.intelligence.reuse_effectiveness import (
    ReuseEvent,
    ReuseOutcome,
    compute_reuse_effectiveness,
)

DEFAULT_BASE_CONFIDENCE = 0.5
SINGLE_PROJECT_MAX_FAILURE_PENALTY = 0.12
SINGLE_PROJECT_CONFIDENCE_FLOOR = 0.35

_DEFECT_WEIGHTS: dict[DefectSeverity, float] = {
    DefectSeverity.LOW: 0.005,
    DefectSeverity.MEDIUM: 0.015,
    DefectSeverity.HIGH: 0.035,
    DefectSeverity.CRITICAL: 0.07,
}


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _is_verified_success(outcome: CapabilityUseOutcome) -> bool:
    return (
        outcome.status in {CapabilityOutcomeStatus.SELECTED, CapabilityOutcomeStatus.ADAPTED}
        and outcome.verifier_outcome is not None
        and outcome.verifier_outcome.is_verified_pass
    )


def _is_failure(outcome: CapabilityUseOutcome) -> bool:
    if outcome.status == CapabilityOutcomeStatus.FAILED:
        return True
    return outcome.verifier_outcome is not None and not outcome.verifier_outcome.is_verified_pass


def _to_reuse_event(outcome: CapabilityUseOutcome) -> ReuseEvent | None:
    """Map a CapabilityUseOutcome into an existing ENVIOR ReuseEvent."""
    if outcome.status == CapabilityOutcomeStatus.REJECTED:
        return None
    evidence_refs = outcome.all_evidence_refs()
    if _is_verified_success(outcome):
        evidence_id = evidence_refs[0] if evidence_refs else outcome.verifier_outcome.verifier_id  # type: ignore[union-attr]
        reuse_outcome = ReuseOutcome.VERIFIED_SUCCESS
    elif _is_failure(outcome):
        evidence_id = evidence_refs[0] if evidence_refs else None
        reuse_outcome = ReuseOutcome.FAILED
    else:
        evidence_id = evidence_refs[0] if evidence_refs else None
        reuse_outcome = ReuseOutcome.ATTEMPTED

    return ReuseEvent(
        component_id=outcome.capability_id,
        target_project=outcome.project_context.project_id,
        outcome=reuse_outcome,
        integration_effort_hours=outcome.adapter_effort_hours,
        defects_found=len(outcome.integration_defects),
        verified_evidence_id=evidence_id,
    )


class CatalogMemoryBridge:
    """Bridges catalog capabilities with engineering memory and measured project outcomes."""

    def __init__(
        self,
        *,
        memory: DurableEngineeringMemory | None = None,
        default_base_confidence: float = DEFAULT_BASE_CONFIDENCE,
    ) -> None:
        self._memory = memory
        self._default_base_confidence = _clamp(default_base_confidence)
        self._base_confidence: dict[str, float] = {}
        self._outcomes: dict[str, list[CapabilityUseOutcome]] = defaultdict(list)
        self._history: dict[str, list[CapabilityConfidenceSnapshot]] = defaultdict(list)

    def register_capability(
        self, capability_id: str, *, base_confidence: float = DEFAULT_BASE_CONFIDENCE
    ) -> None:
        """Register or update the baseline confidence for a catalog capability."""
        if not capability_id.strip():
            raise ValueError("capability_id must be non-empty")
        self._base_confidence[capability_id] = _clamp(base_confidence)

    def get_base_confidence(self, capability_id: str) -> float:
        """Return the registered baseline confidence for a capability."""
        return self._base_confidence.get(capability_id, self._default_base_confidence)

    def record_outcome(
        self,
        outcome: CapabilityUseOutcome,
        *,
        sync_to_memory: bool = True,
    ) -> CapabilityConfidenceSnapshot:
        """Record a capability use outcome, update confidence, and optionally sync to memory."""
        self._outcomes[outcome.capability_id].append(outcome)
        snapshot = self._compute_snapshot(outcome.capability_id)
        self._history[outcome.capability_id].append(snapshot)

        if sync_to_memory and self._memory is not None:
            self._sync_outcome_to_memory(outcome, snapshot)

        return snapshot

    def list_outcomes(
        self,
        *,
        capability_id: str | None = None,
        project_id: str | None = None,
        status: CapabilityOutcomeStatus | None = None,
    ) -> list[CapabilityUseOutcome]:
        """List recorded capability outcomes with optional filters."""
        if capability_id is not None:
            items = list(self._outcomes.get(capability_id, []))
        else:
            items = [o for group in self._outcomes.values() for o in group]

        if project_id is not None:
            items = [o for o in items if o.project_context.project_id == project_id]
        if status is not None:
            items = [o for o in items if o.status == status]
        return items

    def get_confidence_snapshot(self, capability_id: str) -> CapabilityConfidenceSnapshot:
        """Return the latest confidence snapshot (computing baseline if no outcomes exist)."""
        if self._history.get(capability_id):
            return self._history[capability_id][-1]
        return self._compute_snapshot(capability_id)

    def get_score_history(self, capability_id: str) -> list[CapabilityConfidenceSnapshot]:
        """Return the full ordered audit trail of confidence snapshots for a capability."""
        return list(self._history.get(capability_id, []))

    def detect_incompatibilities(self, capability_id: str) -> list[ProjectIncompatibility]:
        """Detect project-context attributes that consistently correlate with failures."""
        outcomes = self._outcomes.get(capability_id, [])
        if not outcomes:
            return []

        # Track per (attr, value) outcomes and per-attribute verified success values.
        by_attr_value: dict[tuple[str, str], list[CapabilityUseOutcome]] = defaultdict(list)
        success_values_by_attr: dict[str, set[str]] = defaultdict(set)

        for outcome in outcomes:
            attrs = outcome.project_context.context_attributes()
            is_success = _is_verified_success(outcome)
            for attr, val in attrs:
                by_attr_value[(attr, val)].append(outcome)
                if is_success:
                    success_values_by_attr[attr].add(val)

        incompatibilities: list[ProjectIncompatibility] = []
        for (attr, val), group in sorted(by_attr_value.items()):
            failures = [o for o in group if _is_failure(o)]
            if not failures:
                continue
            total = len(group)
            failure_count = len(failures)
            failure_rate = failure_count / total

            # Detect incompatibility when:
            # 1) Repeated failures in the same context (failure_count >= 2 and failure_rate >= 0.6), OR
            # 2) Contrastive failure: 100% failure in this context value while verified successes
            #    exist in at least one different value of the same context attribute.
            other_success_values = success_values_by_attr.get(attr, set()) - {val}
            is_repeated = failure_count >= 2 and failure_rate >= 0.6
            is_contrastive = (
                failure_count >= 1 and failure_rate == 1.0 and len(other_success_values) >= 1
            )

            if is_repeated or is_contrastive:
                sample_projects = sorted({o.project_context.project_id for o in failures})
                if is_contrastive and not is_repeated:
                    reason = (
                        f"Failed in {attr}='{val}' ({failure_count}/{total}) while succeeding in "
                        f"{attr} in {sorted(other_success_values)}."
                    )
                else:
                    reason = (
                        f"Repeated failures in {attr}='{val}' "
                        f"({failure_count}/{total}, rate={failure_rate:.0%})."
                    )
                incompatibilities.append(
                    ProjectIncompatibility(
                        capability_id=capability_id,
                        context_attribute=attr,
                        context_value=val,
                        failure_count=failure_count,
                        total_count=total,
                        failure_rate=round(failure_rate, 4),
                        sample_project_ids=sample_projects,
                        explanation=reason,
                    )
                )

        return incompatibilities

    def recommend_for_context(
        self,
        capability_ids: list[str],
        project_context: ProjectContext,
    ) -> list[ContextualRecommendation]:
        """Rank candidate capabilities for a target project context with explainable adjustments."""
        target_attrs = set(project_context.context_attributes())
        recommendations: list[ContextualRecommendation] = []

        for cap_id in capability_ids:
            snapshot = self.get_confidence_snapshot(cap_id)
            score = snapshot.updated_confidence
            reasons = list(snapshot.score_changes)
            warnings: list[str] = []

            matched_incompats = [
                inc
                for inc in snapshot.incompatibilities
                if (inc.context_attribute, inc.context_value) in target_attrs
            ]
            if matched_incompats:
                penalty = -min(0.35, 0.18 * len(matched_incompats))
                score = _clamp(score + penalty)
                matched_labels = ", ".join(
                    f"{i.context_attribute}={i.context_value}" for i in matched_incompats
                )
                warnings.append(f"Detected project-specific incompatibility for {matched_labels}.")
                reasons.append(
                    ScoreChangeReason(
                        factor="context_incompatibility_penalty",
                        delta=round(penalty, 4),
                        explanation=(
                            f"Penalized for target project context matching known incompatibility: "
                            f"{matched_labels}."
                        ),
                        supporting_outcome_ids=[],
                    )
                )
            else:
                # Reward capabilities that have verified successes in matching context attributes.
                outcomes = self._outcomes.get(cap_id, [])
                matching_success_ids = [
                    o.outcome_id
                    for o in outcomes
                    if _is_verified_success(o)
                    and target_attrs.intersection(o.project_context.context_attributes())
                ]
                if matching_success_ids:
                    bonus = min(0.08, 0.04 * len(matching_success_ids))
                    score = _clamp(score + bonus)
                    reasons.append(
                        ScoreChangeReason(
                            factor="context_match_verified_bonus",
                            delta=round(bonus, 4),
                            explanation=(
                                f"Boosted by +{bonus:.3f} based on {len(matching_success_ids)} "
                                "verified outcome(s) in matching project context."
                            ),
                            supporting_outcome_ids=matching_success_ids,
                        )
                    )

            tier = self._classify_tier(
                confidence=score,
                avg_adapter_effort_hours=snapshot.avg_adapter_effort_hours,
                failed_projects=snapshot.failed_projects,
                single_project_guardrail_applied=snapshot.single_project_guardrail_applied,
                has_context_incompatibility=bool(matched_incompats),
            )
            if snapshot.avg_adapter_effort_hours > 4.0:
                warnings.append(
                    f"High average adapter effort ({snapshot.avg_adapter_effort_hours:.1f}h)."
                )
            if snapshot.single_project_guardrail_applied:
                warnings.append(
                    "Single-project failure observed; guarded against premature condemnation."
                )

            explanation = (
                f"{cap_id}: effective_score={score:.3f} (global={snapshot.updated_confidence:.3f}, "
                f"tier={tier.value})."
            )
            recommendations.append(
                ContextualRecommendation(
                    capability_id=cap_id,
                    global_confidence=snapshot.updated_confidence,
                    effective_score=round(score, 4),
                    recommendation_tier=tier,
                    matched_incompatibilities=matched_incompats,
                    warnings=warnings,
                    score_changes=reasons,
                    explanation=explanation,
                )
            )

        recommendations.sort(key=lambda r: (-r.effective_score, r.capability_id))
        return recommendations

    def _compute_snapshot(self, capability_id: str) -> CapabilityConfidenceSnapshot:
        base = self.get_base_confidence(capability_id)
        outcomes = self._outcomes.get(capability_id, [])
        incompatibilities = self.detect_incompatibilities(capability_id)
        incompat_pairs = {(i.context_attribute, i.context_value) for i in incompatibilities}

        reuse_events = [evt for o in outcomes if (evt := _to_reuse_event(o)) is not None]
        reuse_report = compute_reuse_effectiveness(reuse_events)
        reuse_summary = asdict(reuse_report)

        if not outcomes:
            return CapabilityConfidenceSnapshot(
                capability_id=capability_id,
                base_confidence=base,
                updated_confidence=base,
                confidence_delta=0.0,
                recommendation_tier=RecommendationTier.CAUTIOUS
                if base < 0.6
                else RecommendationTier.RECOMMENDED,
                total_outcomes=0,
                distinct_projects=0,
                repeatable_verified_projects=0,
                failed_projects=0,
                single_project_guardrail_applied=False,
                avg_adapter_effort_hours=0.0,
                total_integration_defects=0,
                score_changes=[],
                incompatibilities=[],
                reuse_summary=reuse_summary,
                explanation_summary=f"No recorded outcomes yet; retaining baseline confidence {base:.3f}.",
            )

        distinct_projects = {o.project_context.project_id for o in outcomes}
        verified_successes = [o for o in outcomes if _is_verified_success(o)]
        failures = [o for o in outcomes if _is_failure(o)]
        rejections = [o for o in outcomes if o.status == CapabilityOutcomeStatus.REJECTED]

        verified_success_projects = {o.project_context.project_id for o in verified_successes}
        failed_projects = {o.project_context.project_id for o in failures}

        score_changes: list[ScoreChangeReason] = []
        running_delta = 0.0

        # 1. Repeatable verified success boost (context-normalized)
        if verified_successes:
            repeat_factor = (
                0.5
                if len(verified_success_projects) == 1
                else (0.85 if len(verified_success_projects) == 2 else 1.0)
            )
            weighted_sum = sum(
                o.project_context.success_normalization_weight() for o in verified_successes
            )
            raw_boost = min(0.35, 0.09 * weighted_sum * repeat_factor)
            running_delta += raw_boost
            score_changes.append(
                ScoreChangeReason(
                    factor="repeatable_verified_success",
                    delta=round(raw_boost, 4),
                    explanation=(
                        f"+{raw_boost:.3f} from {len(verified_successes)} verified success(es) "
                        f"across {len(verified_success_projects)} distinct project(s) "
                        f"(repeatability multiplier={repeat_factor:.2f})."
                    ),
                    supporting_outcome_ids=[o.outcome_id for o in verified_successes],
                )
            )

        # 2. Context-normalized failure penalty with single-project guardrail
        single_project_guardrail_applied = False
        if failures:
            raw_failure_penalty = 0.0
            dampened_ids: list[str] = []
            for o in failures:
                weight = o.project_context.failure_normalization_weight()
                o_attrs = set(o.project_context.context_attributes())
                if o_attrs.intersection(incompat_pairs) and len(verified_success_projects) >= 1:
                    # Context-specific incompatibility dampens global penalty
                    weight *= 0.5
                    dampened_ids.append(o.outcome_id)
                raw_failure_penalty += 0.14 * weight

            applied_penalty = min(0.55, raw_failure_penalty)
            if len(failed_projects) == 1 and applied_penalty > SINGLE_PROJECT_MAX_FAILURE_PENALTY:
                applied_penalty = SINGLE_PROJECT_MAX_FAILURE_PENALTY
                single_project_guardrail_applied = True
            elif len(failed_projects) == 1:
                single_project_guardrail_applied = True

            running_delta -= applied_penalty
            score_changes.append(
                ScoreChangeReason(
                    factor="context_normalized_failure",
                    delta=round(-applied_penalty, 4),
                    explanation=(
                        f"-{applied_penalty:.3f} from {len(failures)} failure(s) across "
                        f"{len(failed_projects)} distinct project(s), normalized by project complexity."
                    ),
                    supporting_outcome_ids=[o.outcome_id for o in failures],
                )
            )
            if dampened_ids:
                score_changes.append(
                    ScoreChangeReason(
                        factor="incompatibility_context_dampening",
                        delta=0.0,
                        explanation=(
                            f"Global failure penalty dampened for {len(dampened_ids)} outcome(s) "
                            "matching project-specific incompatibilities while succeeding elsewhere."
                        ),
                        supporting_outcome_ids=dampened_ids,
                    )
                )
            if single_project_guardrail_applied:
                score_changes.append(
                    ScoreChangeReason(
                        factor="single_project_guardrail",
                        delta=0.0,
                        explanation=(
                            f"All failures originate from a single project ({next(iter(failed_projects))}); "
                            f"penalty capped at -{SINGLE_PROJECT_MAX_FAILURE_PENALTY:.2f} so one project "
                            "cannot automatically condemn a generally useful capability."
                        ),
                        supporting_outcome_ids=[o.outcome_id for o in failures],
                    )
                )

        # 3. Repeated rejection signal (requires >= 2 distinct projects)
        rejected_projects = {o.project_context.project_id for o in rejections}
        if len(rejected_projects) >= 2:
            rej_penalty = min(0.10, 0.03 * len(rejected_projects))
            running_delta -= rej_penalty
            score_changes.append(
                ScoreChangeReason(
                    factor="repeated_rejection_signal",
                    delta=round(-rej_penalty, 4),
                    explanation=(
                        f"-{rej_penalty:.3f} from repeated rejections across "
                        f"{len(rejected_projects)} distinct projects."
                    ),
                    supporting_outcome_ids=[o.outcome_id for o in rejections],
                )
            )

        # 4. Adapter effort penalty
        adapter_efforts = [
            o.adapter_effort_hours for o in outcomes if o.status != CapabilityOutcomeStatus.REJECTED
        ]
        avg_adapter_effort = sum(adapter_efforts) / len(adapter_efforts) if adapter_efforts else 0.0
        if avg_adapter_effort > 4.0:
            effort_penalty = min(0.10, (avg_adapter_effort - 4.0) * 0.01)
            running_delta -= effort_penalty
            score_changes.append(
                ScoreChangeReason(
                    factor="adapter_effort_penalty",
                    delta=round(-effort_penalty, 4),
                    explanation=(
                        f"-{effort_penalty:.3f} due to elevated average adapter effort "
                        f"({avg_adapter_effort:.2f}h > 4.0h threshold)."
                    ),
                    supporting_outcome_ids=[
                        o.outcome_id for o in outcomes if o.adapter_effort_hours > 4.0
                    ],
                )
            )

        # 5. Integration defects penalty
        all_defects = [d for o in outcomes for d in o.integration_defects]
        if all_defects:
            defect_raw = 0.0
            for defect in all_defects:
                weight = _DEFECT_WEIGHTS[defect.severity]
                defect_raw += weight * (0.5 if defect.resolved else 1.0)
            # Normalize by distinct project count to avoid over-penalizing widely used capabilities
            defect_penalty = min(0.15, defect_raw / max(1, len(distinct_projects)))
            if single_project_guardrail_applied and len(distinct_projects) == 1:
                defect_penalty = min(defect_penalty, 0.05)
            running_delta -= defect_penalty
            score_changes.append(
                ScoreChangeReason(
                    factor="integration_defect_penalty",
                    delta=round(-defect_penalty, 4),
                    explanation=(
                        f"-{defect_penalty:.3f} from {len(all_defects)} integration defect(s) "
                        f"normalized across {len(distinct_projects)} project(s)."
                    ),
                    supporting_outcome_ids=[
                        o.outcome_id for o in outcomes if o.integration_defects
                    ],
                )
            )

        # 6. Runtime metrics adjustment
        runtime_outcomes = [o for o in outcomes if o.runtime_metrics is not None]
        if runtime_outcomes:
            rt_delta = 0.0
            for o in runtime_outcomes:
                m = o.runtime_metrics
                assert m is not None
                if m.error_rate is not None:
                    if m.error_rate > 0.05:
                        rt_delta -= 0.04
                    elif m.error_rate <= 0.01:
                        rt_delta += 0.02
                if m.availability is not None:
                    if m.availability < 0.99:
                        rt_delta -= 0.04
                    elif m.availability >= 0.999:
                        rt_delta += 0.02
                if m.latency_p95_ms is not None and m.latency_p95_ms > 1000.0:
                    rt_delta -= 0.02
            rt_delta = _clamp(rt_delta / len(runtime_outcomes), -0.08, 0.06)
            if abs(rt_delta) >= 0.001:
                running_delta += rt_delta
                score_changes.append(
                    ScoreChangeReason(
                        factor="runtime_health_adjustment",
                        delta=round(rt_delta, 4),
                        explanation=(
                            f"{rt_delta:+.3f} from observed runtime telemetry across "
                            f"{len(runtime_outcomes)} outcome(s)."
                        ),
                        supporting_outcome_ids=[o.outcome_id for o in runtime_outcomes],
                    )
                )

        updated = _clamp(base + running_delta)
        if single_project_guardrail_applied:
            floor = min(
                base,
                max(SINGLE_PROJECT_CONFIDENCE_FLOOR, base - SINGLE_PROJECT_MAX_FAILURE_PENALTY),
            )
            if updated < floor:
                updated = floor

        updated = round(updated, 4)
        actual_delta = round(updated - base, 4)

        tier = self._classify_tier(
            confidence=updated,
            avg_adapter_effort_hours=avg_adapter_effort,
            failed_projects=len(failed_projects),
            single_project_guardrail_applied=single_project_guardrail_applied,
            has_context_incompatibility=False,
        )

        summary_parts = [f"{r.factor} ({r.delta:+.3f})" for r in score_changes if r.delta != 0]
        if summary_parts:
            explanation_summary = (
                f"Confidence moved from {base:.3f} to {updated:.3f} ({actual_delta:+.3f}) via: "
                + ", ".join(summary_parts)
                + "."
            )
        else:
            explanation_summary = (
                f"Confidence remained at {updated:.3f} across {len(outcomes)} outcome(s)."
            )

        return CapabilityConfidenceSnapshot(
            capability_id=capability_id,
            base_confidence=base,
            updated_confidence=updated,
            confidence_delta=actual_delta,
            recommendation_tier=tier,
            total_outcomes=len(outcomes),
            distinct_projects=len(distinct_projects),
            repeatable_verified_projects=len(verified_success_projects),
            failed_projects=len(failed_projects),
            single_project_guardrail_applied=single_project_guardrail_applied,
            avg_adapter_effort_hours=round(avg_adapter_effort, 3),
            total_integration_defects=len(all_defects),
            score_changes=score_changes,
            incompatibilities=incompatibilities,
            reuse_summary=reuse_summary,
            explanation_summary=explanation_summary,
        )

    @staticmethod
    def _classify_tier(
        *,
        confidence: float,
        avg_adapter_effort_hours: float,
        failed_projects: int,
        single_project_guardrail_applied: bool,
        has_context_incompatibility: bool,
    ) -> RecommendationTier:
        if has_context_incompatibility and confidence < 0.45:
            return RecommendationTier.DISCOURAGED
        if not single_project_guardrail_applied and failed_projects >= 2 and confidence < 0.35:
            return RecommendationTier.DISCOURAGED
        if has_context_incompatibility or confidence < 0.55:
            return RecommendationTier.CAUTIOUS
        if avg_adapter_effort_hours > 4.0:
            return RecommendationTier.NEEDS_ADAPTER
        return RecommendationTier.RECOMMENDED

    def _sync_outcome_to_memory(
        self,
        outcome: CapabilityUseOutcome,
        snapshot: CapabilityConfidenceSnapshot,
    ) -> None:
        """Persist an evidence-backed lesson into DurableEngineeringMemory."""
        assert self._memory is not None
        evidence_refs = outcome.all_evidence_refs()
        if not evidence_refs:
            return

        verified = _is_verified_success(outcome)
        failed = _is_failure(outcome)
        # DurableEngineeringMemory forbids unverified lessons with confidence > 0.5
        lesson_confidence = (
            snapshot.updated_confidence if verified else min(0.45, snapshot.updated_confidence)
        )

        env_reqs: dict[str, Any] = {}
        if outcome.project_context.runtime:
            env_reqs["runtime"] = outcome.project_context.runtime
        if outcome.project_context.framework:
            env_reqs["framework"] = outcome.project_context.framework
        env_reqs["complexity_tier"] = outcome.project_context.complexity_tier.value

        errors = [d.description for d in outcome.integration_defects]
        failed_approaches = (
            [outcome.rejection_reason or f"Failed integration of {outcome.capability_id}"]
            if failed
            else []
        )
        successful_fixes = (
            [outcome.adaptation_notes] if verified and outcome.adaptation_notes else []
        )
        incompat_conditions = [
            f"{i.context_attribute}={i.context_value}" for i in snapshot.incompatibilities
        ]

        self._memory.record_lesson(
            project_name=outcome.project_context.project_id,
            requirement=f"Capability use outcome ({outcome.status.value}) for {outcome.capability_id}",
            architecture=outcome.project_context.architecture_style,
            selected_capabilities=[outcome.capability_id],
            integration_decisions=[
                f"status={outcome.status.value}",
                f"adapter_effort_hours={outcome.adapter_effort_hours}",
            ],
            errors_encountered=errors,
            failed_approaches=failed_approaches,
            successful_fixes=successful_fixes,
            test_results=(
                {
                    "passed": outcome.verifier_outcome.passed,
                    "tests_passed": outcome.verifier_outcome.tests_passed,
                    "tests_failed": outcome.verifier_outcome.tests_failed,
                }
                if outcome.verifier_outcome
                else {}
            ),
            security_results=(
                {"security_passed": outcome.verifier_outcome.security_passed}
                if outcome.verifier_outcome
                else {}
            ),
            environment_requirements=env_reqs,
            known_failure_conditions=incompat_conditions,
            evidence_refs=evidence_refs,
            verified=verified,
            confidence=lesson_confidence,
            memory_type="capability_outcome",
            source="catalog_memory_bridge",
            outcome_links=[outcome.outcome_id],
        )
