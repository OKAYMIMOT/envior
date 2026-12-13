"""Unit tests for PR 4.5 — Workflow opportunity generator."""

from __future__ import annotations

from packages.ghost import (
    FindingEpistemicStatus,
    OverheadAnalysisReport,
    OverheadCategory,
    OverheadFinding,
    generate_workflow_opportunities,
)


def _sample_report() -> OverheadAnalysisReport:
    return OverheadAnalysisReport(
        log_id="log-opp-001",
        total_instances=4,
        observed_facts=[
            OverheadFinding(
                category=OverheadCategory.WAIT_STATE,
                epistemic_status=FindingEpistemicStatus.OBSERVED_FACT,
                state="review",
                instance_ids=["inst-1", "inst-2"],
                event_ids=["ev-1", "ev-2"],
                occurrence_count=2,
                total_waiting_seconds=600.0,
                evidence="Observed 600.0s waiting before 'review'.",
            ),
            OverheadFinding(
                category=OverheadCategory.REWORK,
                epistemic_status=FindingEpistemicStatus.OBSERVED_FACT,
                state="build",
                instance_ids=["inst-1"],
                event_ids=["ev-3", "ev-4"],
                occurrence_count=1,
                total_waiting_seconds=0.0,
                evidence="Step 'build' repeated in inst-1.",
            ),
        ],
        inferred_friction=[
            OverheadFinding(
                category=OverheadCategory.MANUAL_RECONCILIATION,
                epistemic_status=FindingEpistemicStatus.INFERRED_FRICTION,
                state="manual_reconcile",
                instance_ids=["inst-3", "inst-4"],
                event_ids=["ev-5", "ev-6"],
                occurrence_count=3,
                total_waiting_seconds=120.0,
                evidence="Keyword 'manual' matched in state 'manual_reconcile'.",
            ),
        ],
        counts_by_category={
            "wait_state": 1,
            "rework": 1,
            "manual_reconciliation": 1,
        },
    )


def test_generate_opportunities_links_step_evidence_assumptions_outcome() -> None:
    report = _sample_report()
    result = generate_workflow_opportunities(report)

    assert result.log_id == "log-opp-001"
    assert result.total_findings_evaluated == 3
    assert result.skipped_low_occurrence_count == 0
    assert len(result.opportunities) == 3

    for opp in result.opportunities:
        assert opp.workflow_step
        assert len(opp.evidence) >= 1
        assert len(opp.assumptions) >= 1
        assert opp.measurable_outcome.metric_name
        assert opp.measurable_outcome.target_description
        assert opp.testable_hypothesis


def test_generate_opportunities_excludes_inferred_when_disabled() -> None:
    report = _sample_report()
    result = generate_workflow_opportunities(report, include_inferred=False)

    assert result.total_findings_evaluated == 2
    assert len(result.opportunities) == 2
    assert all(
        opp.epistemic_status == FindingEpistemicStatus.OBSERVED_FACT
        for opp in result.opportunities
    )


def test_generate_opportunities_filters_by_min_occurrences() -> None:
    report = _sample_report()
    result = generate_workflow_opportunities(report, min_occurrences=2)

    assert result.total_findings_evaluated == 3
    assert result.skipped_low_occurrence_count == 1
    assert len(result.opportunities) == 2
    steps = {opp.workflow_step for opp in result.opportunities}
    assert steps == {"review", "manual_reconcile"}


def test_generate_opportunities_sorts_by_priority_descending() -> None:
    report = _sample_report()
    result = generate_workflow_opportunities(report)

    scores = [opp.priority_score for opp in result.opportunities]
    assert scores == sorted(scores, reverse=True)
    # manual_reconcile: 3*10 + 120/60 = 32.0
    # review: 2*10 + 600/60 = 30.0
    # build: 1*10 + 0 = 10.0
    assert [opp.workflow_step for opp in result.opportunities] == [
        "manual_reconcile",
        "review",
        "build",
    ]
