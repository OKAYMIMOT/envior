"""PR 16.6 — Learning verification.

Checks lessons against subsequent evidence and outcomes so lessons can be
confirmed, revised, downgraded, or invalidated with an auditable history.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4

from pydantic import BaseModel, Field


class VerificationAction(str, Enum):
    CONFIRMED = "confirmed"
    REVISED = "revised"
    DOWNGRADED = "downgraded"
    INVALIDATED = "invalidated"


class LessonVerificationStatus(str, Enum):
    VERIFIED = "verified"
    REVISED = "revised"
    DOWNGRADED = "downgraded"
    INVALIDATED = "invalidated"


class EvidenceCheck(BaseModel):
    evidence_id: str = Field(..., min_length=1)
    supports_lesson: bool
    summary: str = Field(..., min_length=1)
    outcome_delta: float | None = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class VerificationRecord(BaseModel):
    verification_id: str = Field(default_factory=lambda: f"ver_{uuid4().hex[:12]}")
    lesson_id: str = Field(..., min_length=1)
    action: VerificationAction
    previous_status: LessonVerificationStatus
    new_status: LessonVerificationStatus
    previous_confidence: float = Field(..., ge=0.0, le=1.0)
    new_confidence: float = Field(..., ge=0.0, le=1.0)
    reason: str = Field(..., min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    revised_summary: str | None = None
    verified_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class VerifiedLesson(BaseModel):
    lesson_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    status: LessonVerificationStatus = LessonVerificationStatus.VERIFIED
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    revision_count: int = Field(default=0, ge=0)
    history: list[VerificationRecord] = Field(default_factory=list)


class LearningVerifier:
    """Evaluates lessons against subsequent evidence and outcomes."""

    def verify_lesson(
        self,
        lesson: VerifiedLesson,
        checks: list[EvidenceCheck],
        revised_summary: str | None = None,
    ) -> VerificationRecord:
        if not checks:
            raise ValueError("At least one EvidenceCheck is required to verify a lesson.")

        supporting = sum(1 for c in checks if c.supports_lesson)
        contradicting = len(checks) - supporting
        previous_status = lesson.status
        previous_confidence = lesson.confidence

        if supporting == 0:
            if contradicting >= 2 or previous_confidence >= 0.5:
                action = VerificationAction.INVALIDATED
                new_status = LessonVerificationStatus.INVALIDATED
                new_confidence = 0.0
                reason = f"Invalidated by {contradicting} contradicting evidence check(s)."
            else:
                action = VerificationAction.DOWNGRADED
                new_status = LessonVerificationStatus.DOWNGRADED
                new_confidence = max(0.0, round(previous_confidence - 0.3, 4))
                reason = f"Downgraded by {contradicting} contradicting evidence check(s)."
        elif contradicting > 0:
            if revised_summary is not None:
                action = VerificationAction.REVISED
                new_status = LessonVerificationStatus.REVISED
                new_confidence = max(0.1, round(previous_confidence - 0.1, 4))
                lesson.summary = revised_summary
                lesson.revision_count += 1
                reason = (
                    f"Revised after mixed evidence ({supporting} supporting, "
                    f"{contradicting} contradicting)."
                )
            else:
                action = VerificationAction.DOWNGRADED
                new_status = LessonVerificationStatus.DOWNGRADED
                new_confidence = max(0.1, round(previous_confidence - 0.2, 4))
                reason = (
                    f"Downgraded after mixed evidence ({supporting} supporting, "
                    f"{contradicting} contradicting)."
                )
        else:
            if revised_summary is not None:
                action = VerificationAction.REVISED
                new_status = LessonVerificationStatus.REVISED
                new_confidence = min(1.0, round(previous_confidence + 0.05, 4))
                lesson.summary = revised_summary
                lesson.revision_count += 1
                reason = f"Revised with {supporting} supporting evidence check(s)."
            else:
                action = VerificationAction.CONFIRMED
                new_status = LessonVerificationStatus.VERIFIED
                new_confidence = min(1.0, round(previous_confidence + 0.1, 4))
                reason = f"Confirmed by {supporting} supporting evidence check(s)."

        lesson.status = new_status
        lesson.confidence = new_confidence

        record = VerificationRecord(
            lesson_id=lesson.lesson_id,
            action=action,
            previous_status=previous_status,
            new_status=new_status,
            previous_confidence=previous_confidence,
            new_confidence=new_confidence,
            reason=reason,
            evidence_ids=[c.evidence_id for c in checks],
            revised_summary=revised_summary if action == VerificationAction.REVISED else None,
        )
        lesson.history.append(record)
        return record
