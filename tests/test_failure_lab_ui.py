"""Unit tests for Failure Lab UI (PR 19.9)."""

import pytest

from packages.failure_lab.counterexample_search import EvidenceDirection
from packages.failure_lab.review_service import ReviewLifecycleState
from packages.failure_lab.review_verdict import ReviewVerdict
from packages.foundry_ui.failure_lab import (
    ChallengeSeverity,
    ChallengeStatus,
    FailureLabUIService,
)


def test_create_and_filter_challenges() -> None:
    svc = FailureLabUIService()
    c1 = svc.create_challenge(
        challenge_id="ch-1",
        target_id="hyp-1",
        title="Sample size too small",
        severity=ChallengeSeverity.HIGH,
    )
    svc.create_challenge(
        challenge_id="ch-2",
        target_id="hyp-2",
        title="Missing baseline",
        severity=ChallengeSeverity.LOW,
    )

    assert c1.status == ChallengeStatus.OPEN
    assert len(svc.list_challenges()) == 2
    assert len(svc.list_challenges(severity=ChallengeSeverity.HIGH)) == 1

    with pytest.raises(ValueError, match="already exists"):
        svc.create_challenge("ch-1", "hyp-1", "Duplicate")

    with pytest.raises(KeyError, match="not found"):
        svc.get_challenge("missing")


def test_add_counterexample_and_uncertainty() -> None:
    svc = FailureLabUIService()
    svc.create_challenge("ch-1", "hyp-1", "Falsification check")

    ce = svc.add_counterexample(
        challenge_id="ch-1",
        counterexample_id="ce-1",
        claim_id="cl-1",
        summary="Control group showed same effect",
        direction=EvidenceDirection.AGAINST,
        source_ref="study-2025",
        confidence_impact=0.8,
        verified=False,
    )

    assert ce.direction == EvidenceDirection.AGAINST
    challenge = svc.get_challenge("ch-1")
    assert challenge.status == ChallengeStatus.UNDER_REVIEW
    assert len(challenge.counterexamples) == 1

    summary = svc.get_summary()
    assert summary.total_counterexamples == 1
    assert summary.has_unverified_claims is True


def test_record_review_decisions_and_summary() -> None:
    svc = FailureLabUIService()
    svc.create_challenge("ch-1", "hyp-1", "Challenge 1")
    svc.create_challenge("ch-2", "hyp-2", "Challenge 2")
    svc.create_challenge("ch-3", "hyp-3", "Challenge 3")

    r1 = svc.record_review_decision(
        challenge_id="ch-1",
        review_id="rev-1",
        reviewer_id="reviewer-a",
        decision=ReviewVerdict.SUPPORTED,
        rationale="Counterexample did not hold under replication.",
        evidence_refs=["ev-1"],
    )
    assert r1.lifecycle_state == ReviewLifecycleState.COMPLETED
    assert svc.get_challenge("ch-1").status == ChallengeStatus.RESOLVED

    svc.record_review_decision(
        challenge_id="ch-2",
        review_id="rev-2",
        reviewer_id="reviewer-b",
        decision=ReviewVerdict.REJECTED,
        rationale="Claim falsified by counterexample.",
    )
    assert svc.get_challenge("ch-2").status == ChallengeStatus.RESOLVED

    svc.record_review_decision(
        challenge_id="ch-3",
        review_id="rev-3",
        reviewer_id="reviewer-c",
        decision=ReviewVerdict.INCONCLUSIVE,
        uncertainty_notes="Conflicting evidence requires domain panel.",
    )
    assert svc.get_challenge("ch-3").status == ChallengeStatus.UNDER_REVIEW

    summary = svc.get_summary()
    assert summary.total_challenges == 3
    assert summary.open_challenges == 0
    assert summary.approved_count == 1
    assert summary.rejected_count == 1
    assert summary.escalated_count == 1
