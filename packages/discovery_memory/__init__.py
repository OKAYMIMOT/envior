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
from packages.discovery_memory.improvement_evaluation import (
    BenchmarkEvidence,
    BenchmarkMetric,
    ContinuousImprovementEvaluator,
    EvaluationVerdict,
    ImprovementClaim,
)
from packages.discovery_memory.learning_verification import (
    EvidenceCheck,
    LearningVerifier,
    LessonVerificationStatus,
    VerificationAction,
    VerificationRecord,
    VerifiedLesson,
)
from packages.discovery_memory.models import (
    MemoryEntry,
    MemoryEntryKind,
    MemoryProvenance,
    PromotionStatus,
)
from packages.discovery_memory.negative_knowledge import (
    FailureScope,
    NegativeKnowledgeEntry,
    NegativeKnowledgeKind,
    NegativeKnowledgeRegistry,
    NegativeKnowledgeWarning,
)
from packages.discovery_memory.retrieval import (
    MemoryRetriever,
    RetrievalPhase,
    RetrievedMemory,
)
from packages.discovery_memory.store import ResearchMemoryStore

__all__ = [
    "BenchmarkEvidence",
    "BenchmarkMetric",
    "CodeRevisionLink",
    "ContinuousImprovementEvaluator",
    "EvidenceCheck",
    "EvaluationVerdict",
    "EngineeringLearningExtractor",
    "ImprovementClaim",
    "LearningVerifier",
    "LessonVerificationStatus",
    "EngineeringLessonKind",
    "EngineeringLessonRecord",
    "FailureScope",
    "MemoryEntry",
    "MemoryEntryKind",
    "MemoryProvenance",
    "MemoryRetriever",
    "NegativeKnowledgeEntry",
    "NegativeKnowledgeKind",
    "NegativeKnowledgeRegistry",
    "NegativeKnowledgeWarning",
    "PromotionStatus",
    "ResearchMemoryStore",
    "RetrievalPhase",
    "RetrievedMemory",
    "TestEvidenceLink",
    "VerificationAction",
    "VerificationRecord",
    "VerifiedLesson",
]
