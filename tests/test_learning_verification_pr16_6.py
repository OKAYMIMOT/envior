"""Unit tests for PR 16.6 — Learning verification."""

import pytest

from packages.discovery_memory import (
    EvidenceCheck,
    LearningVerifier,
    LessonVerificationStatus,
    VerificationAction,
    VerifiedLesson,
)


def _make_lesson(confidence: float = 0.7) -> VerifiedLesson:
    return VerifiedLesson(
        lesson_id="lesson_001",
        title="Cache invalidation reduces stale reads",
        summary="Invalidating cache on write prevents stale reads.",
        confidence=confidence,
    )


def test_confirm_lesson_with_supporting_evidence() -> None:
    verifier = LearningVerifier()
    lesson = _make_lesson(confidence=0.7)

    record = verifier.verify_lesson(
        lesson,
        [
            EvidenceCheck(
                evidence_id="ev_1",
                supports_lesson=True,
                summary="Zero stale reads in staging",
                outcome_delta=0.15,
            )
        ],
    )

    assert record.action == VerificationAction.CONFIRMED
    assert lesson.status == LessonVerificationStatus.VERIFIED
    assert lesson.confidence == 0.8
    assert len(lesson.history) == 1


def test_revise_lesson_with_mixed_evidence() -> None:
    verifier = LearningVerifier()
    lesson = _make_lesson(confidence=0.7)

    record = verifier.verify_lesson(
        lesson,
        [
            EvidenceCheck(
                evidence_id="ev_1", supports_lesson=True, summary="Worked for single-region"
            ),
            EvidenceCheck(
                evidence_id="ev_2", supports_lesson=False, summary="Multi-region still lagged"
            ),
        ],
        revised_summary="Invalidating cache on write prevents stale reads in single-region setups.",
    )

    assert record.action == VerificationAction.REVISED
    assert lesson.status == LessonVerificationStatus.REVISED
    assert lesson.revision_count == 1
    assert "single-region" in lesson.summary
    assert lesson.confidence == 0.6


def test_downgrade_lesson_with_mixed_evidence_without_revision() -> None:
    verifier = LearningVerifier()
    lesson = _make_lesson(confidence=0.7)

    record = verifier.verify_lesson(
        lesson,
        [
            EvidenceCheck(evidence_id="ev_1", supports_lesson=True, summary="Helped in API"),
            EvidenceCheck(evidence_id="ev_2", supports_lesson=False, summary="Failed in worker"),
        ],
    )

    assert record.action == VerificationAction.DOWNGRADED
    assert lesson.status == LessonVerificationStatus.DOWNGRADED
    assert lesson.confidence == 0.5


def test_invalidate_lesson_with_contradicting_evidence() -> None:
    verifier = LearningVerifier()
    lesson = _make_lesson(confidence=0.7)

    record = verifier.verify_lesson(
        lesson,
        [
            EvidenceCheck(
                evidence_id="ev_1", supports_lesson=False, summary="Stale reads persisted"
            ),
            EvidenceCheck(evidence_id="ev_2", supports_lesson=False, summary="Regression in prod"),
        ],
    )

    assert record.action == VerificationAction.INVALIDATED
    assert lesson.status == LessonVerificationStatus.INVALIDATED
    assert lesson.confidence == 0.0
    assert record.evidence_ids == ["ev_1", "ev_2"]


def test_verify_lesson_requires_at_least_one_check() -> None:
    verifier = LearningVerifier()
    lesson = _make_lesson()

    with pytest.raises(ValueError, match="At least one EvidenceCheck"):
        verifier.verify_lesson(lesson, [])
