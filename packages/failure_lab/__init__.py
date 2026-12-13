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
from packages.failure_lab.reproduction_check import (
    CalculationSpec,
    EnvironmentSpec,
    OutputDiff,
    ReproductionChecker,
    ReproductionRecord,
    ReproductionStatus,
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
from packages.failure_lab.sensitivity_analysis import (
    FindingGrade,
    SensitivityAnalysisReport,
    SensitivityAnalyzer,
    SensitivityCheckInput,
    SensitivityCheckResult,
    SensitivityDimension,
)

__all__ = [
    "AlternativeExplanation",
    "CalculationSpec",
    "Citation",
    "CitationAuditResult",
    "CitationAuditStatus",
    "CitationAuditor",
    "Claim",
    "CounterexampleSearchReport",
    "CounterexampleSearcher",
    "EnvironmentSpec",
    "EvaluationInstructions",
    "EvidenceDirection",
    "EvidenceItem",
    "EvidenceStore",
    "FindingGrade",
    "IndependentReviewError",
    "IndependentReviewService",
    "OriginalEvidence",
    "OutputDiff",
    "RawArtifact",
    "ReproductionChecker",
    "ReproductionRecord",
    "ReproductionStatus",
    "ReviewLifecycleState",
    "ReviewRecord",
    "ReviewerIdentity",
    "SensitivityAnalysisReport",
    "SensitivityAnalyzer",
    "SensitivityCheckInput",
    "SensitivityCheckResult",
    "SensitivityDimension",
    "SourceDocument",
]
