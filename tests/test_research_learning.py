"""Unit tests for PR 16.2 — Research learning extraction."""

import pytest
from pydantic import ValidationError

from packages.network_orchestration.research_learning import (
    EvidenceRef,
    LessonType,
    ResearchLearningExtractor,
    ReviewStatus,
)


def test_extract_verified_lesson_retains_evidence_scope_and_review_status() -> None:
    extractor = ResearchLearningExtractor()
    evidence = [
        EvidenceRef(
            source_id="src-101",
            summary="Benchmark across 50 runs showed 22% lower latency.",
            url="https://example.org/report-101",
            reliability_score=0.92,
        )
    ]

    lesson = extractor.extract_verified_lesson(
        lesson_id="rl-1",
        title="Batching reduces embedding latency",
        summary="Batching 32 texts per call reduces p95 latency by 22%.",
        scope="vector-indexing",
        evidence=evidence,
        review_status=ReviewStatus.VERIFIED,
        reviewer="alice",
    )

    assert lesson.lesson_id == "rl-1"
    assert lesson.lesson_type == LessonType.VERIFIED_LESSON
    assert lesson.scope == "vector-indexing"
    assert lesson.review_status == ReviewStatus.VERIFIED
    assert lesson.reviewer == "alice"
    assert len(lesson.evidence) == 1
    assert lesson.evidence[0].source_id == "src-101"


def test_extract_source_reliability_and_failed_hypothesis() -> None:
    extractor = ResearchLearningExtractor()

    src_lesson = extractor.extract_source_reliability(
        lesson_id="rl-2",
        title="Blog post benchmark lacked warm-up",
        summary="Reported throughput excluded cold-start overhead.",
        scope="llm-serving",
        evidence=[
            EvidenceRef(
                source_id="src-blog-9",
                summary="Re-run with cold start showed 3x higher p99.",
                reliability_score=0.35,
            )
        ],
        review_status=ReviewStatus.PENDING,
    )
    failed = extractor.extract_failed_hypothesis(
        lesson_id="rl-3",
        title="Zero-shot prompt alone cannot enforce strict JSON",
        summary="Schema violations occurred in 14% of responses.",
        scope="structured-output",
        evidence=[
            EvidenceRef(
                source_id="exp-44",
                summary="14/100 responses failed JSON schema validation.",
            )
        ],
    )

    assert src_lesson.lesson_type == LessonType.SOURCE_RELIABILITY
    assert src_lesson.review_status == ReviewStatus.PENDING
    assert failed.lesson_type == LessonType.FAILED_HYPOTHESIS
    assert failed.review_status == ReviewStatus.VERIFIED

    updated = extractor.update_review_status(
        "rl-2", ReviewStatus.REJECTED, reviewer="bob"
    )
    assert updated.review_status == ReviewStatus.REJECTED
    assert updated.reviewer == "bob"

    assert len(extractor.list_lessons(lesson_type=LessonType.FAILED_HYPOTHESIS)) == 1
    assert len(extractor.list_lessons(review_status=ReviewStatus.REJECTED)) == 1
    assert len(extractor.list_lessons(scope="llm-serving")) == 1


def test_requires_evidence_and_unique_lesson_id() -> None:
    extractor = ResearchLearningExtractor()

    with pytest.raises(ValidationError):
        extractor.extract_verified_lesson(
            lesson_id="rl-empty",
            title="Missing evidence",
            summary="Should fail validation.",
            scope="general",
            evidence=[],
        )

    extractor.extract_verified_lesson(
        lesson_id="rl-dup",
        title="First",
        summary="First summary",
        scope="general",
        evidence=[EvidenceRef(source_id="s1", summary="ev1")],
    )
    with pytest.raises(ValueError, match="already exists"):
        extractor.extract_verified_lesson(
            lesson_id="rl-dup",
            title="Second",
            summary="Second summary",
            scope="general",
            evidence=[EvidenceRef(source_id="s2", summary="ev2")],
        )
