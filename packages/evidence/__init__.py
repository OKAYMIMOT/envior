"""EVIDENCE: Research Intelligence package (Project 3)."""

from packages.evidence.methodology import (
    DEFAULT_DOMAIN_GRADING_RULES,
    CandidateSource,
    DomainGradingRule,
    EvidenceGrade,
    GradedEvidence,
    InclusionExclusionCriteria,
    ResearchProtocol,
    ReviewOutput,
    ReviewStage,
    ScreeningDecision,
    evaluate_source_inclusion,
    grade_source_evidence,
)
from packages.evidence.service import EvidenceService

__all__ = [
    "CandidateSource",
    "DEFAULT_DOMAIN_GRADING_RULES",
    "DomainGradingRule",
    "EvidenceGrade",
    "EvidenceService",
    "GradedEvidence",
    "InclusionExclusionCriteria",
    "ResearchProtocol",
    "ReviewOutput",
    "ReviewStage",
    "ScreeningDecision",
    "evaluate_source_inclusion",
    "grade_source_evidence",
]
