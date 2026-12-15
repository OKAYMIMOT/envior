"""P8-01 — Self-improvement signal detector engine.

Detects measurable ENVIOR weaknesses from telemetry, benchmarks, retrieval packs,
model routing costs, UX abandonment, verifier accuracy, production incidents,
and user feedback. Clusters duplicate improvement proposals, estimates impact,
confidence, risk, and effort, and strictly enforces read-only operation (no code
changes are ever made by this detector).
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from packages.common_models.self_improvement_signals import (
    ConfidenceEstimate,
    ConfidenceLevel,
    DetectionReport,
    DetectionRequest,
    EffortEstimate,
    EffortSize,
    EstimateBreakdown,
    EvidenceSourceSystem,
    ImpactEstimate,
    ImprovementProposal,
    ImprovementSignal,
    MeasuredEvidence,
    ProposalCluster,
    ReadOnlySafetyAudit,
    RiskEstimate,
    SeverityLevel,
    SignalCategory,
    SignalObservation,
    SignalThresholds,
)

_SEVERITY_ORDER: dict[SeverityLevel, int] = {
    SeverityLevel.LOW: 0,
    SeverityLevel.MEDIUM: 1,
    SeverityLevel.HIGH: 2,
    SeverityLevel.CRITICAL: 3,
}

_CATEGORY_BASE_IMPACT: dict[SignalCategory, float] = {
    SignalCategory.PRODUCTION_INCIDENT: 0.85,
    SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE: 0.80,
    SignalCategory.REPEATED_FAILED_TASKS: 0.72,
    SignalCategory.HIGH_REPAIR_REWORK_RATE: 0.65,
    SignalCategory.LOW_RETRIEVAL_PRECISION: 0.62,
    SignalCategory.EXPENSIVE_MODEL_ROUTING: 0.58,
    SignalCategory.UI_TASK_ABANDONMENT: 0.60,
    SignalCategory.USER_FEEDBACK: 0.52,
}

_CATEGORY_BASE_RISK: dict[SignalCategory, float] = {
    SignalCategory.PRODUCTION_INCIDENT: 0.65,
    SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE: 0.70,
    SignalCategory.REPEATED_FAILED_TASKS: 0.45,
    SignalCategory.HIGH_REPAIR_REWORK_RATE: 0.40,
    SignalCategory.LOW_RETRIEVAL_PRECISION: 0.30,
    SignalCategory.EXPENSIVE_MODEL_ROUTING: 0.35,
    SignalCategory.UI_TASK_ABANDONMENT: 0.25,
    SignalCategory.USER_FEEDBACK: 0.25,
}

_CATEGORY_BASE_EFFORT: dict[SignalCategory, float] = {
    SignalCategory.PRODUCTION_INCIDENT: 0.65,
    SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE: 0.60,
    SignalCategory.REPEATED_FAILED_TASKS: 0.50,
    SignalCategory.HIGH_REPAIR_REWORK_RATE: 0.48,
    SignalCategory.LOW_RETRIEVAL_PRECISION: 0.40,
    SignalCategory.EXPENSIVE_MODEL_ROUTING: 0.32,
    SignalCategory.UI_TASK_ABANDONMENT: 0.42,
    SignalCategory.USER_FEEDBACK: 0.35,
}

_CATEGORY_RECOMMENDED_FOCUS: dict[SignalCategory, str] = {
    SignalCategory.REPEATED_FAILED_TASKS: (
        "Audit recurring task failure signatures, tighten pre-execution contracts, "
        "and add regression tests for the failing path."
    ),
    SignalCategory.HIGH_REPAIR_REWORK_RATE: (
        "Reduce repair loops by improving task specifications, context pack accuracy, "
        "and targeted pre-commit validation checks."
    ),
    SignalCategory.LOW_RETRIEVAL_PRECISION: (
        "Tune symbol/source retrieval ranking weights, tighten relevance filters, "
        "and benchmark context packs against baseline precision."
    ),
    SignalCategory.EXPENSIVE_MODEL_ROUTING: (
        "Rebalance adaptive model routing thresholds, cache hit policies, and "
        "escalation rules to lower cost per verified outcome."
    ),
    SignalCategory.UI_TASK_ABANDONMENT: (
        "Inspect user journey drop-off steps, simplify progressive disclosure, and "
        "re-verify UX usability and accessibility benchmarks."
    ),
    SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE: (
        "Calibrate verification assertions, eliminate flaky or blind checks, and "
        "validate against labelled ground-truth verification suites."
    ),
    SignalCategory.PRODUCTION_INCIDENT: (
        "Trace incident root cause, strengthen fault-injection resilience tests, "
        "and add automated rollback/circuit-breaker safeguards."
    ),
    SignalCategory.USER_FEEDBACK: (
        "Synthesize recurring user friction points into bounded acceptance criteria "
        "and verify improvements with user-facing telemetry."
    ),
}

_PROTECTED_PATH_TOKENS: tuple[str, ...] = (
    "auth",
    "rbac",
    "permission",
    "security",
    "sandbox",
    "db",
    "migration",
    "model_routing",
    "verifier",
    "verification",
    "control-plane/app/main.py",
)

_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "over",
        "under",
        "high",
        "low",
        "rate",
        "task",
        "tasks",
        "error",
        "errors",
        "signal",
        "detected",
    }
)


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


def _normalize_component(component: str) -> str:
    return component.strip().replace("\\", "/").lower()


def _tokenize(text: str) -> set[str]:
    tokens = {
        tok
        for tok in re.findall(r"[a-z0-9_]+", text.lower())
        if len(tok) >= 3 and tok not in _STOPWORDS
    }
    return tokens


def _jaccard_similarity(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    union = left | right
    if not union:
        return 0.0
    return len(left & right) / len(union)


def _stable_id(prefix: str, seed: str) -> str:
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def _score_to_severity(score: float) -> SeverityLevel:
    if score >= 0.80:
        return SeverityLevel.CRITICAL
    if score >= 0.60:
        return SeverityLevel.HIGH
    if score >= 0.35:
        return SeverityLevel.MEDIUM
    return SeverityLevel.LOW


def _score_to_confidence(score: float) -> ConfidenceLevel:
    if score >= 0.75:
        return ConfidenceLevel.HIGH
    if score >= 0.45:
        return ConfidenceLevel.MEDIUM
    return ConfidenceLevel.LOW


def _score_to_effort(score: float) -> tuple[EffortSize, float]:
    if score < 0.25:
        return EffortSize.XS, 2.0
    if score < 0.45:
        return EffortSize.S, 6.0
    if score < 0.65:
        return EffortSize.M, 16.0
    if score < 0.82:
        return EffortSize.L, 32.0
    return EffortSize.XL, 64.0


def _is_protected_component(component: str) -> bool:
    normalized = _normalize_component(component)
    return any(token in normalized for token in _PROTECTED_PATH_TOKENS)


class SelfImprovementSignalDetector:
    """Read-only evidence-backed weakness detector for ENVIOR Phase 8 (P8-01).

    Invariants:
    - Never writes files, executes shell commands, or mutates repository state.
    - Every emitted signal and proposal links to >= 1 MeasuredEvidence record.
    - Duplicate/overlapping signals are deterministically clustered.
    - Every proposal carries impact, confidence, risk, and effort estimates.
    """

    READ_ONLY_MODE: bool = True

    def detect(self, request: DetectionRequest) -> DetectionReport:
        """Analyze observations, emit evidence-backed signals, and cluster proposals."""
        thresholds = request.thresholds
        signals: list[ImprovementSignal] = []

        for obs in request.observations:
            signal = self._evaluate_observation(obs, thresholds)
            if signal is not None:
                signals.append(signal)

        clusters = self._cluster_signals(signals, thresholds)
        proposals = [cluster.representative_proposal for cluster in clusters]
        proposals.sort(key=lambda p: p.estimates.priority_score, reverse=True)
        clusters.sort(
            key=lambda c: c.representative_proposal.estimates.priority_score,
            reverse=True,
        )

        counts = Counter(sig.category.value for sig in signals)
        duplicates_collapsed = sum(cluster.duplicate_count for cluster in clusters)
        report_seed = (
            f"{request.run_label}:{len(request.observations)}:"
            f"{','.join(sorted(sig.signal_id for sig in signals))}"
        )

        return DetectionReport(
            report_id=_stable_id("p8sig-report", report_seed),
            run_label=request.run_label,
            total_observations_ingested=len(request.observations),
            signals_detected_count=len(signals),
            clusters_count=len(clusters),
            duplicates_collapsed_count=duplicates_collapsed,
            signals_by_category=dict(counts),
            signals=signals,
            clusters=clusters,
            proposals=proposals,
            safety_audit=ReadOnlySafetyAudit(),
        )

    def _effective_threshold(
        self,
        obs: SignalObservation,
        thresholds: SignalThresholds,
    ) -> float:
        if obs.threshold_value is not None:
            return obs.threshold_value
        mapping: dict[SignalCategory, float] = {
            SignalCategory.REPEATED_FAILED_TASKS: float(thresholds.min_repeated_task_failures),
            SignalCategory.HIGH_REPAIR_REWORK_RATE: thresholds.max_repair_rework_rate,
            SignalCategory.LOW_RETRIEVAL_PRECISION: thresholds.min_retrieval_precision,
            SignalCategory.EXPENSIVE_MODEL_ROUTING: thresholds.max_model_cost_multiplier,
            SignalCategory.UI_TASK_ABANDONMENT: thresholds.max_ui_abandonment_rate,
            SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE: thresholds.max_verifier_error_rate,
            SignalCategory.PRODUCTION_INCIDENT: 1.0,
            SignalCategory.USER_FEEDBACK: thresholds.max_user_satisfaction_score,
        }
        return mapping[obs.category]

    def _is_weakness_triggered(
        self,
        obs: SignalObservation,
        threshold: float,
        thresholds: SignalThresholds,
    ) -> bool:
        cat = obs.category
        if cat in (
            SignalCategory.LOW_RETRIEVAL_PRECISION,
            SignalCategory.USER_FEEDBACK,
        ):
            return obs.observed_value <= threshold

        if cat == SignalCategory.PRODUCTION_INCIDENT:
            if obs.severity_hint is not None:
                return _SEVERITY_ORDER[obs.severity_hint] >= _SEVERITY_ORDER[
                    thresholds.min_incident_severity
                ]
            return obs.observed_value >= threshold

        return obs.observed_value >= threshold

    def _evaluate_observation(
        self,
        obs: SignalObservation,
        thresholds: SignalThresholds,
    ) -> ImprovementSignal | None:
        threshold = self._effective_threshold(obs, thresholds)
        if not self._is_weakness_triggered(obs, threshold, thresholds):
            return None

        component = _normalize_component(obs.component)
        symptom_key = obs.symptom_key.strip().lower() if obs.symptom_key.strip() else ""
        if not symptom_key:
            tokens = sorted(_tokenize(f"{obs.title} {obs.metric_name}"))
            symptom_key = "_".join(tokens[:4]) if tokens else obs.category.value

        direction = (
            "<="
            if obs.category
            in (SignalCategory.LOW_RETRIEVAL_PRECISION, SignalCategory.USER_FEEDBACK)
            else ">="
        )
        evidence_summary = (
            obs.description.strip()
            or f"{obs.metric_name}={obs.observed_value:.4g} ({obs.unit}) breached "
            f"threshold {direction} {threshold:.4g} across {obs.sample_size} sample(s)."
        )

        evidence = MeasuredEvidence(
            evidence_id=_stable_id(
                "ev",
                f"{obs.observation_id}:{obs.source_system.value}:{obs.metric_name}:{obs.observed_value}",
            ),
            source_system=obs.source_system,
            metric_name=obs.metric_name,
            observed_value=obs.observed_value,
            threshold_value=threshold,
            unit=obs.unit,
            sample_size=obs.sample_size,
            artifact_ref=obs.artifact_ref,
            observed_at=obs.observed_at,
            summary=evidence_summary,
            metadata=dict(obs.metadata),
        )

        signal_id = _stable_id(
            "sig",
            f"{obs.observation_id}:{obs.category.value}:{component}:{symptom_key}",
        )
        return ImprovementSignal(
            signal_id=signal_id,
            category=obs.category,
            component=component,
            symptom_key=symptom_key,
            title=obs.title.strip(),
            summary=evidence_summary,
            evidence_links=[evidence],
            detected_at=obs.observed_at,
            metadata={
                **obs.metadata,
                "observation_id": obs.observation_id,
                "severity_hint": obs.severity_hint.value if obs.severity_hint else None,
            },
        )

    def _cluster_signals(
        self,
        signals: list[ImprovementSignal],
        thresholds: SignalThresholds,
    ) -> list[ProposalCluster]:
        buckets: list[list[ImprovementSignal]] = []
        bucket_tokens: list[set[str]] = []

        for sig in signals:
            sig_tokens = _tokenize(f"{sig.title} {sig.summary} {sig.symptom_key}")
            matched_idx: int | None = None

            for idx, group in enumerate(buckets):
                anchor = group[0]
                if anchor.category != sig.category or anchor.component != sig.component:
                    continue
                if anchor.symptom_key == sig.symptom_key:
                    matched_idx = idx
                    break
                similarity = _jaccard_similarity(bucket_tokens[idx], sig_tokens)
                if similarity >= thresholds.cluster_similarity_threshold:
                    matched_idx = idx
                    break

            if matched_idx is None:
                buckets.append([sig])
                bucket_tokens.append(set(sig_tokens))
            else:
                buckets[matched_idx].append(sig)
                bucket_tokens[matched_idx].update(sig_tokens)

        clusters: list[ProposalCluster] = []
        for group in buckets:
            clusters.append(self._build_cluster(group))
        return clusters

    def _build_cluster(self, group: list[ImprovementSignal]) -> ProposalCluster:
        anchor = group[0]
        category = anchor.category
        canonical_component = anchor.component
        symptom_fingerprint = anchor.symptom_key

        affected_components = sorted({sig.component for sig in group})
        member_signal_ids = [sig.signal_id for sig in group]
        duplicate_count = len(group) - 1

        # Merge and deduplicate measured evidence by evidence_id
        seen_ev: dict[str, MeasuredEvidence] = {}
        for sig in group:
            for ev in sig.evidence_links:
                seen_ev[ev.evidence_id] = ev
        merged_evidence = list(seen_ev.values())

        timestamps = [sig.detected_at for sig in group]
        first_seen = min(timestamps)
        last_seen = max(timestamps)

        cluster_id = _stable_id(
            "cluster",
            f"{category.value}:{canonical_component}:{symptom_fingerprint}",
        )
        estimates = self._estimate_cluster(
            category=category,
            affected_components=affected_components,
            evidence_links=merged_evidence,
            duplicate_count=duplicate_count,
            group=group,
        )

        proposal_id = _stable_id("prop", f"{cluster_id}:{len(merged_evidence)}")
        total_samples = sum(ev.sample_size for ev in merged_evidence)
        problem_statement = (
            f"Detected {category.value.replace('_', ' ')} in {canonical_component} "
            f"({len(group)} signal(s), {len(merged_evidence)} evidence record(s), "
            f"{total_samples} sample(s)): {anchor.summary}"
        )

        proposal = ImprovementProposal(
            proposal_id=proposal_id,
            cluster_id=cluster_id,
            category=category,
            title=anchor.title,
            problem_statement=problem_statement,
            recommended_focus=_CATEGORY_RECOMMENDED_FOCUS[category],
            affected_components=affected_components,
            evidence_links=merged_evidence,
            estimates=estimates,
            code_changes_made=False,
        )

        return ProposalCluster(
            cluster_id=cluster_id,
            category=category,
            canonical_component=canonical_component,
            symptom_fingerprint=symptom_fingerprint,
            member_signal_ids=member_signal_ids,
            duplicate_count=duplicate_count,
            affected_components=affected_components,
            evidence_links=merged_evidence,
            representative_proposal=proposal,
            first_seen_at=first_seen,
            last_seen_at=last_seen,
        )

    def _estimate_cluster(
        self,
        *,
        category: SignalCategory,
        affected_components: list[str],
        evidence_links: list[MeasuredEvidence],
        duplicate_count: int,
        group: list[ImprovementSignal],
    ) -> EstimateBreakdown:
        # 1. Impact estimate
        breach_ratios: list[float] = []
        for ev in evidence_links:
            denom = abs(ev.threshold_value) if abs(ev.threshold_value) > 1e-9 else 1.0
            if category in (
                SignalCategory.LOW_RETRIEVAL_PRECISION,
                SignalCategory.USER_FEEDBACK,
            ):
                breach = max(0.0, (ev.threshold_value - ev.observed_value) / denom)
            else:
                breach = max(0.0, (ev.observed_value - ev.threshold_value) / denom)
            breach_ratios.append(min(1.0, breach))

        avg_breach = sum(breach_ratios) / len(breach_ratios) if breach_ratios else 0.0
        duplicate_boost = min(0.15, duplicate_count * 0.04)
        severity_boost = 0.0
        for sig in group:
            hint = sig.metadata.get("severity_hint")
            if hint == SeverityLevel.CRITICAL.value:
                severity_boost = max(severity_boost, 0.12)
            elif hint == SeverityLevel.HIGH.value:
                severity_boost = max(severity_boost, 0.06)

        impact_score = round(
            _clamp(
                _CATEGORY_BASE_IMPACT[category]
                + 0.20 * avg_breach
                + duplicate_boost
                + severity_boost
            ),
            4,
        )
        impact = ImpactEstimate(
            score=impact_score,
            level=_score_to_severity(impact_score),
            rationale=(
                f"Category base={_CATEGORY_BASE_IMPACT[category]:.2f}, "
                f"avg threshold breach={avg_breach:.2f}, "
                f"duplicate boost={duplicate_boost:.2f}."
            ),
        )

        # 2. Confidence estimate
        total_samples = sum(ev.sample_size for ev in evidence_links)
        evidence_count = len(evidence_links)
        distinct_sources = len({ev.source_system for ev in evidence_links})
        sample_factor = min(1.0, math.log10(total_samples + 1) / 2.0)  # ~1.0 at 100 samples
        evidence_factor = min(1.0, evidence_count / 3.0)
        source_bonus = 0.10 if distinct_sources >= 2 else 0.0
        confidence_score = round(
            _clamp(0.20 + 0.45 * sample_factor + 0.25 * evidence_factor + source_bonus),
            4,
        )
        confidence = ConfidenceEstimate(
            score=confidence_score,
            level=_score_to_confidence(confidence_score),
            sample_size=total_samples,
            evidence_count=evidence_count,
            rationale=(
                f"Backed by {evidence_count} evidence record(s) across "
                f"{total_samples} sample(s) from {distinct_sources} source system(s)."
            ),
        )

        # 3. Risk estimate
        protected_touched = any(_is_protected_component(c) for c in affected_components)
        blast_radius_penalty = min(0.20, max(0, len(affected_components) - 1) * 0.08)
        protected_penalty = 0.25 if protected_touched else 0.0
        risk_score = round(
            _clamp(
                _CATEGORY_BASE_RISK[category]
                + protected_penalty
                + blast_radius_penalty
            ),
            4,
        )
        risk = RiskEstimate(
            score=risk_score,
            level=_score_to_severity(risk_score),
            protected_path_touched=protected_touched,
            rationale=(
                f"Base risk={_CATEGORY_BASE_RISK[category]:.2f}; "
                f"protected_path_touched={protected_touched}; "
                f"affected_components={len(affected_components)}."
            ),
        )

        # 4. Effort estimate
        effort_score = round(
            _clamp(
                _CATEGORY_BASE_EFFORT[category]
                + (0.15 if protected_touched else 0.0)
                + min(0.20, max(0, len(affected_components) - 1) * 0.07)
            ),
            4,
        )
        effort_size, estimated_hours = _score_to_effort(effort_score)
        effort = EffortEstimate(
            score=effort_score,
            size=effort_size,
            estimated_hours=estimated_hours,
            rationale=(
                f"Estimated {effort_size.value.upper()} ({estimated_hours:.0f}h) for "
                f"{len(affected_components)} component(s) "
                f"({'including protected path review' if protected_touched else 'standard scope'})."
            ),
        )

        priority_score = round(
            _clamp(
                0.45 * impact_score
                + 0.30 * confidence_score
                + 0.15 * (1.0 - effort_score)
                + 0.10 * (1.0 - risk_score)
            ),
            4,
        )

        return EstimateBreakdown(
            impact=impact,
            confidence=confidence,
            risk=risk,
            effort=effort,
            priority_score=priority_score,
        )

    @staticmethod
    def observation_from_context_benchmark(
        *,
        observation_id: str,
        component: str,
        precision_score: float,
        sample_size: int,
        pack_id: str,
    ) -> SignalObservation:
        """Adapter to ingest P7-03 context pack retrieval precision metrics."""
        return SignalObservation(
            observation_id=observation_id,
            category=SignalCategory.LOW_RETRIEVAL_PRECISION,
            component=component,
            symptom_key="context_pack_low_precision",
            title=f"Low retrieval precision in {component}",
            description=(
                f"Context pack {pack_id} achieved retrieval precision "
                f"{precision_score:.2f} across {sample_size} queries."
            ),
            source_system=EvidenceSourceSystem.CONTEXT_PACK_RETRIEVAL,
            metric_name="retrieval_precision",
            observed_value=precision_score,
            unit="ratio",
            sample_size=sample_size,
            artifact_ref=pack_id,
            observed_at=datetime.now(UTC),
        )

    @staticmethod
    def observation_from_cost_telemetry(
        *,
        observation_id: str,
        component: str,
        actual_cost_usd: float,
        baseline_cost_usd: float,
        sample_size: int,
        run_id: str,
    ) -> SignalObservation:
        """Adapter to ingest P7-02/P7-06 model routing cost variance."""
        multiplier = (
            actual_cost_usd / baseline_cost_usd if baseline_cost_usd > 0 else actual_cost_usd
        )
        return SignalObservation(
            observation_id=observation_id,
            category=SignalCategory.EXPENSIVE_MODEL_ROUTING,
            component=component,
            symptom_key="expensive_model_routing_multiplier",
            title=f"Expensive model routing in {component}",
            description=(
                f"Model routing spend ${actual_cost_usd:.4f} is {multiplier:.2f}x "
                f"baseline ${baseline_cost_usd:.4f} (run {run_id})."
            ),
            source_system=EvidenceSourceSystem.ADAPTIVE_MODEL_ROUTER,
            metric_name="model_cost_multiplier",
            observed_value=round(multiplier, 4),
            unit="multiplier",
            sample_size=sample_size,
            artifact_ref=run_id,
            observed_at=datetime.now(UTC),
            metadata={
                "actual_cost_usd": actual_cost_usd,
                "baseline_cost_usd": baseline_cost_usd,
            },
        )


class SignalDetectorRegistry:
    """In-process registry for P8-01 detection reports and proposals."""

    def __init__(self, detector: SelfImprovementSignalDetector | None = None) -> None:
        self._detector = detector or SelfImprovementSignalDetector()
        self._reports: dict[str, DetectionReport] = {}

    def detect_and_store(self, request: DetectionRequest) -> DetectionReport:
        report = self._detector.detect(request)
        self._reports[report.report_id] = report
        return report

    def get_report(self, report_id: str) -> DetectionReport | None:
        return self._reports.get(report_id)

    def list_reports(self) -> list[dict[str, Any]]:
        return [
            {
                "report_id": report.report_id,
                "run_label": report.run_label,
                "generated_at": report.generated_at.isoformat(),
                "total_observations_ingested": report.total_observations_ingested,
                "signals_detected_count": report.signals_detected_count,
                "clusters_count": report.clusters_count,
                "duplicates_collapsed_count": report.duplicates_collapsed_count,
                "code_changes_made": report.safety_audit.code_changes_made,
            }
            for report in self._reports.values()
        ]
