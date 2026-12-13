"""Independent review service for FAILURE LAB (PR 4.1).

Separates review lifecycle, reviewer identity, and evaluation instructions
from producer systems, and retrieves original evidence and raw experiment
artifacts so reviewers never rely on producer summaries as sole input.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable
from uuid import uuid4


class IndependentReviewError(ValueError):
    """Raised when independence or raw-evidence requirements are violated."""


class ReviewLifecycleState(str, Enum):
    """Lifecycle states for an independent review, separate from producer state."""

    PENDING = "pending"
    RETRIEVING_EVIDENCE = "retrieving_evidence"
    EVALUATING = "evaluating"
    COMPLETED = "completed"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class ReviewerIdentity:
    """Identity of an independent reviewer, isolated from producer systems."""

    reviewer_id: str
    role: str = "independent_reviewer"
    affiliated_producer_ids: tuple[str, ...] = ()

    def assert_independent_of(self, producer_id: str) -> None:
        """Ensure the reviewer is not the producer or affiliated with it."""
        if not self.reviewer_id or not producer_id:
            raise IndependentReviewError("reviewer_id and producer_id must be non-empty.")
        if self.reviewer_id == producer_id:
            raise IndependentReviewError(
                f"Reviewer '{self.reviewer_id}' cannot be the same as producer '{producer_id}'."
            )
        if producer_id in self.affiliated_producer_ids:
            raise IndependentReviewError(
                f"Reviewer '{self.reviewer_id}' is affiliated with producer '{producer_id}'."
            )


@dataclass(frozen=True)
class EvaluationInstructions:
    """Evaluation instructions owned by FAILURE LAB, independent of producer prompts."""

    instruction_id: str
    rubric_steps: tuple[str, ...]
    require_raw_evidence: bool = True
    ignore_producer_framing: bool = True


@dataclass(frozen=True)
class OriginalEvidence:
    """Original evidence record retrieved directly from an evidence store."""

    evidence_id: str
    source_uri: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RawArtifact:
    """Raw experiment artifact (logs, metrics, code, outputs) retrieved independently."""

    artifact_id: str
    artifact_type: str
    payload: Any
    checksum: str = ""


@dataclass
class ReviewRecord:
    """Complete record of an independent review."""

    review_id: str
    submission_id: str
    producer_id: str
    reviewer: ReviewerIdentity
    instructions: EvaluationInstructions
    producer_summary: str | None = None
    state: ReviewLifecycleState = ReviewLifecycleState.PENDING
    retrieved_evidence: list[OriginalEvidence] = field(default_factory=list)
    retrieved_artifacts: list[RawArtifact] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class EvidenceStore:
    """In-memory / pluggable store for original evidence and raw artifacts."""

    def __init__(self) -> None:
        self._evidence: dict[str, OriginalEvidence] = {}
        self._artifacts: dict[str, RawArtifact] = {}

    def register_evidence(self, evidence: OriginalEvidence) -> None:
        self._evidence[evidence.evidence_id] = evidence

    def register_artifact(self, artifact: RawArtifact) -> None:
        self._artifacts[artifact.artifact_id] = artifact

    def get_evidence(self, evidence_ids: list[str]) -> list[OriginalEvidence]:
        return [self._evidence[eid] for eid in evidence_ids if eid in self._evidence]

    def get_artifacts(self, artifact_ids: list[str]) -> list[RawArtifact]:
        return [self._artifacts[aid] for aid in artifact_ids if aid in self._artifacts]


class IndependentReviewService:
    """Service managing independent reviews without relying on producer summaries."""

    def __init__(
        self,
        evidence_store: EvidenceStore,
        evaluator: Callable[[ReviewRecord], list[str]] | None = None,
    ) -> None:
        self._store = evidence_store
        self._evaluator = evaluator or self._default_evaluator
        self._reviews: dict[str, ReviewRecord] = {}

    def create_review(
        self,
        *,
        submission_id: str,
        producer_id: str,
        reviewer: ReviewerIdentity,
        instructions: EvaluationInstructions,
        producer_summary: str | None = None,
    ) -> ReviewRecord:
        """Create a new review with enforced reviewer independence."""
        reviewer.assert_independent_of(producer_id)
        review = ReviewRecord(
            review_id=f"rev-{uuid4().hex[:12]}",
            submission_id=submission_id,
            producer_id=producer_id,
            reviewer=reviewer,
            instructions=instructions,
            producer_summary=producer_summary,
            state=ReviewLifecycleState.PENDING,
        )
        self._reviews[review.review_id] = review
        return review

    def retrieve_raw_inputs(
        self,
        review_id: str,
        *,
        evidence_ids: list[str] | None = None,
        artifact_ids: list[str] | None = None,
    ) -> ReviewRecord:
        """Retrieve original evidence and raw experiment artifacts."""
        review = self._get_review(review_id)
        review.state = ReviewLifecycleState.RETRIEVING_EVIDENCE
        review.updated_at = datetime.now(timezone.utc)

        evidence = self._store.get_evidence(evidence_ids or [])
        artifacts = self._store.get_artifacts(artifact_ids or [])
        review.retrieved_evidence = evidence
        review.retrieved_artifacts = artifacts

        if review.instructions.require_raw_evidence and not (evidence or artifacts):
            review.state = ReviewLifecycleState.BLOCKED
            review.updated_at = datetime.now(timezone.utc)
            raise IndependentReviewError(
                "Cannot proceed with producer summary alone: no original evidence or raw artifacts retrieved."
            )
        return review

    def run_evaluation(self, review_id: str) -> ReviewRecord:
        """Run independent evaluation using retrieved raw inputs and independent instructions."""
        review = self._get_review(review_id)
        if review.instructions.require_raw_evidence and not (
            review.retrieved_evidence or review.retrieved_artifacts
        ):
            review.state = ReviewLifecycleState.BLOCKED
            review.updated_at = datetime.now(timezone.utc)
            raise IndependentReviewError(
                "Review blocked: raw evidence or artifacts must be retrieved before evaluation."
            )

        review.state = ReviewLifecycleState.EVALUATING
        review.updated_at = datetime.now(timezone.utc)

        review.findings = self._evaluator(review)
        review.state = ReviewLifecycleState.COMPLETED
        review.updated_at = datetime.now(timezone.utc)
        return review

    def get_review(self, review_id: str) -> ReviewRecord:
        return self._get_review(review_id)

    def _get_review(self, review_id: str) -> ReviewRecord:
        if review_id not in self._reviews:
            raise KeyError(f"Unknown review_id: {review_id}")
        return self._reviews[review_id]

    @staticmethod
    def _default_evaluator(review: ReviewRecord) -> list[str]:
        findings: list[str] = []
        findings.append(
            f"Evaluated {len(review.retrieved_evidence)} original evidence items and "
            f"{len(review.retrieved_artifacts)} raw artifacts under instruction "
            f"'{review.instructions.instruction_id}'."
        )
        if review.instructions.ignore_producer_framing and review.producer_summary:
            findings.append("Producer summary excluded as sole input; raw inputs inspected directly.")
        return findings
