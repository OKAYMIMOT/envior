"""FRONTIER service and methodology contracts (PR 2.1)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.discovery_contracts.models import (
    SCHEMA_VERSION,
    EvidenceItem,
    ProblemCandidate,
    ProblemStatus,
)
from packages.frontier.prior_art import PriorArtInvestigationResult

METHODOLOGY_VERSION = "1.0.0"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


class ResearchStage(StrEnum):
    """Ordered research stages in the FRONTIER problem discovery methodology."""

    INTAKE = "intake"
    SIGNAL_DISCOVERY = "signal_discovery"
    CLUSTERING = "clustering"
    VALIDATION = "validation"
    PRIOR_ART = "prior_art"
    IMPACT_ASSESSMENT = "impact_assessment"
    HYPOTHESIS_GENERATION = "hypothesis_generation"
    DOSSIER_SYNTHESIS = "dossier_synthesis"
    REVIEW = "review"


class FrontierRole(StrEnum):
    """Distinct roles within the FRONTIER discovery pipeline."""

    INTAKE_PLANNER = "intake_planner"
    SIGNAL_MINER = "signal_miner"
    TAXONOMY_CLUSTERER = "taxonomy_clusterer"
    VALIDATOR = "validator"
    PRIOR_ART_RESEARCHER = "prior_art_researcher"
    IMPACT_ASSESSOR = "impact_assessor"
    HYPOTHESIS_GENERATOR = "hypothesis_generator"
    DOSSIER_SYNTHESIZER = "dossier_synthesizer"
    HUMAN_REVIEWER = "human_reviewer"


class RankingDimension(StrEnum):
    """Separate dimensions for evaluating problem candidates (no opaque composite)."""

    SCALE = "scale"
    SEVERITY = "severity"
    COST = "cost"
    FEASIBILITY = "feasibility"
    TRACTABILITY = "tractability"
    POTENTIAL_IMPACT = "potential_impact"


class DimensionScore(BaseModel):
    """Score for a single ranking dimension with explicit evidence and uncertainty."""

    dimension: RankingDimension
    score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: list[str] = Field(default_factory=list)
    uncertainty_note: str = Field(min_length=3)


class UncertaintyPolicy(BaseModel):
    """Rules governing uncertainty representation and evidence sufficiency."""

    require_explicit_uncertainty_note: bool = True
    forbid_opaque_composite_score: bool = True
    min_evidence_for_validation: int = Field(default=2, ge=1)
    insufficient_evidence_label: str = "insufficient-evidence"


class CandidateProblemCriteria(BaseModel):
    """Defines what constitutes a valid candidate problem in FRONTIER."""

    min_evidence_items: int = Field(default=1, ge=1)
    require_affected_groups: bool = True
    min_description_length: int = Field(default=10, ge=1)
    default_status: ProblemStatus = ProblemStatus.CANDIDATE


class FrontierMethodologyContract(BaseModel):
    """Canonical methodology contract for FRONTIER (scope, stages, roles, rules)."""

    methodology_version: str = METHODOLOGY_VERSION
    scope: str = (
        "Discover meaningful, evidence-supported real-world problems and produce "
        "actionable, schema-valid problem dossiers."
    )
    stages: list[ResearchStage] = Field(default_factory=lambda: list(ResearchStage))
    roles: list[FrontierRole] = Field(default_factory=lambda: list(FrontierRole))
    ranking_dimensions: list[RankingDimension] = Field(
        default_factory=lambda: list(RankingDimension)
    )
    candidate_criteria: CandidateProblemCriteria = Field(
        default_factory=CandidateProblemCriteria
    )
    uncertainty_policy: UncertaintyPolicy = Field(default_factory=UncertaintyPolicy)


class FrontierInvestigationInput(BaseModel):
    """Input specification for a FRONTIER investigation run."""

    investigation_id: str = Field(default_factory=_new_id)
    domain: str = Field(min_length=2)
    geography: str = Field(default="unspecified")
    population: str = Field(default="unspecified")
    timeframe: str = Field(default="unspecified")
    constraints: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProblemDossier(BaseModel):
    """Schema-valid output dossier produced by FRONTIER for a candidate problem."""

    schema_version: str = SCHEMA_VERSION
    methodology_version: str = METHODOLOGY_VERSION
    dossier_id: str = Field(default_factory=_new_id)
    investigation_id: str = Field(min_length=1)
    problem: ProblemCandidate
    stages_completed: list[ResearchStage] = Field(min_length=1)
    dimension_scores: list[DimensionScore] = Field(min_length=1)
    uncertainty_summary: str = Field(min_length=3)
    evidence_items: list[EvidenceItem] = Field(min_length=1)
    gaps: list[str] = Field(default_factory=list)
    recommended_next_steps: list[str] = Field(default_factory=list)
    prior_art: PriorArtInvestigationResult | None = None
    created_at: datetime = Field(default_factory=_utcnow)


def is_valid_candidate_problem(
    candidate: ProblemCandidate,
    criteria: CandidateProblemCriteria | None = None,
) -> bool:
    """Return True if a ProblemCandidate satisfies the FRONTIER candidate criteria."""
    active = criteria or CandidateProblemCriteria()
    if len(candidate.evidence_ids) < active.min_evidence_items:
        return False
    if active.require_affected_groups and not candidate.affected_groups:
        return False
    return len(candidate.description.strip()) >= active.min_description_length
