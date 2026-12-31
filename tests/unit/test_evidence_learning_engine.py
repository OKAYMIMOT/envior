"""Unit tests for PR IA-19 — Evidence-Based Learning Engine."""

from __future__ import annotations

import pytest

from packages.common_models.evidence_learning_engine import (
    EvaluationCategory,
    ExecutionOutcome,
    ExecutionPatternRecord,
    ExperimentMetrics,
    ExperimentStatus,
    FailureCategory,
    ImprovementTarget,
)
from workers.intelligence.evidence_learning_engine import EvidenceLearningEngine


def _make_record(
    pattern_id: str,
    outcome: ExecutionOutcome,
    verified: bool = True,
    evidence_refs: list[str] | None = None,
    failure_category: FailureCategory | None = None,
    agent_id: str = "agent-coder-1",
) -> ExecutionPatternRecord:
    return ExecutionPatternRecord(
        pattern_id=pattern_id,
        agent_id=agent_id,
        category=EvaluationCategory.CODING,
        outcome=outcome,
        verified=verified,
        summary=f"Execution {pattern_id}",
        evidence_refs=["ev-1"] if evidence_refs is None else evidence_refs,
        failure_category=failure_category,
    )


def test_records_verified_success_and_diagnosed_failure_and_quarantines_unverified() -> None:
    engine = EvidenceLearningEngine()

    ok_success = engine.record_execution_pattern(
        _make_record("pat-ok-1", ExecutionOutcome.VERIFIED_SUCCESS, verified=True)
    )
    ok_failure = engine.record_execution_pattern(
        _make_record(
            "pat-fail-1",
            ExecutionOutcome.DIAGNOSED_FAILURE,
            verified=True,
            failure_category=FailureCategory.TOOL_MISUSE,
        )
    )
    bad_unverified_flag = engine.record_execution_pattern(
        _make_record("pat-unv-1", ExecutionOutcome.VERIFIED_SUCCESS, verified=False)
    )
    bad_no_evidence = engine.record_execution_pattern(
        _make_record(
            "pat-unv-2",
            ExecutionOutcome.VERIFIED_SUCCESS,
            verified=True,
            evidence_refs=[],
        )
    )
    bad_outcome = engine.record_execution_pattern(
        _make_record("pat-unv-3", ExecutionOutcome.UNVERIFIED, verified=True)
    )

    assert ok_success is True
    assert ok_failure is True
    assert bad_unverified_flag is False
    assert bad_no_evidence is False
    assert bad_outcome is False

    assert len(engine.get_trusted_patterns(ExecutionOutcome.VERIFIED_SUCCESS)) == 1
    assert len(engine.get_trusted_patterns(ExecutionOutcome.DIAGNOSED_FAILURE)) == 1
    assert len(engine.get_trusted_patterns(ExecutionOutcome.UNVERIFIED)) == 0
    assert len(engine.get_quarantined_patterns()) == 3


def test_identifies_recurring_failures_and_suggests_all_four_targets() -> None:
    engine = EvidenceLearningEngine()
    engine.record_execution_pattern(
        _make_record("succ-1", ExecutionOutcome.VERIFIED_SUCCESS, verified=True)
    )

    categories = [
        FailureCategory.PROMPT_AMBIGUITY,
        FailureCategory.CONTEXT_GAP,
        FailureCategory.TOOL_MISUSE,
        FailureCategory.ROUTING_MISMATCH,
    ]
    for idx, cat in enumerate(categories):
        engine.record_execution_pattern(
            _make_record(
                f"fail-{idx}-a",
                ExecutionOutcome.DIAGNOSED_FAILURE,
                failure_category=cat,
                agent_id="agent-a",
            )
        )
        engine.record_execution_pattern(
            _make_record(
                f"fail-{idx}-b",
                ExecutionOutcome.DIAGNOSED_FAILURE,
                failure_category=cat,
                agent_id="agent-b",
            )
        )

    recurring = engine.identify_recurring_failures(min_occurrences=2)
    assert len(recurring) == 4
    assert all(r.occurrences == 2 for r in recurring)

    suggestions = engine.suggest_improvements(min_occurrences=2)
    targets = {s.target for s in suggestions}
    assert targets == {
        ImprovementTarget.PROMPT,
        ImprovementTarget.CONTEXT,
        ImprovementTarget.TOOL,
        ImprovementTarget.ROUTING,
    }
    for s in suggestions:
        assert s.requires_evaluation is True
        assert len(s.source_pattern_ids) == 2


def test_experiment_requires_evaluation_and_never_silently_rewrites_production() -> None:
    baseline_cfg = {"prompt_version": "v1", "strict_schema": False}
    candidate_cfg = {"prompt_version": "v2", "strict_schema": True}
    engine = EvidenceLearningEngine(initial_configs={ImprovementTarget.PROMPT: baseline_cfg})

    for i in range(2):
        engine.record_execution_pattern(
            _make_record(
                f"fail-prompt-{i}",
                ExecutionOutcome.DIAGNOSED_FAILURE,
                failure_category=FailureCategory.PROMPT_AMBIGUITY,
            )
        )
    suggestion = engine.suggest_improvements(min_occurrences=2)[0]

    exp = engine.create_experiment(
        suggestion_id=suggestion.suggestion_id,
        baseline_config=baseline_cfg,
        candidate_config=candidate_cfg,
        baseline_metrics=ExperimentMetrics(
            pass_rate=0.75, avg_score=0.72, error_rate=0.10, latency_ms=500.0
        ),
    )

    # Production config must remain untouched before evaluation & promotion.
    assert engine.get_active_config(ImprovementTarget.PROMPT) == baseline_cfg
    with pytest.raises(ValueError, match="independently evaluated"):
        engine.promote_experiment(exp.experiment_id)


