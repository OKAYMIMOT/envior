"""EVIDENCE review methodology, inclusion/exclusion, and domain grading (PR 3.1)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ReviewStage(StrEnum):
    """Lifecycle stages of a reproducible literature/document review."""

    PROTOCOL_DEFINED = "protocol_defined"
    LITERATURE_SEARCH = "literature_search"
    SCREENING = "screening"
    INCLUSION_EXCLUSION = "inclusion_exclusion"
    EVIDENCE_GRADING = "evidence_grading"
    SYNTHESIS = "synthesis"
    REPORTED = "reported"


class EvidenceGrade(StrEnum):
    """Evidence quality grades."""

    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"
    VERY_LOW = "very_low"
    INSUFFICIENT = "insufficient"


class DomainGradingRule(BaseModel):
    """Domain-specific evidence grading rubric."""

    domain: str
    high_grade_designs: list[str] = Field(default_factory=list)
    moderate_grade_designs: list[str] = Field(default_factory=list)
    require_peer_review_for_high: bool = True
    require_limitations_disclosed: bool = True


class InclusionExclusionCriteria(BaseModel):
    """Explicit rules for including or excluding candidate sources."""

    included_domains: list[str] = Field(default_factory=list)
    excluded_domains: list[str] = Field(default_factory=list)
    min_publication_year: int | None = None
    max_publication_year: int | None = None
    required_document_types: list[str] = Field(default_factory=list)
    excluded_document_types: list[str] = Field(default_factory=list)
    require_peer_review: bool = False
    custom_rules: list[str] = Field(default_factory=list)


class ResearchProtocol(BaseModel):
    """Reproducible research protocol for an EVIDENCE review."""

    protocol_id: str
    title: str
    research_question: str
    domain: str = "general"
    search_strategy: str = ""
    criteria: InclusionExclusionCriteria = Field(default_factory=InclusionExclusionCriteria)
    grading_rules: dict[str, DomainGradingRule] = Field(default_factory=dict)
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    version: str = "1.0.0"


class CandidateSource(BaseModel):
    """A candidate document or literature record to be screened and graded."""

    source_id: str
    title: str
    domain: str = "general"
    document_type: str = "paper"
    publication_year: int | None = None
    peer_reviewed: bool = False
    study_design: str = "observational"
    has_limitations_disclosed: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class ScreeningDecision(BaseModel):
    """Inclusion or exclusion decision for a candidate source."""

    source_id: str
    included: bool
    reasons: list[str] = Field(default_factory=list)
    stage: ReviewStage = ReviewStage.INCLUSION_EXCLUSION


class GradedEvidence(BaseModel):
    """Evidence grade and rationale for an included source."""

    source_id: str
    domain: str
    grade: EvidenceGrade
    rationale: list[str] = Field(default_factory=list)
    downgrade_factors: list[str] = Field(default_factory=list)


class ReviewOutput(BaseModel):
    """Structured, reproducible output schema for an EVIDENCE review."""

    protocol_id: str
    protocol_version: str
    stage: ReviewStage
    total_screened: int
    included_sources: list[ScreeningDecision] = Field(default_factory=list)
    excluded_sources: list[ScreeningDecision] = Field(default_factory=list)
    graded_evidence: list[GradedEvidence] = Field(default_factory=list)
    reproducible_hash: str


DEFAULT_DOMAIN_GRADING_RULES: dict[str, DomainGradingRule] = {
    "biomedical": DomainGradingRule(
        domain="biomedical",
        high_grade_designs=["randomized_controlled_trial", "systematic_review", "meta_analysis"],
        moderate_grade_designs=["cohort", "case_control"],
        require_peer_review_for_high=True,
        require_limitations_disclosed=True,
    ),
    "software_engineering": DomainGradingRule(
        domain="software_engineering",
        high_grade_designs=["controlled_experiment", "benchmark_study", "systematic_review"],
        moderate_grade_designs=["case_study", "field_study", "empirical_analysis"],
        require_peer_review_for_high=False,
        require_limitations_disclosed=True,
    ),
    "general": DomainGradingRule(
        domain="general",
        high_grade_designs=[
            "systematic_review",
            "randomized_controlled_trial",
            "controlled_experiment",
        ],
        moderate_grade_designs=["observational", "case_study", "cohort"],
        require_peer_review_for_high=True,
        require_limitations_disclosed=True,
    ),
}


def evaluate_source_inclusion(
    source: CandidateSource,
    criteria: InclusionExclusionCriteria,
) -> ScreeningDecision:
    """Evaluate a candidate source against inclusion/exclusion criteria."""
    reasons: list[str] = []

    if criteria.excluded_domains and source.domain in criteria.excluded_domains:
        reasons.append(f"excluded_domain:{source.domain}")

    if criteria.included_domains and source.domain not in criteria.included_domains:
        reasons.append(f"domain_not_in_included:{source.domain}")

    if (
        criteria.min_publication_year is not None
        and source.publication_year is not None
        and source.publication_year < criteria.min_publication_year
    ):
        reasons.append(
            f"publication_year_below_min:{source.publication_year}<{criteria.min_publication_year}"
        )

    if (
        criteria.max_publication_year is not None
        and source.publication_year is not None
        and source.publication_year > criteria.max_publication_year
    ):
        reasons.append(
            f"publication_year_above_max:{source.publication_year}>{criteria.max_publication_year}"
        )

    if (
        criteria.excluded_document_types
        and source.document_type in criteria.excluded_document_types
    ):
        reasons.append(f"excluded_document_type:{source.document_type}")

    if (
        criteria.required_document_types
        and source.document_type not in criteria.required_document_types
    ):
        reasons.append(f"document_type_not_required:{source.document_type}")

    if criteria.require_peer_review and not source.peer_reviewed:
        reasons.append("not_peer_reviewed")

    included = len(reasons) == 0
    if included:
        reasons.append("meets_all_inclusion_criteria")

    return ScreeningDecision(
        source_id=source.source_id,
        included=included,
        reasons=reasons,
        stage=ReviewStage.INCLUSION_EXCLUSION,
    )


def grade_source_evidence(
    source: CandidateSource,
    rules: dict[str, DomainGradingRule] | None = None,
) -> GradedEvidence:
    """Grade an included source using domain-specific evidence grading rules."""
    active_rules = rules if rules else DEFAULT_DOMAIN_GRADING_RULES
    rule = active_rules.get(source.domain) or active_rules.get(
        "general", DEFAULT_DOMAIN_GRADING_RULES["general"]
    )

    rationale: list[str] = []
    downgrade_factors: list[str] = []

    if source.study_design in rule.high_grade_designs:
        grade = EvidenceGrade.HIGH
        rationale.append(f"high_grade_design:{source.study_design}")
    elif source.study_design in rule.moderate_grade_designs:
        grade = EvidenceGrade.MODERATE
        rationale.append(f"moderate_grade_design:{source.study_design}")
    else:
        grade = EvidenceGrade.LOW
        rationale.append(f"other_design:{source.study_design}")

    if rule.require_peer_review_for_high and not source.peer_reviewed:
        if grade == EvidenceGrade.HIGH:
            grade = EvidenceGrade.MODERATE
        downgrade_factors.append("not_peer_reviewed")

    if rule.require_limitations_disclosed and not source.has_limitations_disclosed:
        if grade == EvidenceGrade.HIGH:
            grade = EvidenceGrade.MODERATE
        elif grade == EvidenceGrade.MODERATE:
            grade = EvidenceGrade.LOW
        downgrade_factors.append("limitations_not_disclosed")

    return GradedEvidence(
        source_id=source.source_id,
        domain=source.domain,
        grade=grade,
        rationale=rationale,
        downgrade_factors=downgrade_factors,
    )
