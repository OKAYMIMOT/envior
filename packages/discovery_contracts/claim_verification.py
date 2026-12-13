"""PR 3.2 — Claim verification.

Finds corroborating and contradicting evidence for claims and classifies claim
status without equating repetition with independent corroboration.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class EvidenceStance(StrEnum):
    """How an evidence item relates to a claim."""

    CORROBORATING = "corroborating"
    CONTRADICTING = "contradicting"
    NEUTRAL = "neutral"


class ClaimStatus(StrEnum):
    """Verification classification for a claim."""

    VERIFIED = "verified"
    CONTESTED = "contested"
    REFUTED = "refuted"
    UNVERIFIED = "unverified"


class EvidenceItem(BaseModel):
    """A single piece of evidence linked to a claim."""

    evidence_id: str
    source_id: str
    stance: EvidenceStance
    summary: str = ""
    origin_group: str | None = Field(
        default=None,
        description=(
            "Independent origin identifier (e.g., primary publisher or syndication root). "
            "Repeated items sharing the same origin_group are not independent."
        ),
    )
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class Claim(BaseModel):
    """A claim to verify against available evidence."""

    claim_id: str
    statement: str
    evidence: list[EvidenceItem] = Field(default_factory=list)


class ClaimVerificationResult(BaseModel):
    """Result of verifying a claim against corroborating and contradicting evidence."""

    claim_id: str
    status: ClaimStatus
    independent_corroborating_count: int
    raw_corroborating_count: int
    independent_contradicting_count: int
    raw_contradicting_count: int
    repeated_sources_ignored: int
    corroborating_evidence_ids: list[str] = Field(default_factory=list)
    contradicting_evidence_ids: list[str] = Field(default_factory=list)
    rationale: str


def _independence_key(item: EvidenceItem) -> str:
    """Return the canonical independence key for an evidence item."""
    if item.origin_group:
        return item.origin_group.strip().lower()
    return item.source_id.strip().lower()


def verify_claim(
    claim: Claim,
    *,
    min_independent_corroboration: int = 2,
) -> ClaimVerificationResult:
    """Classify a claim's verification status from its evidence.

    Repetition from the same source_id or origin_group is deduplicated so that
    repeatedsyndication/reposts are never equated with independent corroboration.
    """
    corroborating_ids: list[str] = []
    contradicting_ids: list[str] = []
    corroborating_origins: set[str] = set()
    contradicting_origins: set[str] = set()
    raw_corroborating = 0
    raw_contradicting = 0

    for item in claim.evidence:
        key = _independence_key(item)
        if item.stance == EvidenceStance.CORROBORATING:
            raw_corroborating += 1
            corroborating_ids.append(item.evidence_id)
            corroborating_origins.add(key)
        elif item.stance == EvidenceStance.CONTRADICTING:
            raw_contradicting += 1
            contradicting_ids.append(item.evidence_id)
            contradicting_origins.add(key)

    ind_corroborating = len(corroborating_origins)
    ind_contradicting = len(contradicting_origins)
    repeated_ignored = (raw_corroborating - ind_corroborating) + (
        raw_contradicting - ind_contradicting
    )

    if ind_contradicting > 0 and ind_corroborating > 0:
        status = ClaimStatus.CONTESTED
        rationale = (
            f"Claim is contested: {ind_corroborating} independent corroborating "
            f"and {ind_contradicting} independent contradicting origin(s)."
        )
    elif ind_contradicting > 0:
        status = ClaimStatus.REFUTED
        rationale = (
            f"Claim is refuted by {ind_contradicting} independent contradicting origin(s) "
            f"with no independent corroboration."
        )
    elif ind_corroborating >= min_independent_corroboration:
        status = ClaimStatus.VERIFIED
        rationale = (
            f"Claim is verified by {ind_corroborating} independent corroborating origin(s) "
            f"(threshold={min_independent_corroboration})."
        )
    else:
        status = ClaimStatus.UNVERIFIED
        rationale = (
            f"Claim is unverified: only {ind_corroborating} independent corroborating "
            f"origin(s) found (threshold={min_independent_corroboration})."
        )

    return ClaimVerificationResult(
        claim_id=claim.claim_id,
        status=status,
        independent_corroborating_count=ind_corroborating,
        raw_corroborating_count=raw_corroborating,
        independent_contradicting_count=ind_contradicting,
        raw_contradicting_count=raw_contradicting,
        repeated_sources_ignored=repeated_ignored,
        corroborating_evidence_ids=corroborating_ids,
        contradicting_evidence_ids=contradicting_ids,
        rationale=rationale,
    )
