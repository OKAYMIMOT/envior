"""PATTERN: Cross-Domain Mechanism & Transfer Intelligence."""

from packages.pattern.extractor import (
    EvidenceRecord,
    ExtractedMechanism,
    InferredAbstraction,
    MechanismExtractor,
    ObservedMechanism,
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
    "BoundaryCondition",
    "Constraint",
    "ConstraintType",
    "CrossDomainRetriever",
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
    "ProcessStep",
    "RequiredAdaptation",
    "ResourceFlow",
    "RetrievalMatch",
    "SystemDynamic",
    "TransferCondition",
    "TransferHypothesis",
    "TransferHypothesisGenerator",
]
