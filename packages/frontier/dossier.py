"""Problem dossier generation and expert review workflow for FRONTIER (PR 2.9)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class ReviewStatus(str, Enum):
    """Status of an independent human/domain-expert review."""

    PENDING = "pending"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    DISPUTED = "disputed"


class DossierCitation(BaseModel):
    """A traceable citation supporting a claim in a problem dossier."""

    source_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    locator: str = Field(min_length=1)
    claim_supported: str = Field(min_length=3)
    url: str | None = None


class DossierGap(BaseModel):
    """An identified evidence or knowledge gap in the dossier."""

    gap_id: str = Field(min_length=1)
    description: str = Field(min_length=3)
    severity: str = Field(default="medium", pattern="^(low|medium|high)$")
    needed_evidence: str = Field(min_length=3)


class DossierAlternative(BaseModel):
    """An alternative framing, solution, or explanation considered."""

    alternative_id: str = Field(min_length=1)
    title: str = Field(min_length=2)
    summary: str = Field(min_length=3)
    tradeoffs: list[str] = Field(default_factory=list)


class ExpertReviewRecord(BaseModel):
    """Separate human/domain-expert review and correction record."""

    review_id: str = Field(min_length=1)
    dossier_id: str = Field(min_length=1)
    reviewer_id: str = Field(min_length=1)
    reviewer_role: str = Field(default="domain_expert", min_length=2)
    status: ReviewStatus = ReviewStatus.PENDING
    corrections: list[str] = Field(default_factory=list)
    notes: str = Field(default="")
    evidence_refs: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProblemDossier(BaseModel):
    """Structured problem dossier with citations, gaps, alternatives, and separate reviews."""

    dossier_id: str = Field(min_length=1)
    problem_id: str = Field(min_length=1)
    title: str = Field(min_length=3)
    summary: str = Field(min_length=5)
    ai_claims: list[str] = Field(min_length=1)
    citations: list[DossierCitation] = Field(min_length=1)
    gaps: list[DossierGap] = Field(default_factory=list)
    alternatives: list[DossierAlternative] = Field(default_factory=list)
    recommended_next_steps: list[str] = Field(min_length=1)
    review_records: list[ExpertReviewRecord] = Field(default_factory=list)


class DossierInput(BaseModel):
    """Input payload for constructing a structured problem dossier."""

    dossier_id: str = Field(min_length=1)
    problem_id: str = Field(min_length=1)
    title: str = Field(min_length=3)
    summary: str = Field(min_length=5)
    ai_claims: list[str] = Field(min_length=1)
    citations: list[DossierCitation] = Field(min_length=1)
    gaps: list[DossierGap] = Field(default_factory=list)
    alternatives: list[DossierAlternative] = Field(default_factory=list)
    recommended_next_steps: list[str] = Field(min_length=1)


class DossierWorkflow:
    """Builds structured problem dossiers and records independent expert reviews."""

    def build_dossier(self, data: DossierInput) -> ProblemDossier:
        """Produce a structured ProblemDossier from validated inputs."""
        return ProblemDossier(
            dossier_id=data.dossier_id,
            problem_id=data.problem_id,
            title=data.title,
            summary=data.summary,
            ai_claims=list(data.ai_claims),
            citations=list(data.citations),
            gaps=list(data.gaps),
            alternatives=list(data.alternatives),
            recommended_next_steps=list(data.recommended_next_steps),
            review_records=[],
        )

    def submit_review(
        self,
        dossier: ProblemDossier,
        review: ExpertReviewRecord,
    ) -> ProblemDossier:
        """Append an expert review as a separate record without mutating AI claims."""
        if review.dossier_id != dossier.dossier_id:
            raise ValueError(
                f"Review dossier_id '{review.dossier_id}' does not match '{dossier.dossier_id}'."
            )
        updated_reviews = [*dossier.review_records, review]
        return dossier.model_copy(update={"review_records": updated_reviews})
