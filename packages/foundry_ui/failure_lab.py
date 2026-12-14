"""Failure Lab UI backend models and service (PR 19.9)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from packages.failure_lab.counterexample_search import EvidenceDirection
from packages.failure_lab.review_service import ReviewLifecycleState
from packages.failure_lab.review_verdict import ReviewVerdict


class ChallengeSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ChallengeStatus(StrEnum):
    OPEN = "open"
    UNDER_REVIEW = "under_review"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class CounterexampleView(BaseModel):
    counterexample_id: str
    claim_id: str
    summary: str
    direction: EvidenceDirection = EvidenceDirection.AGAINST
    source_ref: str = ""
    confidence_impact: float = Field(default=0.0, ge=0.0, le=1.0)
    verified: bool = False


class IndependentReviewView(BaseModel):
    review_id: str
    target_id: str
    reviewer_id: str
    lifecycle_state: ReviewLifecycleState = ReviewLifecycleState.PENDING
    decision: ReviewVerdict | None = None
    rationale: str = ""
    uncertainty_notes: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    reviewed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ChallengeItem(BaseModel):
    challenge_id: str
    target_id: str
    title: str
    description: str = ""
    severity: ChallengeSeverity = ChallengeSeverity.MEDIUM
    status: ChallengeStatus = ChallengeStatus.OPEN
    counterexamples: list[CounterexampleView] = Field(default_factory=list)
    reviews: list[IndependentReviewView] = Field(default_factory=list)
    uncertainty_caveat: str = "Unverified until independent review and evidence check complete."
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class FailureLabSummary(BaseModel):
    total_challenges: int = 0
    open_challenges: int = 0
    total_counterexamples: int = 0
    approved_count: int = 0
    rejected_count: int = 0
    escalated_count: int = 0
    has_unverified_claims: bool = False


class FailureLabUIService:
    """In-memory UI service for Failure Lab challenges, counterexamples, and review decisions."""

    def __init__(self) -> None:
        self._challenges: dict[str, ChallengeItem] = {}

    def create_challenge(
        self,
        challenge_id: str,
        target_id: str,
        title: str,
        description: str = "",
        severity: ChallengeSeverity = ChallengeSeverity.MEDIUM,
        uncertainty_caveat: str = "Unverified until independent review and evidence check complete.",
    ) -> ChallengeItem:
        if challenge_id in self._challenges:
            raise ValueError(f"Challenge '{challenge_id}' already exists")
        item = ChallengeItem(
            challenge_id=challenge_id,
            target_id=target_id,
            title=title,
            description=description,
            severity=severity,
            uncertainty_caveat=uncertainty_caveat,
        )
        self._challenges[challenge_id] = item
        return item

    def get_challenge(self, challenge_id: str) -> ChallengeItem:
        if challenge_id not in self._challenges:
            raise KeyError(f"Challenge '{challenge_id}' not found")
        return self._challenges[challenge_id]

    def list_challenges(
        self,
        status: ChallengeStatus | None = None,
        severity: ChallengeSeverity | None = None,
    ) -> list[ChallengeItem]:
        items = list(self._challenges.values())
        if status is not None:
            items = [c for c in items if c.status == status]
        if severity is not None:
            items = [c for c in items if c.severity == severity]
        return items

    def add_counterexample(
        self,
        challenge_id: str,
        counterexample_id: str,
        claim_id: str,
        summary: str,
        direction: EvidenceDirection = EvidenceDirection.AGAINST,
        source_ref: str = "",
        confidence_impact: float = 0.5,
        verified: bool = False,
    ) -> CounterexampleView:
        challenge = self.get_challenge(challenge_id)
        ce = CounterexampleView(
            counterexample_id=counterexample_id,
            claim_id=claim_id,
            summary=summary,
            direction=direction,
            source_ref=source_ref,
            confidence_impact=confidence_impact,
            verified=verified,
        )
        challenge.counterexamples.append(ce)
        if challenge.status == ChallengeStatus.OPEN:
            challenge.status = ChallengeStatus.UNDER_REVIEW
        return ce

    def record_review_decision(
        self,
        challenge_id: str,
        review_id: str,
        reviewer_id: str,
        decision: ReviewVerdict,
        rationale: str = "",
        uncertainty_notes: str = "",
        evidence_refs: list[str] | None = None,
    ) -> IndependentReviewView:
        challenge = self.get_challenge(challenge_id)
        review = IndependentReviewView(
            review_id=review_id,
            target_id=challenge.target_id,
            reviewer_id=reviewer_id,
            lifecycle_state=ReviewLifecycleState.COMPLETED,
            decision=decision,
            rationale=rationale,
            uncertainty_notes=uncertainty_notes,
            evidence_refs=evidence_refs or [],
        )
        challenge.reviews.append(review)

        if decision in (
            ReviewVerdict.SUPPORTED,
            ReviewVerdict.SUPPORTED_WITH_LIMITS,
            ReviewVerdict.REJECTED,
        ):
            challenge.status = ChallengeStatus.RESOLVED
        else:
            challenge.status = ChallengeStatus.UNDER_REVIEW
        return review

    def get_summary(self) -> FailureLabSummary:
        challenges = list(self._challenges.values())
        open_count = sum(1 for c in challenges if c.status == ChallengeStatus.OPEN)
        ce_count = sum(len(c.counterexamples) for c in challenges)
        approved = 0
        rejected = 0
        escalated = 0
        has_unverified = False

        for c in challenges:
            if any(not ce.verified for ce in c.counterexamples):
                has_unverified = True
            for r in c.reviews:
                if r.decision in (ReviewVerdict.SUPPORTED, ReviewVerdict.SUPPORTED_WITH_LIMITS):
                    approved += 1
                elif r.decision == ReviewVerdict.REJECTED:
                    rejected += 1
                elif r.decision in (
                    ReviewVerdict.INCONCLUSIVE,
                    ReviewVerdict.REQUIRES_MORE_EVIDENCE,
                ):
                    escalated += 1

        return FailureLabSummary(
            total_challenges=len(challenges),
            open_challenges=open_count,
            total_counterexamples=ce_count,
            approved_count=approved,
            rejected_count=rejected,
            escalated_count=escalated,
            has_unverified_claims=has_unverified,
        )
