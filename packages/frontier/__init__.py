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
from packages.frontier.signals import (
    ApprovedSourceRecord,
    ProblemSignal,
    ProblemSignalDiscoverer,
    SignalCategory,
    SignalCluster,
    SignalDiscoveryResult,
)

__all__ = [
    "METHODOLOGY_VERSION",
    "ApprovedSourceRecord",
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
    "ProblemSignal",
    "ProblemSignalDiscoverer",
    "RankingDimension",
    "ResearchStage",
    "SignalCategory",
    "SignalCluster",
    "SignalDiscoveryResult",
    "SourceStrategy",
    "UncertaintyPolicy",
    "is_valid_candidate_problem",
]
