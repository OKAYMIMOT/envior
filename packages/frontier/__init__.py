"""FRONTIER problem discovery service and methodology contract."""

from packages.frontier.contracts import (
    METHODOLOGY_VERSION,
    CandidateProblemCriteria,
    DimensionScore,
    FrontierInvestigationInput,
    FrontierMethodologyContract,
    FrontierRole,
    ProblemDossier,
    RankingDimension,
    ResearchStage,
    UncertaintyPolicy,
    is_valid_candidate_problem,
)
from packages.frontier.intake import (
    ClarificationPrompt,
    InvestigationIntakePlanner,
    InvestigationPlan,
    InvestigationScope,
    SourceStrategy,
)
from packages.frontier.service import FrontierService

__all__ = [
    "METHODOLOGY_VERSION",
    "CandidateProblemCriteria",
    "ClarificationPrompt",
    "DimensionScore",
    "FrontierInvestigationInput",
    "FrontierMethodologyContract",
    "FrontierRole",
    "FrontierService",
    "InvestigationIntakePlanner",
    "InvestigationPlan",
    "InvestigationScope",
    "ProblemDossier",
    "RankingDimension",
    "ResearchStage",
    "SourceStrategy",
    "UncertaintyPolicy",
    "is_valid_candidate_problem",
]
