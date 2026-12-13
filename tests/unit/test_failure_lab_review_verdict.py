"""Unit tests for PR 4.6: Review verdict and escalation."""

from __future__ import annotations

import pytest

from packages.failure_lab import (
    EscalationReason,
    ReviewVerdict,
    ReviewVerdictEngine,
    VerdictEvidence,
)


def _strong_evidence() -> list[VerdictEvidence]:
    return [
        VerdictEvidence(
            evidence_id="ev-1",
            summary="Independent reproduction matched within tolerance.",
            source_ref="repro://run-1",
            is_strong=True,
        )
    ]


def _weak_evidence() -> list[VerdictEvidence]:
    return [
        VerdictEvidence(
            evidence_id="ev-weak-1",
            summary="Single unverified run with missing baseline.",
            source_ref="repro://run-weak",
            is_strong=False,
        )
    ]


@pytest.mark.parametrize(
    "verdict",
    [
        ReviewVerdict.SUPPORTED,
        ReviewVerdict.SUPPORTED_WITH_LIMITS,
        ReviewVerdict.INCONCLUSIVE,
        ReviewVerdict.REQUIRES_MORE_EVIDENCE,
        ReviewVerdict.REJECTED,
    ],
)
def test_all_five_verdicts_supported_with_strong_evidence(verdict: ReviewVerdict) -> None:
    engine = ReviewVerdictEngine()
    decision = engine.issue_verdict(
        review_id="rev-001",
        proposed_verdict=verdict,
        rationale="Evaluated against independent reproduction and citation audit.",
        evidence=_strong_evidence(),
    )
    assert decision.verdict == verdict
    assert decision.rationale
    assert len(decision.evidence) == 1
    assert decision.escalated is False


def test_requires_rationale_and_evidence() -> None:
    engine = ReviewVerdictEngine()

    with pytest.raises(ValueError, match="rationale"):
        engine.issue_verdict(
            review_id="rev-002",
            proposed_verdict=ReviewVerdict.SUPPORTED,
            rationale="   ",
            evidence=_strong_evidence(),
        )

    with pytest.raises(ValueError, match="evidence"):
        engine.issue_verdict(
            review_id="rev-003",
            proposed_verdict=ReviewVerdict.SUPPORTED,
            rationale="Valid rationale",
            evidence=[],
        )


@pytest.mark.parametrize(
    "proposed",
    [ReviewVerdict.SUPPORTED, ReviewVerdict.SUPPORTED_WITH_LIMITS],
)
def test_weak_findings_cannot_be_promoted_by_producer_status_alone(
    proposed: ReviewVerdict,
) -> None:
    engine = ReviewVerdictEngine()
    decision = engine.issue_verdict(
        review_id="rev-004",
        proposed_verdict=proposed,
        rationale="Producer system marked finding as trusted.",
        evidence=_weak_evidence(),
        producer_system_status="verified_production_system",
        finding_is_weak=True,
    )
    assert decision.verdict == ReviewVerdict.REQUIRES_MORE_EVIDENCE
    assert decision.escalated is True
    assert decision.producer_status_ignored is True
    assert EscalationReason.WEAK_EVIDENCE in decision.escalation_reasons
    assert (
        EscalationReason.PRODUCER_STATUS_OVERRIDE_ATTEMPT
        in decision.escalation_reasons
    )


def test_explicit_escalation_appends_reason_and_note() -> None:
    engine = ReviewVerdictEngine()
    decision = engine.issue_verdict(
        review_id="rev-005",
        proposed_verdict=ReviewVerdict.INCONCLUSIVE,
        rationale="Conflicting outcomes across runs.",
        evidence=_strong_evidence(),
    )
    escalated = engine.escalate(
        decision,
        EscalationReason.CONFLICTING_FINDINGS,
        note="Needs domain expert tie-breaker",
    )
    assert escalated.escalated is True
    assert EscalationReason.CONFLICTING_FINDINGS in escalated.escalation_reasons
    assert "Needs domain expert tie-breaker" in escalated.rationale
