"""PR 7.6 — Domain expert and community review workflow.

Provides a consent-based feedback and correction workflow with documented
provenance, consent verification, and representativeness assessment.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Optional
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.humanity_atlas.governance import (
    ConsentRecord,
    GovernanceViolationError,
)
from packages.humanity_atlas.taxonomy import DomainReviewStatus


class ReviewerRole(StrEnum):
    """Role of the person or group submitting feedback."""

    DOMAIN_EXPERT = "domain_expert"
    COMMUNITY_MEMBER = "community_member"
    PRACTITIONER = "practitioner"
    RESEARCHER = "researcher"


class FeedbackTargetType(StrEnum):
    """Artifact type that feedback or correction targets."""

    COVERAGE_GAP = "coverage_gap"
    SUPPLY_DEMAND_HYPOTHESIS = "supply_demand_hypothesis"
    TAXONOMY_ENTRY = "taxonomy_entry"
    RESOURCE_RECORD = "resource_record"


class FeedbackAction(StrEnum):
    """Type of feedback or correction being submitted."""

    CONFIRM = "confirm"
    CORRECT = "correct"
    DISPUTE = "dispute"
    FLAG_MISSING = "flag_missing"
    ADD_CONTEXT = "add_context"


class FeedbackProvenance(BaseModel):
    """Documented provenance for a domain expert or community feedback entry."""

    reviewer_id: str = Field(..., min_length=1)
    role: ReviewerRole
    organization: Optional[str] = None
    expertise_domain: Optional[str] = None
    geographic_region: str = Field(..., min_length=1)
    submitted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source_channel: str = Field(default="direct_review", min_length=1)


class CommunityFeedbackEntry(BaseModel):
    """A consent-verified feedback or correction submission."""

    feedback_id: str = Field(default_factory=lambda: f"fb-{uuid4().hex[:12]}")
    target_id: str = Field(..., min_length=1)
    target_type: FeedbackTargetType
    action: FeedbackAction
    summary: str = Field(..., min_length=1)
    proposed_correction: Optional[str] = None
    evidence_notes: Optional[str] = None
    provenance: FeedbackProvenance
    consent: ConsentRecord
    status: DomainReviewStatus = DomainReviewStatus.UNDER_REVIEW
    resolution_note: Optional[str] = None


class RepresentativenessAssessment(BaseModel):
    """Summary of feedback representativeness across roles and regions."""

    target_id: Optional[str] = None
    sample_size: int = Field(..., ge=0)
    regions_covered: list[str] = Field(default_factory=list)
    roles_represented: list[ReviewerRole] = Field(default_factory=list)
    known_gaps: list[str] = Field(default_factory=list)
    bias_notes: list[str] = Field(default_factory=list)
    is_representative: bool = False


class FeedbackReviewWorkflow:
    """Manages consent-based domain expert and community feedback."""

    def __init__(self) -> None:
        self._entries: dict[str, CommunityFeedbackEntry] = {}

    def submit_feedback(self, entry: CommunityFeedbackEntry) -> CommunityFeedbackEntry:
        """Validate consent and provenance, then store the feedback entry."""
        if entry.consent.revoked:
            raise GovernanceViolationError(
                f"Feedback '{entry.feedback_id}' rejected: consent has been revoked."
            )
        if (
            entry.consent.expires_at is not None
            and entry.consent.expires_at <= datetime.now(timezone.utc)
        ):
            raise GovernanceViolationError(
                f"Feedback '{entry.feedback_id}' rejected: consent has expired."
            )
        self._entries[entry.feedback_id] = entry
        return entry

    def review_feedback(
        self,
        feedback_id: str,
        new_status: DomainReviewStatus,
        resolution_note: Optional[str] = None,
    ) -> CommunityFeedbackEntry:
        """Update the review status of an existing feedback entry."""
        if feedback_id not in self._entries:
            raise KeyError(f"Feedback entry '{feedback_id}' not found.")
        entry = self._entries[feedback_id]
        updated = entry.model_copy(
            update={
                "status": new_status,
                "resolution_note": resolution_note,
            }
        )
        self._entries[feedback_id] = updated
        return updated

    def list_feedback(
        self,
        target_id: Optional[str] = None,
        status: Optional[DomainReviewStatus] = None,
    ) -> list[CommunityFeedbackEntry]:
        """List feedback entries, optionally filtered by target_id and status."""
        results = list(self._entries.values())
        if target_id is not None:
            results = [e for e in results if e.target_id == target_id]
        if status is not None:
            results = [e for e in results if e.status == status]
        return results

    def assess_representativeness(
        self, target_id: Optional[str] = None
    ) -> RepresentativenessAssessment:
        """Document representativeness and known gaps for collected feedback."""
        entries = self.list_feedback(target_id=target_id)
        regions = sorted({e.provenance.geographic_region for e in entries})
        roles = sorted(
            {e.provenance.role for e in entries},
            key=lambda r: r.value,
        )

        known_gaps: list[str] = []
        bias_notes: list[str] = []

        if not entries:
            known_gaps.append("No feedback entries recorded.")
            return RepresentativenessAssessment(
                target_id=target_id,
                sample_size=0,
                regions_covered=[],
                roles_represented=[],
                known_gaps=known_gaps,
                bias_notes=["Cannot assess representativeness without feedback."],
                is_representative=False,
            )

        if ReviewerRole.COMMUNITY_MEMBER not in roles:
            known_gaps.append("Missing community_member perspective.")
        if ReviewerRole.DOMAIN_EXPERT not in roles:
            known_gaps.append("Missing domain_expert perspective.")
        if len(regions) < 2:
            bias_notes.append(
                "Feedback is concentrated in a single geographic region; cross-region validation is missing."
            )

        is_representative = (
            len(entries) >= 2
            and ReviewerRole.COMMUNITY_MEMBER in roles
            and ReviewerRole.DOMAIN_EXPERT in roles
        )

        return RepresentativenessAssessment(
            target_id=target_id,
            sample_size=len(entries),
            regions_covered=regions,
            roles_represented=roles,
            known_gaps=known_gaps,
            bias_notes=bias_notes,
            is_representative=is_representative,
        )
