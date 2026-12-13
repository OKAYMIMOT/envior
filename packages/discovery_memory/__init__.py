"""PR 1.6 — Research memory package.

Persists accepted findings, unresolved questions, rejected claims,
negative results, and applicability limits with versioning, traceability,
search, and explicit non-silent promotion guards.
"""

from packages.discovery_memory.engineering_learning import (
    CodeRevisionLink,
    EngineeringLearningExtractor,
    EngineeringLessonKind,
    EngineeringLessonRecord,
    TestEvidenceLink,
)
from packages.discovery_memory.models import (
    MemoryEntry,
    MemoryEntryKind,
    MemoryProvenance,
    PromotionStatus,
)
from packages.discovery_memory.store import ResearchMemoryStore

__all__ = [
    "CodeRevisionLink",
    "EngineeringLearningExtractor",
    "EngineeringLessonKind",
    "EngineeringLessonRecord",
    "MemoryEntry",
    "MemoryEntryKind",
    "MemoryProvenance",
    "PromotionStatus",
    "ResearchMemoryStore",
    "TestEvidenceLink",
]
