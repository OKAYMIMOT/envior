"""PATTERN: Cross-Domain Mechanism & Transfer Intelligence."""

from packages.pattern.benchmark import (
    BaselineRetrievalResult,
    BenchmarkCase,
    PatternBenchmarkReport,
    PatternBenchmarkRunner,
)
from packages.pattern.extractor import (
    EvidenceRecord,
    ExtractedMechanism,
    InferredAbstraction,
    MechanismExtractor,
    ObservedMechanism,
)
from packages.pattern.library import (
    PatternCondition,
    PatternExample,
    PatternLibrary,
    PatternLibraryEntry,
    ProvenanceLink,
)
from packages.pattern.mechanism import (
    Constraint,
    ConstraintType,
    FeedbackLoop,
    FeedbackPolarity,
    Incentive,
    IncentiveType,
    MechanismRepresentation,
    ProcessStep,
    ResourceFlow,
    SystemDynamic,
)
from packages.pattern.retriever import (
    CrossDomainRetriever,
    MatchingReason,
    RetrievalMatch,
)
from packages.pattern.simulation import (
    BoundaryCheckResult,
    ConditionCheckResult,
    DeterministicTransferSimulator,
    PrototypeTestOutcome,
    TransferClassification,
    TransferSimulationResult,
)
from packages.pattern.transfer import (
    BoundaryCondition,
    DisconfirmingTest,
    FailureMode,
    RequiredAdaptation,
    TransferCondition,
    TransferHypothesis,
    TransferHypothesisGenerator,
)

__all__ = [
    "BaselineRetrievalResult",
    "BenchmarkCase",
    "BoundaryCheckResult",
    "BoundaryCondition",
    "ConditionCheckResult",
    "Constraint",
    "ConstraintType",
    "CrossDomainRetriever",
    "DeterministicTransferSimulator",
    "DisconfirmingTest",
    "EvidenceRecord",
    "ExtractedMechanism",
    "FailureMode",
    "FeedbackLoop",
    "FeedbackPolarity",
    "Incentive",
    "IncentiveType",
    "InferredAbstraction",
    "MatchingReason",
    "MechanismExtractor",
    "MechanismRepresentation",
    "ObservedMechanism",
    "PatternBenchmarkReport",
    "PatternBenchmarkRunner",
    "PatternCondition",
    "PatternExample",
    "PatternLibrary",
    "PatternLibraryEntry",
    "ProcessStep",
    "PrototypeTestOutcome",
    "ProvenanceLink",
    "RequiredAdaptation",
    "ResourceFlow",
    "RetrievalMatch",
    "SystemDynamic",
    "TransferClassification",
    "TransferCondition",
    "TransferHypothesis",
    "TransferHypothesisGenerator",
    "TransferSimulationResult",
]
