"""PR IA-18 — Model and Agent Performance Profiles engine.

Measures task success, quality, tool-call accuracy, reliability, latency,
token consumption, resource consumption, repair success, human correction,
and cost per verified outcome, separated by task category and difficulty.
Persists profiles and historical snapshots, compares subjects strictly on
equivalent tasks, informs routing, and surfaces poor performance.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.common_models.performance_profiles import (
    ComparisonEntry,
    EquivalentTaskComparison,
    PerformanceHistorySnapshot,
    PerformanceMetricsSummary,
    PerformanceProfile,
    PerformanceStatus,
    PerformanceThresholds,
    PoorPerformanceAlert,
    RoutingRecommendation,
    SlicePerformanceProfile,
    SubjectType,
    TaskCategory,
    TaskComplexity,
    TaskOutcomeRecord,
)


def _profile_key(subject_type: SubjectType, subject_id: str) -> str:
    return f"{subject_type.value}:{subject_id}"


def _slice_key(task_category: TaskCategory, task_difficulty: TaskComplexity) -> str:
    return f"{task_category.value}:{task_difficulty.value}"


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (pct / 100.0) * (len(ordered) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    weight = rank - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def compute_metrics_summary(records: list[TaskOutcomeRecord]) -> PerformanceMetricsSummary:
    """Aggregate all PR IA-18 performance metrics from outcome records."""
    if not records:
        return PerformanceMetricsSummary()

    n = len(records)
    verified_outcomes = sum(1 for r in records if r.task_success)
    task_success_rate = verified_outcomes / n
    avg_quality_score = sum(r.quality_score for r in records) / n

    total_tool_calls = sum(r.tool_calls_total for r in records)
    accurate_tool_calls = sum(min(r.tool_calls_accurate, r.tool_calls_total) for r in records)
    tool_call_accuracy = (accurate_tool_calls / total_tool_calls) if total_tool_calls > 0 else 1.0

    reliability_rate = sum(1 for r in records if r.reliable) / n

    latencies = [r.latency_ms for r in records]
    avg_latency_ms = sum(latencies) / n
    p95_latency_ms = _percentile(latencies, 95.0)

    total_tokens = sum(r.total_tokens for r in records)
    avg_tokens = total_tokens / n

    avg_cpu_seconds = sum(r.cpu_seconds for r in records) / n
    avg_peak_memory_mb = sum(r.peak_memory_mb for r in records) / n

    repairs = [r for r in records if r.repair_attempted]
    repair_attempt_count = len(repairs)
    repair_success_rate = (
        sum(1 for r in repairs if r.repair_succeeded) / repair_attempt_count
        if repair_attempt_count > 0
        else 1.0
    )

    human_correction_rate = sum(1 for r in records if r.human_corrected) / n

    total_cost_usd = sum(r.cost_usd for r in records)
    cost_per_verified_outcome = (
        round(total_cost_usd / verified_outcomes, 6) if verified_outcomes > 0 else None
    )

    # Composite score (0.0 - 1.0) weighted toward verified success, quality,
    # reliability, tool-call accuracy, and low human correction.
    composite_score = round(
        max(
            0.0,
            min(
                1.0,
                0.35 * task_success_rate
                + 0.25 * avg_quality_score
                + 0.15 * reliability_rate
                + 0.15 * tool_call_accuracy
                + 0.10 * (1.0 - human_correction_rate),
            ),
        ),
        4,
    )

    return PerformanceMetricsSummary(
        sample_count=n,
        verified_outcomes=verified_outcomes,
        task_success_rate=round(task_success_rate, 4),
        avg_quality_score=round(avg_quality_score, 4),
        tool_call_accuracy=round(tool_call_accuracy, 4),
        reliability_rate=round(reliability_rate, 4),
        avg_latency_ms=round(avg_latency_ms, 2),
        p95_latency_ms=round(p95_latency_ms, 2),
        avg_tokens=round(avg_tokens, 2),
        total_tokens=total_tokens,
        avg_cpu_seconds=round(avg_cpu_seconds, 4),
        avg_peak_memory_mb=round(avg_peak_memory_mb, 2),
        repair_attempt_count=repair_attempt_count,
        repair_success_rate=round(repair_success_rate, 4),
        human_correction_rate=round(human_correction_rate, 4),
        total_cost_usd=round(total_cost_usd, 6),
        cost_per_verified_outcome=cost_per_verified_outcome,
        composite_score=composite_score,
    )


def classify_performance(
    metrics: PerformanceMetricsSummary,
    thresholds: PerformanceThresholds,
) -> tuple[PerformanceStatus, list[str]]:
    """Classify performance health and return human-readable degradation reasons."""
    if metrics.sample_count < thresholds.min_samples_for_evaluation:
        return PerformanceStatus.INSUFFICIENT_DATA, []

    poor_reasons: list[str] = []
    degraded_reasons: list[str] = []

    if metrics.task_success_rate < thresholds.poor_success_rate:
        poor_reasons.append(
            f"task_success_rate {metrics.task_success_rate:.2f} < {thresholds.poor_success_rate:.2f}"
        )
    elif metrics.task_success_rate < thresholds.degraded_success_rate:
        degraded_reasons.append(
            f"task_success_rate {metrics.task_success_rate:.2f} < {thresholds.degraded_success_rate:.2f}"
        )

    if metrics.avg_quality_score < thresholds.poor_quality_score:
        poor_reasons.append(
            f"avg_quality_score {metrics.avg_quality_score:.2f} < {thresholds.poor_quality_score:.2f}"
        )
    elif metrics.avg_quality_score < thresholds.degraded_quality_score:
        degraded_reasons.append(
            f"avg_quality_score {metrics.avg_quality_score:.2f} < {thresholds.degraded_quality_score:.2f}"
        )

    if metrics.tool_call_accuracy < thresholds.poor_tool_accuracy:
        poor_reasons.append(
            f"tool_call_accuracy {metrics.tool_call_accuracy:.2f} < {thresholds.poor_tool_accuracy:.2f}"
        )

    if metrics.reliability_rate < thresholds.poor_reliability_rate:
        poor_reasons.append(
            f"reliability_rate {metrics.reliability_rate:.2f} < {thresholds.poor_reliability_rate:.2f}"
        )

    if metrics.human_correction_rate > thresholds.max_human_correction_rate:
        poor_reasons.append(
            f"human_correction_rate {metrics.human_correction_rate:.2f} > {thresholds.max_human_correction_rate:.2f}"
        )

    if poor_reasons:
        return PerformanceStatus.POOR, poor_reasons + degraded_reasons
    if degraded_reasons:
        return PerformanceStatus.DEGRADED, degraded_reasons
    return PerformanceStatus.HEALTHY, []


class PerformanceProfileStore:
    """Persistent store and evaluator for model and agent performance profiles."""

    def __init__(
        self,
        storage_path: Path | str | None = None,
        thresholds: PerformanceThresholds | None = None,
        max_history_per_profile: int = 200,
    ) -> None:
        self.storage_path: Path | None = Path(storage_path) if storage_path is not None else None
        self.thresholds: PerformanceThresholds = thresholds or PerformanceThresholds()
        self.max_history_per_profile: int = max(1, max_history_per_profile)
        self._records: dict[str, list[TaskOutcomeRecord]] = {}
        self._profiles: dict[str, PerformanceProfile] = {}

        if self.storage_path is not None and self.storage_path.exists():
            self.reload()

    def record_outcome(self, record: TaskOutcomeRecord) -> PerformanceProfile:
        """Record a single task outcome, update profile + history, and persist."""
        key = _profile_key(record.subject_type, record.subject_id)
        records = self._records.setdefault(key, [])
        records.append(record)

        profile = self._rebuild_profile(
            subject_type=record.subject_type,
            subject_id=record.subject_id,
            records=records,
            trigger_record_id=record.record_id,
            existing=self._profiles.get(key),
        )
        self._profiles[key] = profile
        self._persist()
        return profile

    def record_outcomes(self, records: list[TaskOutcomeRecord]) -> list[PerformanceProfile]:
        """Record multiple outcomes in order and return the updated profiles."""
        updated: dict[str, PerformanceProfile] = {}
        for rec in records:
            key = _profile_key(rec.subject_type, rec.subject_id)
            bucket = self._records.setdefault(key, [])
            bucket.append(rec)
            profile = self._rebuild_profile(
                subject_type=rec.subject_type,
                subject_id=rec.subject_id,
                records=bucket,
                trigger_record_id=rec.record_id,
                existing=self._profiles.get(key),
            )
            self._profiles[key] = profile
            updated[key] = profile
        if records:
            self._persist()
        return list(updated.values())

    def get_profile(
        self, subject_type: SubjectType, subject_id: str
    ) -> PerformanceProfile | None:
        return self._profiles.get(_profile_key(subject_type, subject_id))

    def list_profiles(
        self, subject_type: SubjectType | None = None
    ) -> list[PerformanceProfile]:
        profiles = list(self._profiles.values())
        if subject_type is not None:
            profiles = [p for p in profiles if p.subject_type == subject_type]
        return sorted(profiles, key=lambda p: (p.subject_type.value, p.subject_id))

    def get_history(
        self, subject_type: SubjectType, subject_id: str
    ) -> list[PerformanceHistorySnapshot]:
        profile = self.get_profile(subject_type, subject_id)
        return list(profile.history) if profile is not None else []

    def compare_equivalent_tasks(
        self,
        subject_type: SubjectType,
        task_category: TaskCategory,
        task_difficulty: TaskComplexity,
        subject_ids: list[str] | None = None,
        min_samples: int = 1,
    ) -> EquivalentTaskComparison:
        """Compare models or agents strictly on the same (category, difficulty) slice."""
        skey = _slice_key(task_category, task_difficulty)
        entries: list[ComparisonEntry] = []
        excluded: dict[str, str] = {}

        candidates = self.list_profiles(subject_type=subject_type)
        if subject_ids is not None:
            allowed = set(subject_ids)
            found_ids = {p.subject_id for p in candidates}
            for missing in sorted(allowed - found_ids):
                excluded[missing] = "no_profile_found"
            candidates = [p for p in candidates if p.subject_id in allowed]

        for profile in candidates:
            slice_profile = profile.slices.get(skey)
            if slice_profile is None:
                excluded[profile.subject_id] = f"no_equivalent_tasks_for_{skey}"
                continue
            if slice_profile.metrics.sample_count < min_samples:
                excluded[profile.subject_id] = (
                    f"insufficient_samples ({slice_profile.metrics.sample_count} < {min_samples})"
                )
                continue
            entries.append(
                ComparisonEntry(
                    subject_type=profile.subject_type,
                    subject_id=profile.subject_id,
                    status=slice_profile.status,
                    metrics=slice_profile.metrics,
                    degradation_reasons=list(slice_profile.degradation_reasons),
                )
            )

        entries.sort(
            key=lambda e: (
                -e.metrics.composite_score,
                -e.metrics.task_success_rate,
                e.metrics.cost_per_verified_outcome
                if e.metrics.cost_per_verified_outcome is not None
                else float("inf"),
                e.metrics.avg_latency_ms,
                e.subject_id,
            )
        )

        return EquivalentTaskComparison(
            subject_type=subject_type,
            task_category=task_category,
            task_difficulty=task_difficulty,
            entries=entries,
            winner_subject_id=entries[0].subject_id if entries else None,
            excluded_subjects=excluded,
        )

    def recommend_for_routing(
        self,
        subject_type: SubjectType,
        task_category: TaskCategory,
        task_difficulty: TaskComplexity,
        candidate_ids: list[str] | None = None,
        max_cost_per_verified_outcome: float | None = None,
        max_avg_latency_ms: float | None = None,
        min_samples: int = 1,
    ) -> RoutingRecommendation:
        """Select the best model or agent for a task slice based on verified performance."""
        comparison = self.compare_equivalent_tasks(
            subject_type=subject_type,
            task_category=task_category,
            task_difficulty=task_difficulty,
            subject_ids=candidate_ids,
            min_samples=min_samples,
        )

        eligible: list[ComparisonEntry] = []
        for entry in comparison.entries:
            if entry.status == PerformanceStatus.POOR:
                continue
            if (
                max_cost_per_verified_outcome is not None
                and entry.metrics.cost_per_verified_outcome is not None
                and entry.metrics.cost_per_verified_outcome > max_cost_per_verified_outcome
            ):
                continue
            if (
                max_avg_latency_ms is not None
                and entry.metrics.avg_latency_ms > max_avg_latency_ms
            ):
                continue
            eligible.append(entry)

        if not eligible:
            return RoutingRecommendation(
                subject_type=subject_type,
                task_category=task_category,
                task_difficulty=task_difficulty,
                recommended_subject_id=None,
                ranked_candidates=comparison.entries,
                rationale=(
                    f"No non-poor {subject_type.value} met routing constraints for "
                    f"{_slice_key(task_category, task_difficulty)}; fallback required."
                ),
                fallback_required=True,
            )

        best = eligible[0]
        return RoutingRecommendation(
            subject_type=subject_type,
            task_category=task_category,
            task_difficulty=task_difficulty,
            recommended_subject_id=best.subject_id,
            ranked_candidates=eligible,
            rationale=(
                f"Selected {best.subject_id} for {_slice_key(task_category, task_difficulty)} "
                f"(composite={best.metrics.composite_score:.3f}, "
                f"success={best.metrics.task_success_rate:.2f}, "
                f"status={best.status.value})."
            ),
            fallback_required=False,
        )

    def list_poor_performers(
        self, include_degraded: bool = False
    ) -> list[PoorPerformanceAlert]:
        """Return visible alerts for all poor (and optionally degraded) profiles and slices."""
        target_statuses = {PerformanceStatus.POOR}
        if include_degraded:
            target_statuses.add(PerformanceStatus.DEGRADED)

        alerts: list[PoorPerformanceAlert] = []
        for profile in self.list_profiles():
            if profile.overall_status in target_statuses:
                alerts.append(
                    PoorPerformanceAlert(
                        subject_type=profile.subject_type,
                        subject_id=profile.subject_id,
                        scope="overall",
                        status=profile.overall_status,
                        reasons=list(profile.degradation_reasons),
                        metrics=profile.overall_metrics,
                    )
                )
            for skey, slice_profile in sorted(profile.slices.items()):
                if slice_profile.status in target_statuses:
                    alerts.append(
                        PoorPerformanceAlert(
                            subject_type=profile.subject_type,
                            subject_id=profile.subject_id,
                            scope=skey,
                            status=slice_profile.status,
                            reasons=list(slice_profile.degradation_reasons),
                            metrics=slice_profile.metrics,
                        )
                    )
        return alerts

    def reload(self) -> None:
        """Reload persisted records and profiles from disk."""
        if self.storage_path is None or not self.storage_path.exists():
            return
        raw: dict[str, Any] = json.loads(self.storage_path.read_text(encoding="utf-8"))
        self._records = {
            key: [TaskOutcomeRecord.model_validate(item) for item in items]
            for key, items in raw.get("records", {}).items()
        }
        self._profiles = {
            key: PerformanceProfile.model_validate(item)
            for key, item in raw.get("profiles", {}).items()
        }

    def _rebuild_profile(
        self,
        subject_type: SubjectType,
        subject_id: str,
        records: list[TaskOutcomeRecord],
        trigger_record_id: str,
        existing: PerformanceProfile | None,
    ) -> PerformanceProfile:
        now = datetime.now(UTC)
        overall_metrics = compute_metrics_summary(records)
        overall_status, overall_reasons = classify_performance(overall_metrics, self.thresholds)

        grouped: dict[str, list[TaskOutcomeRecord]] = {}
        for rec in records:
            grouped.setdefault(rec.slice_key, []).append(rec)

        slices: dict[str, SlicePerformanceProfile] = {}
        for skey, slice_records in grouped.items():
            s_metrics = compute_metrics_summary(slice_records)
            s_status, s_reasons = classify_performance(s_metrics, self.thresholds)
            slices[skey] = SlicePerformanceProfile(
                task_category=slice_records[0].task_category,
                task_difficulty=slice_records[0].task_difficulty,
                metrics=s_metrics,
                status=s_status,
                degradation_reasons=s_reasons,
            )

        history = list(existing.history) if existing is not None else []
        history.append(
            PerformanceHistorySnapshot(
                recorded_at=now,
                trigger_record_id=trigger_record_id,
                sample_count=overall_metrics.sample_count,
                metrics=overall_metrics,
                status=overall_status,
            )
        )
        if len(history) > self.max_history_per_profile:
            history = history[-self.max_history_per_profile :]

        return PerformanceProfile(
            subject_type=subject_type,
            subject_id=subject_id,
            created_at=existing.created_at if existing is not None else now,
            updated_at=now,
            overall_metrics=overall_metrics,
            overall_status=overall_status,
            degradation_reasons=overall_reasons,
            slices=slices,
            history=history,
        )

    def _persist(self) -> None:
        if self.storage_path is None:
            return
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "updated_at": datetime.now(UTC).isoformat(),
            "records": {
                key: [r.model_dump(mode="json") for r in items]
                for key, items in self._records.items()
            },
            "profiles": {
                key: p.model_dump(mode="json") for key, p in self._profiles.items()
            },
        }
        tmp_path = self.storage_path.with_suffix(self.storage_path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_path.replace(self.storage_path)
