"""Research learning extraction for verified lessons, source reliability, and failed hypotheses."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class LessonType(str, Enum):
    """Category of extracted research learning."""

    VERIFIED_LESSON = "verified_lesson"
    SOURCE_RELIABILITY = "source_reliability"
    FAILED_HYPOTHESIS = "failed_hypothesis"


class ReviewStatus(str, Enum):
    """Review status of an extracted research lesson."""

    PENDING = "pending"
    VERIFIED = "verified"
    REJECTED = "rejected"


class EvidenceRef(BaseModel):
    """Evidence supporting an extracted research lesson."""

    source_id: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    url: str | None = None
    reliability_score: float | None = Field(default=None, ge=0.0, le=1.0)


class ResearchLesson(BaseModel):
    """Extracted research learning retaining evidence, scope, and review status."""

    lesson_id: str = Field(..., min_length=1)
    lesson_type: LessonType
    title: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    scope: str = Field(..., min_length=1)
    evidence: list[EvidenceRef] = Field(..., min_length=1)
    review_status: ReviewStatus = ReviewStatus.PENDING
    reviewer: str | None = None
    extracted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ResearchLearningExtractor:
    """Extracts and manages research lessons with evidence, scope, and review status."""

    def __init__(self) -> None:
        self._lessons: dict[str, ResearchLesson] = {}

    def _extract(
        self,
        *,
        lesson_id: str,
        lesson_type: LessonType,
        title: str,
        summary: str,
        scope: str,
        evidence: list[EvidenceRef],
        review_status: ReviewStatus,
        reviewer: str | None,
    ) -> ResearchLesson:
        if lesson_id in self._lessons:
            raise ValueError(f"Lesson '{lesson_id}' already exists")
        lesson = ResearchLesson(
            lesson_id=lesson_id,
            lesson_type=lesson_type,
            title=title,
            summary=summary,
            scope=scope,
            evidence=evidence,
            review_status=review_status,
            reviewer=reviewer,
        )
        self._lessons[lesson_id] = lesson
        return lesson

    def extract_verified_lesson(
        self,
        *,
        lesson_id: str,
        title: str,
        summary: str,
        scope: str,
        evidence: list[EvidenceRef],
        review_status: ReviewStatus = ReviewStatus.VERIFIED,
        reviewer: str | None = None,
    ) -> ResearchLesson:
        """Extract a verified research lesson."""
        return self._extract(
            lesson_id=lesson_id,
            lesson_type=LessonType.VERIFIED_LESSON,
            title=title,
            summary=summary,
            scope=scope,
            evidence=evidence,
            review_status=review_status,
            reviewer=reviewer,
        )

    def extract_source_reliability(
        self,
        *,
        lesson_id: str,
        title: str,
        summary: str,
        scope: str,
        evidence: list[EvidenceRef],
        review_status: ReviewStatus = ReviewStatus.VERIFIED,
        reviewer: str | None = None,
    ) -> ResearchLesson:
        """Extract a source reliability finding."""
        return self._extract(
            lesson_id=lesson_id,
            lesson_type=LessonType.SOURCE_RELIABILITY,
            title=title,
            summary=summary,
            scope=scope,
            evidence=evidence,
            review_status=review_status,
            reviewer=reviewer,
        )

    def extract_failed_hypothesis(
        self,
        *,
        lesson_id: str,
        title: str,
        summary: str,
        scope: str,
        evidence: list[EvidenceRef],
        review_status: ReviewStatus = ReviewStatus.VERIFIED,
        reviewer: str | None = None,
    ) -> ResearchLesson:
        """Extract a failed hypothesis record."""
        return self._extract(
            lesson_id=lesson_id,
            lesson_type=LessonType.FAILED_HYPOTHESIS,
            title=title,
            summary=summary,
            scope=scope,
            evidence=evidence,
            review_status=review_status,
            reviewer=reviewer,
        )

    def update_review_status(
        self,
        lesson_id: str,
        review_status: ReviewStatus,
        reviewer: str | None = None,
    ) -> ResearchLesson:
        """Update the review status of an existing lesson."""
        lesson = self._lessons.get(lesson_id)
        if lesson is None:
            raise KeyError(f"Lesson '{lesson_id}' not found")
        updated = lesson.model_copy(
            update={
                "review_status": review_status,
                "reviewer": reviewer if reviewer is not None else lesson.reviewer,
            }
        )
        self._lessons[lesson_id] = updated
        return updated

    def get_lesson(self, lesson_id: str) -> ResearchLesson | None:
        """Retrieve a lesson by ID."""
        return self._lessons.get(lesson_id)

    def list_lessons(
        self,
        *,
        lesson_type: LessonType | None = None,
        review_status: ReviewStatus | None = None,
        scope: str | None = None,
    ) -> list[ResearchLesson]:
        """List lessons filtered by type, review status, or scope."""
        results = list(self._lessons.values())
        if lesson_type is not None:
            results = [item for item in results if item.lesson_type == lesson_type]
        if review_status is not None:
            results = [item for item in results if item.review_status == review_status]
        if scope is not None:
            results = [item for item in results if item.scope == scope]
        return results
