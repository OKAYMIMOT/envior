"""Unit tests for PR IA-18 — Model and Agent Performance Profiles."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.common_models.performance_profiles import (
    L3_VERIFIED_CAPABILITIES,
    PerformanceStatus,
    PerformanceThresholds,
    SubjectType,
    TaskCategory,
    TaskComplexity,
    TaskOutcomeRecord,
)
from workers.intelligence.performance_profiles import (
    PerformanceProfileStore,
    compute_metrics_summary,
)


def _make_record(
    *,
    subject_type: SubjectType = SubjectType.MODEL,
    subject_id: str = "qwen2.5-coder:14b",
    task_id: str = "t-1",
    task_category: TaskCategory = TaskCategory.CODE_GENERATION,
    task_difficulty: TaskComplexity = TaskComplexity.MEDIUM,
    task_success: bool = True,
    quality_score: float = 0.9,
    tool_calls_total: int = 4,
    tool_calls_accurate: int = 4,
    reliable: bool = True,
    latency_ms: float = 1200.0,
    prompt_tokens: int = 500,
    completion_tokens: int = 300,
    cpu_seconds: float = 1.5,
    peak_memory_mb: float = 512.0,
    repair_attempted: bool = False,
    repair_succeeded: bool = False,
    human_corrected: bool = False,
    cost_usd: float = 0.02,
) -> TaskOutcomeRecord:
    return TaskOutcomeRecord(
        subject_type=subject_type,
        subject_id=subject_id,
        task_id=task_id,
        task_category=task_category,
        task_difficulty=task_difficulty,
        task_success=task_success,
        quality_score=quality_score,
        tool_calls_total=tool_calls_total,
        tool_calls_accurate=tool_calls_accurate,
        reliable=reliable,
        latency_ms=latency_ms,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cpu_seconds=cpu_seconds,
        peak_memory_mb=peak_memory_mb,
        repair_attempted=repair_attempted,
        repair_succeeded=repair_succeeded,
        human_corrected=human_corrected,
        cost_usd=cost_usd,
    )


def test_l3_capabilities_reused() -> None:
    assert "instructor-data-models" in L3_VERIFIED_CAPABILITIES
    assert "openai-swarm-data-models" in L3_VERIFIED_CAPABILITIES
    assert "qdrant-client-data-models" in L3_VERIFIED_CAPABILITIES


def test_all_ten_metrics_computed_accurately() -> None:
    records = [
        _make_record(
            task_id="t-1",
            task_success=True,
            quality_score=0.90,
            tool_calls_total=4,
            tool_calls_accurate=4,
            reliable=True,
            latency_ms=1000.0,
            prompt_tokens=400,
            completion_tokens=200,
            cpu_seconds=1.0,
            peak_memory_mb=400.0,
            repair_attempted=True,
            repair_succeeded=True,
            human_corrected=False,
            cost_usd=0.04,
        ),
        _make_record(
            task_id="t-2",
            task_success=False,
            quality_score=0.50,
            tool_calls_total=4,
            tool_calls_accurate=2,
            reliable=False,
            latency_ms=2000.0,
            prompt_tokens=600,
            completion_tokens=400,
            cpu_seconds=3.0,
            peak_memory_mb=800.0,
            repair_attempted=True,
            repair_succeeded=False,
            human_corrected=True,
            cost_usd=0.06,
        ),
    ]

    summary = compute_metrics_summary(records)
    assert summary.sample_count == 2
    assert summary.verified_outcomes == 1
    assert summary.task_success_rate == pytest.approx(0.5)
    assert summary.avg_quality_score == pytest.approx(0.7)
    assert summary.tool_call_accuracy == pytest.approx(0.75)
    assert summary.reliability_rate == pytest.approx(0.5)
    assert summary.avg_latency_ms == pytest.approx(1500.0)
    assert summary.p95_latency_ms == pytest.approx(1950.0)
    assert summary.total_tokens == 1600
    assert summary.avg_tokens == pytest.approx(800.0)
    assert summary.avg_cpu_seconds == pytest.approx(2.0)
    assert summary.avg_peak_memory_mb == pytest.approx(600.0)
    assert summary.repair_attempt_count == 2
    assert summary.repair_success_rate == pytest.approx(0.5)
    assert summary.human_correction_rate == pytest.approx(0.5)
    assert summary.total_cost_usd == pytest.approx(0.10)
    assert summary.cost_per_verified_outcome == pytest.approx(0.10)


def test_cost_per_verified_outcome_is_none_when_no_successes() -> None:
    summary = compute_metrics_summary([_make_record(task_success=False, cost_usd=0.05)])
    assert summary.verified_outcomes == 0
    assert summary.cost_per_verified_outcome is None


def test_slices_separate_by_category_and_difficulty_and_persist(tmp_path: Path) -> None:
    storage = tmp_path / "profiles.json"
    store = PerformanceProfileStore(storage_path=storage)

    store.record_outcomes(
        [
            _make_record(
                subject_type=SubjectType.MODEL,
                subject_id="qwen2.5-coder:14b",
                task_id="t-1",
                task_category=TaskCategory.CODE_GENERATION,
                task_difficulty=TaskComplexity.LOW,
                task_success=True,
                quality_score=0.95,
            ),
            _make_record(
                subject_type=SubjectType.MODEL,
                subject_id="qwen2.5-coder:14b",
                task_id="t-2",
                task_category=TaskCategory.SECURITY_REVIEW,
                task_difficulty=TaskComplexity.HIGH,
                task_success=False,
                quality_score=0.40,
            ),
            _make_record(
                subject_type=SubjectType.AGENT,
                subject_id="pr-builder-agent",
                task_id="t-3",
                task_category=TaskCategory.CODE_GENERATION,
                task_difficulty=TaskComplexity.MEDIUM,
                task_success=True,
                quality_score=0.88,
            ),
        ]
    )

    assert storage.exists()

    # Reload into a brand-new store instance to verify persistence
    reloaded = PerformanceProfileStore(storage_path=storage)
    model_profile = reloaded.get_profile(SubjectType.MODEL, "qwen2.5-coder:14b")
    agent_profile = reloaded.get_profile(SubjectType.AGENT, "pr-builder-agent")

    assert model_profile is not None
    assert agent_profile is not None
    assert "code_generation:low" in model_profile.slices
    assert "security_review:high" in model_profile.slices
    assert model_profile.slices["code_generation:low"].metrics.task_success_rate == 1.0
    assert model_profile.slices["security_review:high"].metrics.task_success_rate == 0.0
    # Historical snapshots retained
    assert len(model_profile.history) == 2
    assert model_profile.history[0].sample_count == 1
    assert model_profile.history[1].sample_count == 2


def test_equivalent_task_comparison_excludes_non_equivalent_subjects() -> None:
    store = PerformanceProfileStore()

    # Model A: evaluated on DEBUGGING:HIGH
    for i in range(3):
        store.record_outcome(
            _make_record(
                subject_id="model-a",
                task_id=f"a-{i}",
                task_category=TaskCategory.DEBUGGING,
                task_difficulty=TaskComplexity.HIGH,
                task_success=True,
                quality_score=0.92,
                cost_usd=0.03,
            )
        )

    # Model B: evaluated on DEBUGGING:HIGH (lower quality)
    for i in range(3):
        store.record_outcome(
            _make_record(
                subject_id="model-b",
                task_id=f"b-{i}",
                task_category=TaskCategory.DEBUGGING,
                task_difficulty=TaskComplexity.HIGH,
                task_success=True,
                quality_score=0.78,
                cost_usd=0.05,
            )
        )

    # Model C: only evaluated on SUMMARIZATION:LOW (NOT equivalent)
    for i in range(3):
        store.record_outcome(
            _make_record(
                subject_id="model-c",
                task_id=f"c-{i}",
                task_category=TaskCategory.SUMMARIZATION,
                task_difficulty=TaskComplexity.LOW,
                task_success=True,
                quality_score=0.99,
            )
        )

    comparison = store.compare_equivalent_tasks(
        subject_type=SubjectType.MODEL,
        task_category=TaskCategory.DEBUGGING,
        task_difficulty=TaskComplexity.HIGH,
        min_samples=3,
    )

    assert comparison.winner_subject_id == "model-a"
    assert [e.subject_id for e in comparison.entries] == ["model-a", "model-b"]
    assert "model-c" in comparison.excluded_subjects


def test_routing_recommendation_and_poor_performance_visibility() -> None:
    store = PerformanceProfileStore(
        thresholds=PerformanceThresholds(min_samples_for_evaluation=3)
    )

    # Poor model: fails 2/3, low quality, high human correction
    for i, success in enumerate([False, False, True]):
        store.record_outcome(
            _make_record(
                subject_id="poor-model",
                task_id=f"p-{i}",
                task_category=TaskCategory.CODE_GENERATION,
                task_difficulty=TaskComplexity.MEDIUM,
                task_success=success,
                quality_score=0.35,
                tool_calls_total=4,
                tool_calls_accurate=1,
                reliable=False,
                human_corrected=True,
                latency_ms=500.0,
                cost_usd=0.01,
            )
        )

    # Healthy model: succeeds 3/3, high quality
    for i in range(3):
        store.record_outcome(
            _make_record(
                subject_id="healthy-model",
                task_id=f"h-{i}",
                task_category=TaskCategory.CODE_GENERATION,
                task_difficulty=TaskComplexity.MEDIUM,
                task_success=True,
                quality_score=0.92,
                latency_ms=900.0,
                cost_usd=0.02,
            )
        )

    # Poor performance is visible
    alerts = store.list_poor_performers()
    assert any(a.subject_id == "poor-model" and a.scope == "overall" for a in alerts)
    assert any(
        a.subject_id == "poor-model" and a.scope == "code_generation:medium"
        for a in alerts
    )
    assert all(a.status == PerformanceStatus.POOR for a in alerts)
    assert all(len(a.reasons) > 0 for a in alerts)

    # Routing avoids poor-model and selects healthy-model
    rec = store.recommend_for_routing(
        subject_type=SubjectType.MODEL,
        task_category=TaskCategory.CODE_GENERATION,
        task_difficulty=TaskComplexity.MEDIUM,
        min_samples=3,
    )
    assert rec.fallback_required is False
    assert rec.recommended_subject_id == "healthy-model"

    # When only poor-model is a candidate, fallback_required is True
    fallback_rec = store.recommend_for_routing(
        subject_type=SubjectType.MODEL,
        task_category=TaskCategory.CODE_GENERATION,
        task_difficulty=TaskComplexity.MEDIUM,
        candidate_ids=["poor-model"],
        min_samples=3,
    )
    assert fallback_rec.fallback_required is True
    assert fallback_rec.recommended_subject_id is None