def test_promotes_measurable_improvement_and_supports_rollback() -> None:
    baseline_cfg = {"context_window": "compact"}
    candidate_cfg = {"context_window": "enriched_with_verified_examples"}
    engine = EvidenceLearningEngine(initial_configs={ImprovementTarget.CONTEXT: baseline_cfg})

    for i in range(2):
        engine.record_execution_pattern(
            _make_record(
                f"fail-ctx-{i}",
                ExecutionOutcome.DIAGNOSED_FAILURE,
                failure_category=FailureCategory.CONTEXT_GAP,
            )
        )
    suggestion = engine.suggest_improvements(min_occurrences=2)[0]

    exp = engine.create_experiment(
        suggestion_id=suggestion.suggestion_id,
        baseline_config=baseline_cfg,
        candidate_config=candidate_cfg,
        baseline_metrics=ExperimentMetrics(
            pass_rate=0.70, avg_score=0.70, error_rate=0.15, latency_ms=400.0
        ),
    )
    engine.evaluate_experiment(
        exp.experiment_id,
        candidate_metrics=ExperimentMetrics(
            pass_rate=0.84, avg_score=0.83, error_rate=0.05, latency_ms=420.0
        ),
        evaluated_by="ia-17-evaluator",
    )

    decision = engine.promote_experiment(exp.experiment_id)
    assert decision.promoted is True
    assert decision.status == ExperimentStatus.PROMOTED
    assert decision.pass_rate_delta == pytest.approx(0.14)
    assert engine.get_active_config(ImprovementTarget.CONTEXT) == candidate_cfg

    # Production regression check detects drop after promotion.
    prod_reg = engine.detect_production_regression(
        ImprovementTarget.CONTEXT,
        ExperimentMetrics(pass_rate=0.60, avg_score=0.62, error_rate=0.25, latency_ms=450.0),
    )
    assert prod_reg is not None
    assert prod_reg.detected is True

    # Rollback restores exact baseline snapshot and records audit trail.
    rb = engine.rollback_experiment(exp.experiment_id, reason="Production regression detected")
    assert rb.rolled_back is True
    assert rb.status == ExperimentStatus.ROLLED_BACK
    assert engine.get_active_config(ImprovementTarget.CONTEXT) == baseline_cfg
    actions = [entry.action for entry in engine.get_experiment(exp.experiment_id).audit_trail]
    assert actions == [
        "experiment_created",
        "experiment_evaluated",
        "experiment_promoted",
        "experiment_rolled_back",
    ]


def test_rejects_regression_and_insignificant_gain() -> None:
    baseline_cfg = {"route": "qwen-default"}
    candidate_cfg = {"route": "qwen-alt"}
    engine = EvidenceLearningEngine(initial_configs={ImprovementTarget.ROUTING: baseline_cfg})

    for i in range(2):
        engine.record_execution_pattern(
            _make_record(
                f"fail-route-{i}",
                ExecutionOutcome.DIAGNOSED_FAILURE,
                failure_category=FailureCategory.ROUTING_MISMATCH,
            )
        )
    suggestion = engine.suggest_improvements(min_occurrences=2)[0]

    # Case 1: regression in pass_rate & latency
    exp_reg = engine.create_experiment(
        suggestion_id=suggestion.suggestion_id,
        baseline_config=baseline_cfg,
        candidate_config=candidate_cfg,
        baseline_metrics=ExperimentMetrics(
            pass_rate=0.80, avg_score=0.80, error_rate=0.05, latency_ms=300.0
        ),
    )
    engine.evaluate_experiment(
        exp_reg.experiment_id,
        candidate_metrics=ExperimentMetrics(
            pass_rate=0.72, avg_score=0.75, error_rate=0.10, latency_ms=450.0
        ),
    )
    dec_reg = engine.promote_experiment(exp_reg.experiment_id)
    assert dec_reg.promoted is False
    assert dec_reg.status == ExperimentStatus.REJECTED
    assert "regression" in dec_reg.reason.lower()
    assert engine.get_active_config(ImprovementTarget.ROUTING) == baseline_cfg

    # Case 2: gain below min_improvement threshold (0.02)
    exp_small = engine.create_experiment(
        suggestion_id=suggestion.suggestion_id,
        baseline_config=baseline_cfg,
        candidate_config=candidate_cfg,
        baseline_metrics=ExperimentMetrics(
            pass_rate=0.80, avg_score=0.80, error_rate=0.05, latency_ms=300.0
        ),
        min_improvement=0.05,
    )
    engine.evaluate_experiment(
        exp_small.experiment_id,
        candidate_metrics=ExperimentMetrics(
            pass_rate=0.81, avg_score=0.81, error_rate=0.05, latency_ms=300.0
        ),
    )
    dec_small = engine.promote_experiment(exp_small.experiment_id)
    assert dec_small.promoted is False
    assert dec_small.status == ExperimentStatus.REJECTED
    assert "below threshold" in dec_small.reason.lower()


def test_reuses_l3_verified_envior_capabilities() -> None:
    engine = EvidenceLearningEngine()
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(engine.reused_capabilities.keys()))
