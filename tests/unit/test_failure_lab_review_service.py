"""Unit tests for FAILURE LAB Independent Review Service (PR 4.1)."""

import pytest

from packages.failure_lab import (
    EvaluationInstructions,
    EvidenceStore,
    IndependentReviewError,
    IndependentReviewService,
    OriginalEvidence,
    RawArtifact,
    ReviewLifecycleState,
    ReviewerIdentity,
)


def _make_store() -> EvidenceStore:
    store = EvidenceStore()
    store.register_evidence(
        OriginalEvidence(
            evidence_id="ev-1",
            source_uri="s3://bucket/papers/study_a.pdf",
            content="Raw observation: effect size d=0.12 (p=0.41).",
        )
    )
    store.register_artifact(
        RawArtifact(
            artifact_id="art-1",
            artifact_type="experiment_log",
            payload={"accuracy": 0.61, "n": 120},
            checksum="sha256:abc123",
        )
    )
    return store


def test_reviewer_identity_rejects_producer_or_affiliated() -> None:
    store = _make_store()
    service = IndependentReviewService(store)
    instructions = EvaluationInstructions(
        instruction_id="fl-inst-1",
        rubric_steps=("inspect_raw_evidence", "verify_artifacts"),
    )

    same_identity = ReviewerIdentity(reviewer_id="producer-1")
    with pytest.raises(IndependentReviewError, match="cannot be the same as producer"):
        service.create_review(
            submission_id="sub-1",
            producer_id="producer-1",
            reviewer=same_identity,
            instructions=instructions,
        )

    affiliated = ReviewerIdentity(
        reviewer_id="reviewer-1",
        affiliated_producer_ids=("producer-1",),
    )
    with pytest.raises(IndependentReviewError, match="affiliated with producer"):
        service.create_review(
            submission_id="sub-1",
            producer_id="producer-1",
            reviewer=affiliated,
            instructions=instructions,
        )


def test_review_blocks_when_only_producer_summary_is_provided() -> None:
    store = _make_store()
    service = IndependentReviewService(store)
    reviewer = ReviewerIdentity(reviewer_id="fl-reviewer-1")
    instructions = EvaluationInstructions(
        instruction_id="fl-inst-1",
        rubric_steps=("inspect_raw_evidence",),
        require_raw_evidence=True,
    )

    review = service.create_review(
        submission_id="sub-2",
        producer_id="producer-2",
        reviewer=reviewer,
        instructions=instructions,
        producer_summary="Everything passed with 99% accuracy.",
    )
    assert review.state == ReviewLifecycleState.PENDING

    with pytest.raises(IndependentReviewError, match="producer summary alone"):
        service.retrieve_raw_inputs(review.review_id, evidence_ids=[], artifact_ids=[])

    assert service.get_review(review.review_id).state == ReviewLifecycleState.BLOCKED

    with pytest.raises(IndependentReviewError, match="raw evidence or artifacts must be retrieved"):
        service.run_evaluation(review.review_id)


def test_independent_review_retrieves_raw_inputs_and_completes() -> None:
    store = _make_store()
    service = IndependentReviewService(store)
    reviewer = ReviewerIdentity(reviewer_id="fl-reviewer-2")
    instructions = EvaluationInstructions(
        instruction_id="fl-inst-2",
        rubric_steps=("check_raw_data", "cross_check_artifacts"),
        require_raw_evidence=True,
        ignore_producer_framing=True,
    )

    review = service.create_review(
        submission_id="sub-3",
        producer_id="producer-3",
        reviewer=reviewer,
        instructions=instructions,
        producer_summary="Producer claims strong effect.",
    )
    service.retrieve_raw_inputs(
        review.review_id,
        evidence_ids=["ev-1"],
        artifact_ids=["art-1"],
    )
    assert review.state == ReviewLifecycleState.RETRIEVING_EVIDENCE
    assert len(review.retrieved_evidence) == 1
    assert len(review.retrieved_artifacts) == 1

    completed = service.run_evaluation(review.review_id)
    assert completed.state == ReviewLifecycleState.COMPLETED
    assert any("1 original evidence items" in f for f in completed.findings)
    assert any("Producer summary excluded as sole input" in f for f in completed.findings)
