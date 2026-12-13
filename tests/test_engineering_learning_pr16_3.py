"""Unit tests for PR 16.3 — Engineering learning extraction."""

from __future__ import annotations

import pytest

from packages.discovery_memory import (
    CodeRevisionLink,
    EngineeringLearningExtractor,
    EngineeringLessonKind,
    MemoryEntryKind,
    PromotionStatus,
    TestEvidenceLink,
)


def _sample_revision() -> CodeRevisionLink:
    return CodeRevisionLink(
        repo="envior/core",
        commit_sha="abc1234def",
        branch="main",
        file_paths=["workers/intelligence/compatibility.py"],
    )


def _sample_evidence(*, passed: bool = True) -> TestEvidenceLink:
    return TestEvidenceLink(
        evidence_id="ev-test-001",
        suite_name="pytest-compatibility",
        passed=passed,
        total_tests=12,
        failed_tests=0 if passed else 2,
    )


def test_extract_compatibility_outcome() -> None:
    extractor = EngineeringLearningExtractor()
    lesson = extractor.extract_from_compatibility_outcome(
        component_a="instructor-data-models",
        component_b="qdrant-client-data-models",
        compatible=True,
        summary="Pydantic v2 models serialize cleanly into Qdrant payload dicts.",
        code_revisions=[_sample_revision()],
        test_evidence=[_sample_evidence(passed=True)],
    )

    assert lesson.kind == EngineeringLessonKind.COMPATIBILITY_OUTCOME
    assert lesson.reusable is True
    assert len(lesson.code_revisions) == 1
    assert lesson.code_revisions[0].commit_sha == "abc1234def"
    assert len(lesson.test_evidence) == 1
    assert lesson.test_evidence[0].evidence_id == "ev-test-001"
    assert "compatible" in lesson.tags


def test_extract_defect_and_repair_result() -> None:
    extractor = EngineeringLearningExtractor()
    defect = extractor.extract_from_defect(
        component="stripe-python-api-subsystem",
        title="Missing idempotency key on retry",
        root_cause="Retry loop did not forward idempotency_key header.",
        code_revisions=[_sample_revision()],
        test_evidence=[_sample_evidence(passed=False)],
    )
    assert defect.kind == EngineeringLessonKind.DEFECT
    assert defect.test_evidence[0].passed is False

    failed_repair = extractor.extract_from_repair_result(
        component="stripe-python-api-subsystem",
        title="Attempted header injection in middleware",
        repair_summary="Middleware ran after request signing, causing signature mismatch.",
        repaired=False,
        code_revisions=[_sample_revision()],
        test_evidence=[_sample_evidence(passed=False)],
    )
    assert failed_repair.kind == EngineeringLessonKind.REPAIR_RESULT
    assert failed_repair.reusable is False
    assert "repair_failed" in failed_repair.tags


def test_extract_batch_requires_revision_and_evidence() -> None:
    extractor = EngineeringLearningExtractor()
    with pytest.raises(ValueError, match="code_revision"):
        extractor.extract_batch(
            [
                {
                    "kind": "defect",
                    "component": "comp-a",
                    "title": "Bug",
                    "summary": "Root cause",
                    "code_revisions": [],
                    "test_evidence": [_sample_evidence().model_dump()],
                }
            ]
        )

    with pytest.raises(ValueError, match="test_evidence"):
        extractor.extract_batch(
            [
                {
                    "kind": "defect",
                    "component": "comp-a",
                    "title": "Bug",
                    "summary": "Root cause",
                    "code_revisions": [_sample_revision().model_dump()],
                    "test_evidence": [],
                }
            ]
        )


def test_to_memory_entry_preserves_provenance() -> None:
    extractor = EngineeringLearningExtractor()
    lesson = extractor.extract_from_repair_result(
        component="resend-python-container-blueprint",
        title="Pin TLS cert bundle in container",
        repair_summary="Added ca-certificates to Dockerfile.",
        repaired=True,
        code_revisions=[_sample_revision()],
        test_evidence=[_sample_evidence(passed=True)],
    )
    entry = extractor.to_memory_entry(lesson, author="pr-builder")

    assert entry.entry_id == lesson.lesson_id
    assert entry.kind == MemoryEntryKind.ACCEPTED_FINDING
    assert entry.promotion_status == PromotionStatus.MEMORY_ONLY
    assert entry.provenance.source_ids == ["envior/core@abc1234def"]
    assert entry.provenance.evidence_ids == ["ev-test-001"]
    assert entry.provenance.author == "pr-builder"
