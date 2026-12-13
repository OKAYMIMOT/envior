"""Unit tests for PR 7.6 — Domain expert and community review."""

from datetime import datetime, timezone

import pytest

from packages.humanity_atlas.governance import (
    ConsentRecord,
    ConsentScope,
    GovernanceViolationError,
)
from packages.humanity_atlas.review import (
    CommunityFeedbackEntry,
    FeedbackAction,
    FeedbackProvenance,
    FeedbackReviewWorkflow,
    FeedbackTargetType,
    ReviewerRole,
)
from packages.humanity_atlas.taxonomy import DomainReviewStatus


def _make_consent(revoked: bool = False, expired: bool = False) -> ConsentRecord:
    expires_at = datetime(2020, 1, 1, tzinfo=timezone.utc) if expired else None
    return ConsentRecord(
        consent_id="consent-1",
        scope=ConsentScope.COMMUNITY_REVIEW,
        granted_by="reviewer-1",
        granted_at=datetime.now(timezone.utc),
        expires_at=expires_at,
        revoked=revoked,
    )


def _make_entry(
    *,
    feedback_id: str = "fb-1",
    target_id: str = "gap-north-1",
    role: ReviewerRole = ReviewerRole.DOMAIN_EXPERT,
    region: str = "north-county",
    revoked: bool = False,
    expired: bool = False,
) -> CommunityFeedbackEntry:
    return CommunityFeedbackEntry(
        feedback_id=feedback_id,
        target_id=target_id,
        target_type=FeedbackTargetType.COVERAGE_GAP,
        action=FeedbackAction.CORRECT,
        summary="Clinic operates only 2 days/week, not 5 days/week.",
        proposed_correction="Update weekly_operating_days from 5 to 2.",
        evidence_notes="Verified with local clinic schedule.",
        provenance=FeedbackProvenance(
            reviewer_id=f"rev-{role.value}",
            role=role,
            organization="County Health Coalition",
            expertise_domain="public_health",
            geographic_region=region,
        ),
        consent=_make_consent(revoked=revoked, expired=expired),
    )


def test_submit_feedback_requires_active_consent() -> None:
    workflow = FeedbackReviewWorkflow()

    expired = _make_entry(feedback_id="fb-expired", expired=True)
    with pytest.raises(GovernanceViolationError, match="expired"):
        workflow.submit_feedback(expired)

    revoked = _make_entry(feedback_id="fb-revoked", revoked=True)
    with pytest.raises(GovernanceViolationError, match="revoked"):
        workflow.submit_feedback(revoked)


def test_feedback_correction_and_review_workflow() -> None:
    workflow = FeedbackReviewWorkflow()
    entry = _make_entry()

    saved = workflow.submit_feedback(entry)
    assert saved.status == DomainReviewStatus.UNDER_REVIEW
    assert saved.provenance.role == ReviewerRole.DOMAIN_EXPERT
    assert saved.consent.revoked is False

    approved = workflow.review_feedback(
        saved.feedback_id,
        DomainReviewStatus.VALIDATED,
        resolution_note="Confirmed with county directory.",
    )
    assert approved.status == DomainReviewStatus.VALIDATED
    assert approved.resolution_note == "Confirmed with county directory."

    filtered = workflow.list_feedback(
        target_id="gap-north-1",
        status=DomainReviewStatus.VALIDATED,
    )
    assert len(filtered) == 1
    assert filtered[0].feedback_id == "fb-1"


def test_representativeness_assessment_documents_gaps_and_coverage() -> None:
    workflow = FeedbackReviewWorkflow()

    empty_assessment = workflow.assess_representativeness(target_id="gap-north-1")
    assert empty_assessment.sample_size == 0
    assert empty_assessment.is_representative is False
    assert "No feedback entries recorded." in empty_assessment.known_gaps

    # Single domain expert in one region -> missing community_member & single region bias
    workflow.submit_feedback(
        _make_entry(
            feedback_id="fb-expert",
            role=ReviewerRole.DOMAIN_EXPERT,
            region="north-county",
        )
    )
    partial = workflow.assess_representativeness(target_id="gap-north-1")
    assert partial.sample_size == 1
    assert partial.is_representative is False
    assert "Missing community_member perspective." in partial.known_gaps
    assert len(partial.bias_notes) == 1

    # Add community member from a second region -> representative
    workflow.submit_feedback(
        _make_entry(
            feedback_id="fb-community",
            role=ReviewerRole.COMMUNITY_MEMBER,
            region="south-county",
        )
    )
    full = workflow.assess_representativeness(target_id="gap-north-1")
    assert full.sample_size == 2
    assert full.is_representative is True
    assert full.known_gaps == []
    assert full.bias_notes == []
    assert full.regions_covered == ["north-county", "south-county"]
    assert full.roles_represented == [
        ReviewerRole.COMMUNITY_MEMBER,
        ReviewerRole.DOMAIN_EXPERT,
    ]
