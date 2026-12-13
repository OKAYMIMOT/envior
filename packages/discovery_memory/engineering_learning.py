"""PR 16.3 — Engineering learning extraction.

Extracts reusable engineering lessons, compatibility outcomes, defects,
and repair results, ensuring every lesson links to code revisions and test evidence.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.discovery_memory.models import (
    MemoryEntry,
    MemoryEntryKind,
    MemoryProvenance,
    PromotionStatus,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class EngineeringLessonKind(str, Enum):
    """Categories of extracted engineering lessons."""

    COMPATIBILITY_OUTCOME = "compatibility_outcome"
    DEFECT = "defect"
    REPAIR_RESULT = "repair_result"
    REUSABLE_LESSON = "reusable_lesson"


class CodeRevisionLink(BaseModel):
    """Link to a specific code revision associated with an engineering lesson."""

    repo: str = Field(..., min_length=1)
    commit_sha: str = Field(..., min_length=1)
    branch: Optional[str] = None
    file_paths: list[str] = Field(default_factory=list)


class TestEvidenceLink(BaseModel):
    """Link to test execution evidence supporting an engineering lesson."""

    evidence_id: str = Field(..., min_length=1)
    suite_name: str = Field(..., min_length=1)
    passed: bool
    total_tests: int = Field(default=0, ge=0)
    failed_tests: int = Field(default=0, ge=0)
    artifact_uri: Optional[str] = None


class EngineeringLessonRecord(BaseModel):
    """Extracted engineering lesson linked to code revisions and test evidence."""

    lesson_id: str = Field(..., min_length=1)
    kind: EngineeringLessonKind
    title: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    component: Optional[str] = None
    reusable: bool = True
    code_revisions: list[CodeRevisionLink] = Field(..., min_length=1)
    test_evidence: list[TestEvidenceLink] = Field(..., min_length=1)
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utc_now)


class EngineeringLearningExtractor:
    """Extracts structured engineering lessons from compatibility, defect, and repair records."""

    @staticmethod
    def _new_id(prefix: str) -> str:
        return f"{prefix}-{uuid4().hex[:12]}"

    def extract_from_compatibility_outcome(
        self,
        *,
        component_a: str,
        component_b: str,
        compatible: bool,
        summary: str,
        code_revisions: list[CodeRevisionLink],
        test_evidence: list[TestEvidenceLink],
        tags: list[str] | None = None,
    ) -> EngineeringLessonRecord:
        """Extract a lesson from a component compatibility outcome."""
        status_label = "compatible" if compatible else "incompatible"
        return EngineeringLessonRecord(
            lesson_id=self._new_id("eng-compat"),
            kind=EngineeringLessonKind.COMPATIBILITY_OUTCOME,
            title=f"Compatibility ({status_label}): {component_a} + {component_b}",
            summary=summary,
            component=f"{component_a}+{component_b}",
            reusable=True,
            code_revisions=code_revisions,
            test_evidence=test_evidence,
            tags=list(tags or ["compatibility", status_label]),
        )

    def extract_from_defect(
        self,
        *,
        component: str,
        title: str,
        root_cause: str,
        code_revisions: list[CodeRevisionLink],
        test_evidence: list[TestEvidenceLink],
        tags: list[str] | None = None,
    ) -> EngineeringLessonRecord:
        """Extract a lesson from a discovered defect and its reproducing test evidence."""
        return EngineeringLessonRecord(
            lesson_id=self._new_id("eng-defect"),
            kind=EngineeringLessonKind.DEFECT,
            title=title,
            summary=root_cause,
            component=component,
            reusable=True,
            code_revisions=code_revisions,
            test_evidence=test_evidence,
            tags=list(tags or ["defect"]),
        )

    def extract_from_repair_result(
        self,
        *,
        component: str,
        title: str,
        repair_summary: str,
        repaired: bool,
        code_revisions: list[CodeRevisionLink],
        test_evidence: list[TestEvidenceLink],
        tags: list[str] | None = None,
    ) -> EngineeringLessonRecord:
        """Extract a lesson from a bounded repair attempt and its verification evidence."""
        outcome_tag = "repair_succeeded" if repaired else "repair_failed"
        return EngineeringLessonRecord(
            lesson_id=self._new_id("eng-repair"),
            kind=EngineeringLessonKind.REPAIR_RESULT,
            title=title,
            summary=repair_summary,
            component=component,
            reusable=repaired,
            code_revisions=code_revisions,
            test_evidence=test_evidence,
            tags=list(tags or ["repair", outcome_tag]),
        )

    def extract_batch(self, events: list[dict[str, Any]]) -> list[EngineeringLessonRecord]:
        """Extract lessons from a batch of raw engineering event dictionaries."""
        lessons: list[EngineeringLessonRecord] = []
        for event in events:
            revisions = [CodeRevisionLink(**r) for r in event.get("code_revisions", [])]
            evidence = [TestEvidenceLink(**e) for e in event.get("test_evidence", [])]
            if not revisions:
                raise ValueError("Engineering lesson requires at least one code_revision")
            if not evidence:
                raise ValueError("Engineering lesson requires at least one test_evidence item")

            kind = EngineeringLessonKind(event["kind"])
            if kind == EngineeringLessonKind.COMPATIBILITY_OUTCOME:
                lessons.append(
                    self.extract_from_compatibility_outcome(
                        component_a=event["component_a"],
                        component_b=event["component_b"],
                        compatible=bool(event["compatible"]),
                        summary=event["summary"],
                        code_revisions=revisions,
                        test_evidence=evidence,
                        tags=event.get("tags"),
                    )
                )
            elif kind == EngineeringLessonKind.DEFECT:
                lessons.append(
                    self.extract_from_defect(
                        component=event["component"],
                        title=event["title"],
                        root_cause=event["summary"],
                        code_revisions=revisions,
                        test_evidence=evidence,
                        tags=event.get("tags"),
                    )
                )
            elif kind == EngineeringLessonKind.REPAIR_RESULT:
                lessons.append(
                    self.extract_from_repair_result(
                        component=event["component"],
                        title=event["title"],
                        repair_summary=event["summary"],
                        repaired=bool(event["repaired"]),
                        code_revisions=revisions,
                        test_evidence=evidence,
                        tags=event.get("tags"),
                    )
                )
            else:
                lessons.append(
                    EngineeringLessonRecord(
                        lesson_id=self._new_id("eng-lesson"),
                        kind=kind,
                        title=event["title"],
                        summary=event["summary"],
                        component=event.get("component"),
                        reusable=bool(event.get("reusable", True)),
                        code_revisions=revisions,
                        test_evidence=evidence,
                        tags=list(event.get("tags", ["engineering"])),
                    )
                )
        return lessons

    @staticmethod
    def to_memory_entry(lesson: EngineeringLessonRecord, *, author: str) -> MemoryEntry:
        """Convert an EngineeringLessonRecord into a traceable MemoryEntry."""
        kind = (
            MemoryEntryKind.ACCEPTED_FINDING
            if lesson.reusable
            else MemoryEntryKind.NEGATIVE_RESULT
        )
        return MemoryEntry(
            entry_id=lesson.lesson_id,
            kind=kind,
            title=lesson.title,
            summary=lesson.summary,
            applicability_scope=lesson.component or "general",
            promotion_status=PromotionStatus.MEMORY_ONLY,
            provenance=MemoryProvenance(
                source_ids=[f"{rev.repo}@{rev.commit_sha}" for rev in lesson.code_revisions],
                evidence_ids=[ev.evidence_id for ev in lesson.test_evidence],
                author=author,
            ),
            tags=list(lesson.tags),
        )
