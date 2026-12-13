"""Unit tests for FAILURE LAB independent research review (PR 7.3)."""

import pytest

from packages.failure_lab import (
    Citation,
    Claim,
    IndependenceLimitation,
    IndependentResearchReviewer,
    IndependentReviewError,
    OriginalEvidence,
    RawArtifact,
    ReviewerIdentity,
    SourceDocument,
)


def test_review_verifies_claims_from_raw_sources_and_records_path():
    reviewer = ReviewerIdentity(reviewer_id="rev-1")
    claim = Claim(
        claim_id="c-1",
        statement="Caching reduces database latency by 40 percent under read-heavy load",
        citation=Citation(source_id="src-1", locator="p.1", version="v1"),
    )
    raw_source = SourceDocument(
        source_id="src-1",
        version="v1",
        locators={"p.1": "Under read-heavy load, caching reduces database latency by 40 percent."},
    )
    evidence = OriginalEvidence(
        evidence_id="ev-1",
        source_uri="s3://bench/run-1",
        content="Measured database latency drop of 40 percent with caching enabled.",
    )
    artifact = RawArtifact(
        artifact_id="art-1",
        artifact_type="metrics_json",
        payload={"latency_drop_pct": 40},
    )

    report = IndependentResearchReviewer().review(
        reviewer=reviewer,
        producer_id="prod-1",
        claims=[claim],
        raw_sources=[raw_source],
        raw_evidence=[evidence],
        raw_artifacts=[artifact],
        original_synthesis="Caching improves latency.",
        reviewer_model_family="gemini",
        producer_model_family="qwen",
    )

    assert report.overall_status == "verified_from_raw"
    assert report.recorded_inputs["claim_ids"] == ("c-1",)
    assert report.recorded_inputs["raw_source_ids"] == ("src-1",)
    assert report.recorded_inputs["evidence_ids"] == ("ev-1",)
    assert report.recorded_inputs["artifact_ids"] == ("art-1",)
    assert [step.action for step in report.review_path] == [
        "record_raw_inputs",
        "reevaluate_claims_against_raw_evidence",
        "disclose_independence_limitations",
    ]
    assert report.claim_reevaluations[0].raw_evidence_status == "supported"
    assert not report.claim_reevaluations[0].discrepancy_detected
    assert report.independence_limitations == ()


def test_review_detects_contradiction_against_raw_evidence():
    reviewer = ReviewerIdentity(reviewer_id="rev-2")
    claim = Claim(
        claim_id="c-2",
        statement="Batching eliminates memory spikes in worker processes",
        citation=Citation(source_id="src-2", locator="p.2", version="v1"),
    )
    raw_source = SourceDocument(
        source_id="src-2",
        version="v1",
        locators={"p.2": "Batching does not eliminate memory spikes in worker processes."},
    )

    report = IndependentResearchReviewer().review(
        reviewer=reviewer,
        producer_id="prod-1",
        claims=[claim],
        raw_sources=[raw_source],
        original_synthesis="Batching eliminates memory spikes.",
        original_claim_statuses={"c-2": "supported"},
    )

    assert report.overall_status == "discrepancy_found"
    reeval = report.claim_reevaluations[0]
    assert reeval.raw_evidence_status == "contradicted"
    assert reeval.discrepancy_detected is True
    assert reeval.contradicting_source_ids == ("src-2",)


def test_review_discloses_independence_limitations():
    reviewer = ReviewerIdentity(reviewer_id="rev-3")
    claim = Claim(
        claim_id="c-3",
        statement="Retries improve throughput",
        citation=Citation(source_id="src-3", locator="p.1", version="v1"),
    )

    report = IndependentResearchReviewer().review(
        reviewer=reviewer,
        producer_id="prod-1",
        claims=[claim],
        raw_sources=[],
        original_synthesis="Retries improve throughput.",
        reviewer_model_family="qwen",
        producer_model_family="qwen",
        declared_limitations=[
            IndependenceLimitation(
                limitation_type="partial_evidence_access",
                description="Private benchmark logs were redacted.",
                severity="low",
            )
        ],
    )

    limitation_types = {lim.limitation_type for lim in report.independence_limitations}
    assert "synthesis_only_fallback" in limitation_types
    assert "shared_model_family" in limitation_types
    assert "partial_evidence_access" in limitation_types
    assert report.overall_status == "discrepancy_found"


def test_review_rejects_non_independent_reviewer_and_empty_claims():
    reviewer = ReviewerIdentity(reviewer_id="prod-1")
    claim = Claim(
        claim_id="c-1",
        statement="Some claim",
        citation=Citation(source_id="src-1", locator="p.1", version="v1"),
    )

    with pytest.raises(IndependentReviewError):
        IndependentResearchReviewer().review(
            reviewer=reviewer,
            producer_id="prod-1",
            claims=[claim],
        )

    with pytest.raises(IndependentReviewError):
        IndependentResearchReviewer().review(
            reviewer=ReviewerIdentity(reviewer_id="rev-1"),
            producer_id="prod-1",
            claims=[],
        )
