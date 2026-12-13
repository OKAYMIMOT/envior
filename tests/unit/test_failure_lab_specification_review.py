"""Unit tests for independent specification review (PR 10.7)."""

import pytest

from packages.failure_lab.research_review import IndependenceLimitation
from packages.failure_lab.review_service import IndependentReviewError, ReviewerIdentity
from packages.failure_lab.specification_review import (
    IndependentSpecificationReviewer,
    SpecificationArtifact,
    SpecificationRequirement,
)


def _independent_reviewer() -> ReviewerIdentity:
    return ReviewerIdentity(
        reviewer_id="rev-spec-01",
        role="spec_reviewer",
    )


def test_specification_review_approved() -> None:
    reviewer = IndependentSpecificationReviewer()
    reqs = [
        SpecificationRequirement(
            requirement_id="REQ-1",
            title="Tenant isolation",
            description="Every API request must enforce tenant isolation via JWT claims.",
            acceptance_criteria=("JWT claims validated on every route",),
        )
    ]
    artifacts = [
        SpecificationArtifact(
            artifact_id="ART-1",
            artifact_type="api_contract",
            content=(
                "API request handler enforces tenant isolation and validates "
                "JWT claims on every route."
            ),
            provenance_ref="commit:abc123",
        )
    ]

    report = reviewer.review(
        spec_id="SPEC-100",
        reviewer=_independent_reviewer(),
        producer_id="author-01",
        requirements=reqs,
        artifacts=artifacts,
    )

    assert report.overall_status == "approved"
    assert report.spec_id == "SPEC-100"
    assert len(report.requirement_checks) == 1
    assert report.requirement_checks[0].status == "satisfied"
    assert report.requirement_checks[0].matched_artifact_ids == ("ART-1",)
    assert len(report.review_path) == 4
    assert report.recorded_inputs["requirements"] == ("REQ-1",)
    assert report.recorded_inputs["artifacts"] == ("ART-1",)


def test_specification_review_partial_needs_revision() -> None:
    reviewer = IndependentSpecificationReviewer()
    reqs = [
        SpecificationRequirement(
            requirement_id="REQ-2",
            title="Rate limiting",
            description="Control plane endpoints must enforce per-tenant rate limiting.",
            acceptance_criteria=("Return HTTP 429 with Retry-After header",),
        )
    ]
    artifacts = [
        SpecificationArtifact(
            artifact_id="ART-2",
            artifact_type="architecture",
            content="Control plane endpoints enforce per-tenant rate limiting.",
        )
    ]

    report = reviewer.review(
        spec_id="SPEC-101",
        reviewer=_independent_reviewer(),
        producer_id="author-01",
        requirements=reqs,
        artifacts=artifacts,
    )

    assert report.overall_status == "needs_revision"
    assert report.requirement_checks[0].status == "partial"
    assert len(report.requirement_checks[0].gaps) == 1


def test_specification_review_conflicting_rejected() -> None:
    reviewer = IndependentSpecificationReviewer()
    reqs = [
        SpecificationRequirement(
            requirement_id="REQ-3",
            title="Audit logging",
            description="Audit logging must be enabled for all mutations.",
        )
    ]
    artifacts = [
        SpecificationArtifact(
            artifact_id="ART-3",
            artifact_type="architecture",
            content="Audit logging is not enabled for mutations.",
        )
    ]

    report = reviewer.review(
        spec_id="SPEC-102",
        reviewer=_independent_reviewer(),
        producer_id="author-01",
        requirements=reqs,
        artifacts=artifacts,
    )

    assert report.overall_status == "rejected"
    assert report.requirement_checks[0].status == "conflicting"


def test_specification_review_missing_artifacts_discloses_limitation() -> None:
    reviewer = IndependentSpecificationReviewer()
    reqs = [
        SpecificationRequirement(
            requirement_id="REQ-4",
            title="Optional metrics",
            description="Export prometheus metrics.",
            priority="should",
        )
    ]

    report = reviewer.review(
        spec_id="SPEC-103",
        reviewer=_independent_reviewer(),
        producer_id="author-01",
        requirements=reqs,
        artifacts=(),
        declared_limitations=[
            IndependenceLimitation(
                limitation_type="scope",
                description="Review limited to requirement text.",
                severity="low",
            )
        ],
    )

    assert report.overall_status == "needs_revision"
    assert report.requirement_checks[0].status == "missing"
    assert any(
        lim.limitation_type == "missing_artifacts" for lim in report.independence_limitations
    )
    assert any(lim.limitation_type == "scope" for lim in report.independence_limitations)


def test_specification_review_rejects_non_independent_reviewer() -> None:
    reviewer = IndependentSpecificationReviewer()
    reqs = [
        SpecificationRequirement(
            requirement_id="REQ-5",
            title="Health check",
            description="Expose /health endpoint.",
        )
    ]

    with pytest.raises(IndependentReviewError):
        reviewer.review(
            spec_id="SPEC-104",
            reviewer=ReviewerIdentity(
                reviewer_id="author-01",
                role="author",
            ),
            producer_id="author-01",
            requirements=reqs,
        )

    with pytest.raises(IndependentReviewError):
        reviewer.review(
            spec_id="SPEC-104",
            reviewer=ReviewerIdentity(
                reviewer_id="",
                role="reviewer",
            ),
            producer_id="author-01",
            requirements=reqs,
        )
