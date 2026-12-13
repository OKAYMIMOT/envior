"""Unit tests for controlled pilot evaluation (PR 22.9)."""

from __future__ import annotations

import pytest

from packages.benchmarks.models import BenchmarkCaseResult, BenchmarkRun
from packages.benchmarks.pilot_evaluation import (
    ControlledPilotEvaluator,
    PilotApproval,
    PilotApprovalError,
    PilotOutcome,
    PilotSafeguards,
)


def _make_run(run_id: str, scores: list[tuple[str, float, bool]]) -> BenchmarkRun:
    return BenchmarkRun(
        run_id=run_id,
        suite_id="pilot-suite",
        suite_name="pilot-suite",
        case_results=[
            BenchmarkCaseResult(fixture_id=fid, passed=passed, score=score)
            for fid, score, passed in scores
        ],
    )


def test_pilot_requires_explicit_approval() -> None:
    evaluator = ControlledPilotEvaluator()
    baseline = _make_run("base-1", [("case-1", 0.7, True)])
    pilot = _make_run("pilot-1", [("case-1", 0.9, True)])

    with pytest.raises(PilotApprovalError):
        evaluator.evaluate(
            pilot_id="pilot-001",
            baseline_run=baseline,
            pilot_run=pilot,
            approval=None,
        )

    with pytest.raises(PilotApprovalError):
        evaluator.evaluate(
            pilot_id="pilot-001",
            baseline_run=baseline,
            pilot_run=pilot,
            approval=PilotApproval(approved=False, approved_by="reviewer"),
        )


def test_pilot_passes_with_reproducible_improvement() -> None:
    evaluator = ControlledPilotEvaluator()
    baseline = _make_run("base-2", [("case-1", 0.7, True), ("case-2", 0.8, True)])
    pilot = _make_run("pilot-2", [("case-1", 0.9, True), ("case-2", 0.9, True)])
    approval = PilotApproval(approved=True, approved_by="lead-eng", ticket_id="PILOT-12")

    result = evaluator.evaluate(
        pilot_id="pilot-002",
        baseline_run=baseline,
        pilot_run=pilot,
        approval=approval,
        min_sample_size=2,
        min_improvement=0.1,
        reproducible_seed=123,
    )

    assert result.outcome == PilotOutcome.PASSED
    assert result.release_claim_supported is True
    assert result.score_delta == pytest.approx(0.15)
    assert result.failed_or_inconclusive_cases == []
    assert result.reproducible_seed == 123


def test_failed_cases_remain_visible() -> None:
    evaluator = ControlledPilotEvaluator()
    baseline = _make_run("base-3", [("case-1", 0.8, True), ("case-2", 0.8, True)])
    pilot = _make_run("pilot-3", [("case-1", 0.95, True), ("case-2", 0.4, False)])
    approval = PilotApproval(approved=True, approved_by="lead-eng")

    result = evaluator.evaluate(
        pilot_id="pilot-003",
        baseline_run=baseline,
        pilot_run=pilot,
        approval=approval,
    )

    assert result.outcome == PilotOutcome.FAILED
    assert result.release_claim_supported is False
    assert result.failed_or_inconclusive_cases == ["case-2"]


def test_inconclusive_when_below_min_sample_size() -> None:
    evaluator = ControlledPilotEvaluator()
    baseline = _make_run("base-4", [("case-1", 0.7, True)])
    pilot = _make_run("pilot-4", [("case-1", 0.9, True)])
    approval = PilotApproval(approved=True, approved_by="lead-eng")

    result = evaluator.evaluate(
        pilot_id="pilot-004",
        baseline_run=baseline,
        pilot_run=pilot,
        approval=approval,
        min_sample_size=3,
    )

    assert result.outcome == PilotOutcome.INCONCLUSIVE
    assert result.release_claim_supported is False


def test_safeguards_abort_on_budget_or_duration_breach() -> None:
    evaluator = ControlledPilotEvaluator()
    baseline = _make_run("base-5", [("case-1", 0.7, True)])
    pilot = _make_run("pilot-5", [("case-1", 0.9, True)])
    approval = PilotApproval(approved=True, approved_by="lead-eng")
    safeguards = PilotSafeguards(max_budget_usd=5.0, max_duration_seconds=60)

    result = evaluator.evaluate(
        pilot_id="pilot-005",
        baseline_run=baseline,
        pilot_run=pilot,
        approval=approval,
        safeguards=safeguards,
        cost_usd=7.5,
        duration_seconds=120,
    )

    assert result.outcome == PilotOutcome.ABORTED
    assert result.release_claim_supported is False
    assert len(result.safeguards_triggered) == 2
