"""FAILURE LAB: Independent review & adversarial verification package."""

from packages.failure_lab.citation_audit import (
    Citation,
    CitationAuditResult,
    CitationAuditStatus,
    CitationAuditor,
    Claim,
    SourceDocument,
)
from packages.failure_lab.counterexample_search import (
    AlternativeExplanation,
    CounterexampleSearchReport,
    CounterexampleSearcher,
    EvidenceDirection,
    EvidenceItem,
)
from packages.failure_lab.review_service import (
    EvaluationInstructions,
    EvidenceStore,
    IndependentReviewError,
    IndependentReviewService,
    OriginalEvidence,
    RawArtifact,
    ReviewLifecycleState,
    ReviewRecord,
    ReviewerIdentity,
)

__all__ = [
    "AlternativeExplanation",
    "Citation",
    "CitationAuditResult",
    "CitationAuditStatus",
    "CitationAuditor",
    "Claim",
    "CounterexampleSearchReport",
    "CounterexampleSearcher",
    "EvaluationInstructions",
    "EvidenceDirection",
    "EvidenceItem",
    "EvidenceStore",
    "IndependentReviewError",
    "IndependentReviewService",
    "OriginalEvidence",
    "RawArtifact",
    "ReviewLifecycleState",
    "ReviewRecord",
    "ReviewerIdentity",
    "SourceDocument",
]
