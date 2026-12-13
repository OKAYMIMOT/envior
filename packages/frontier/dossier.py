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


# ---------------------------------------------------------------------------
# PR 2.6 — Reproducible Problem Dossier Generator
# ---------------------------------------------------------------------------


class ValidationStatus(str, Enum):
    """Validation status of a generated problem dossier."""

    PENDING = "pending"
    VALIDATED = "validated"
    NEEDS_EVIDENCE = "needs_evidence"
    REJECTED = "rejected"


class DossierClaim(BaseModel):
    """A factual claim in a problem dossier with mandatory evidence provenance."""

    claim_id: str = Field(min_length=1)
    statement: str = Field(min_length=3)
    evidence_refs: list[str] = Field(min_length=1)


class DossierContradiction(BaseModel):
    """A documented contradiction between sources or claims."""

    contradiction_id: str = Field(min_length=1)
    description: str = Field(min_length=3)
    conflicting_source_ids: list[str] = Field(min_length=2)


class DossierGeneratorInput(BaseModel):
    """Validated input for generating a reproducible problem dossier (PR 2.6)."""

    problem_id: str = Field(min_length=1)
    title: str = Field(min_length=3)
    problem_definition: str = Field(min_length=5)
    claims: list[DossierClaim] = Field(min_length=1)
    citations: list[DossierCitation] = Field(min_length=1)
    contradictions: list[DossierContradiction] = Field(default_factory=list)
    scope: str = Field(min_length=3)
    affected_groups: list[str] = Field(min_length=1)
    existing_responses: list[str] = Field(default_factory=list)
    uncertainty: list[str] = Field(default_factory=list)
    validation_status: ValidationStatus = ValidationStatus.PENDING


class GeneratedProblemDossier(BaseModel):
    """Reproducible structured problem dossier with full evidence provenance (PR 2.6)."""

    dossier_id: str = Field(min_length=1)
    content_hash: str = Field(min_length=16)
    problem_id: str = Field(min_length=1)
    title: str = Field(min_length=3)
    problem_definition: str = Field(min_length=5)
    claims: list[DossierClaim] = Field(min_length=1)
    citations: list[DossierCitation] = Field(min_length=1)
    contradictions: list[DossierContradiction] = Field(default_factory=list)
    scope: str = Field(min_length=3)
    affected_groups: list[str] = Field(min_length=1)
    existing_responses: list[str] = Field(default_factory=list)
    uncertainty: list[str] = Field(default_factory=list)
    validation_status: ValidationStatus = ValidationStatus.PENDING


class ProblemDossierGenerator:
    """Generates reproducible problem dossiers with strict evidence provenance."""

    def generate(self, data: DossierGeneratorInput) -> GeneratedProblemDossier:
        """Generate a deterministic, provenance-verified problem dossier."""
        known_sources = {c.source_id for c in data.citations}
        for claim in data.claims:
            missing = [ref for ref in claim.evidence_refs if ref not in known_sources]
            if missing:
                raise ValueError(
                    f"Claim '{claim.claim_id}' references unknown evidence sources: {missing}"
                )

        import hashlib
        import json

        canonical_payload = json.dumps(
            data.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
        )
        content_hash = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
        dossier_id = f"dossier-{data.problem_id}-{content_hash[:12]}"

        return GeneratedProblemDossier(
            dossier_id=dossier_id,
            content_hash=content_hash,
            problem_id=data.problem_id,
            title=data.title,
            problem_definition=data.problem_definition,
            claims=list(data.claims),
            citations=list(data.citations),
            contradictions=list(data.contradictions),
            scope=data.scope,
            affected_groups=list(data.affected_groups),
            existing_responses=list(data.existing_responses),
            uncertainty=list(data.uncertainty),
            validation_status=data.validation_status,
        )
