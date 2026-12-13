"""Unit tests for FAILURE LAB hypothesis challenge (PR 7.1)."""

import pytest

from packages.failure_lab import (
    AlternativeExplanation,
    EvidenceDirection,
    EvidenceItem,
    HypothesisChallenger,
    HypothesisInput,
)


def _sample_hypothesis() -> HypothesisInput:
    return HypothesisInput(
        hypothesis_id="hyp-1",
        statement="Caching reduces p95 API latency by 40%",
        evidence=(
            EvidenceItem(
                evidence_id="ev-1",
                summary="Benchmark showed p95 dropped from 200ms to 120ms",
                direction=EvidenceDirection.FOR,
                source_id="bench-run-42",
                tags=("latency", "caching"),
                confidence=0.9,
            ),
            EvidenceItem(
                evidence_id="ev-2",
                summary="Cold-cache requests spiked to 350ms under burst load",
                direction=EvidenceDirection.AGAINST,
                source_id="load-test-7",
                tags=("latency",),
                confidence=0.85,
            ),
        ),
        assumptions=("Traffic pattern has high key locality",),
    )


def test_challenge_targets_hypothesis_and_evidence() -> None:
    challenger = HypothesisChallenger()
    report = challenger.challenge(_sample_hypothesis())

    assert report.hypothesis_id == "hyp-1"
    assert "Caching reduces p95 API latency by 40%" in report.hypothesis_statement
    assert report.is_targeted is True
    assert "ev-1" in report.targeted_evidence_ids
    assert len(report.alternative_explanations) >= 1
    assert len(report.assumptions) == 1
    assert report.assumptions[0].statement == "Traffic pattern has high key locality"
    assert len(report.disconfirming_tests) == 1
    assert report.disconfirming_tests[0].target_assumption_id == "hyp-1-asm-1"


def test_challenge_uses_candidate_alternatives_when_provided() -> None:
    challenger = HypothesisChallenger()
    candidate = AlternativeExplanation(
        explanation_id="alt-custom",
        hypothesis="Latency drop was caused by reduced payload size, not caching.",
        plausibility=0.8,
        supporting_evidence_ids=("ev-1",),
        distinguishing_test="Disable cache while keeping payload size fixed.",
    )
    zero_plausibility = AlternativeExplanation(
        explanation_id="alt-zero",
        hypothesis="Irrelevant",
        plausibility=0.0,
    )

    report = challenger.challenge(
        _sample_hypothesis(),
        candidate_alternatives=(candidate, zero_plausibility),
    )

    assert len(report.alternative_explanations) == 1
    assert report.alternative_explanations[0].explanation_id == "alt-custom"


def test_challenge_derives_assumptions_from_evidence_when_none_given() -> None:
    challenger = HypothesisChallenger()
    hyp = HypothesisInput(
        hypothesis_id="hyp-2",
        statement="Index rebuild fixes query timeout",
        evidence=(
            EvidenceItem(
                evidence_id="ev-10",
                summary="Staging query time dropped to 50ms",
                direction=EvidenceDirection.FOR,
                source_id="staging-log",
            ),
        ),
    )

    report = challenger.challenge(hyp)

    assert report.is_targeted is True
    assert len(report.assumptions) == 1
    assert "ev-10" in report.assumptions[0].target_evidence_ids
    assert len(report.disconfirming_tests) == 1
    assert "ev-10" in report.disconfirming_tests[0].target_evidence_ids


def test_challenge_handles_no_evidence_and_rejects_empty_statement() -> None:
    challenger = HypothesisChallenger()
    report = challenger.challenge(
        HypothesisInput(hypothesis_id="hyp-3", statement="Model A outperforms Model B")
    )
    assert report.is_targeted is True
    assert len(report.alternative_explanations) == 1
    assert len(report.disconfirming_tests) == 1

    with pytest.raises(ValueError, match="must not be empty"):
        challenger.challenge(HypothesisInput(hypothesis_id="hyp-bad", statement="   "))
