"""Independent research review for FAILURE LAB (PR 7.3).

Re-evaluates key claims from raw sources and evidence rather than relying
only on the original synthesis, records the review path and inputs, and
discloses independence limitations.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from packages.failure_lab.citation_audit import Claim, SourceDocument
from packages.failure_lab.review_service import (
    IndependentReviewError,
    OriginalEvidence,
    RawArtifact,
    ReviewerIdentity,
)


@dataclass(frozen=True)
class IndependenceLimitation:
    """Disclosed limitation on the independence of a research review."""

    limitation_type: str
    description: str
    severity: str = "medium"


@dataclass(frozen=True)
class ReviewPathStep:
    """Recorded step in the independent research review path."""

    step_index: int
    action: str
    input_ids: tuple[str, ...] = ()
    notes: str = ""


@dataclass(frozen=True)
class ClaimReevaluation:
    """Result of re-evaluating a single key claim against raw sources/evidence."""

    claim_id: str
    claim_text: str
    original_synthesis_status: str
    raw_evidence_status: str
    supporting_source_ids: tuple[str, ...] = ()
    contradicting_source_ids: tuple[str, ...] = ()
    discrepancy_detected: bool = False
    rationale: str = ""


@dataclass(frozen=True)
class ResearchReviewReport:
    """Complete report of an independent research review (PR 7.3)."""

    review_id: str
    reviewer: ReviewerIdentity
    producer_id: str
    recorded_inputs: dict[str, tuple[str, ...]]
    review_path: tuple[ReviewPathStep, ...]
    claim_reevaluations: tuple[ClaimReevaluation, ...]
    independence_limitations: tuple[IndependenceLimitation, ...]
    overall_status: str
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


def _tokenize(text: str) -> set[str]:
    return {
        token.strip(".,;:!?()[]{}\"'").lower()
        for token in text.split()
        if len(token.strip(".,;:!?()[]{}\"'")) >= 3
    }


def _has_negation_conflict(claim_text: str, source_text: str) -> bool:
    negations = ("not ", "never ", "no ", "fails ", "failed ", "false ", "invalid ")
    claim_lower = claim_text.lower()
    source_lower = source_text.lower()
    claim_neg = any(neg in claim_lower for neg in negations)
    source_neg = any(neg in source_lower for neg in negations)
    return claim_neg != source_neg


class IndependentResearchReviewer:
    """Re-evaluates key claims from raw sources and evidence."""

    def review(
        self,
        *,
        reviewer: ReviewerIdentity,
        producer_id: str,
        claims: Sequence[Claim],
        raw_sources: Sequence[SourceDocument] = (),
        raw_evidence: Sequence[OriginalEvidence] = (),
        raw_artifacts: Sequence[RawArtifact] = (),
        original_synthesis: str | None = None,
        original_claim_statuses: dict[str, str] | None = None,
        reviewer_model_family: str | None = None,
        producer_model_family: str | None = None,
        declared_limitations: Sequence[IndependenceLimitation] = (),
    ) -> ResearchReviewReport:
        """Re-evaluate key claims from raw sources and evidence."""
        reviewer.assert_independent_of(producer_id)
        if not claims:
            raise IndependentReviewError("At least one key claim is required for review.")

        review_id = f"resrev-{uuid4().hex[:12]}"
        status_map = original_claim_statuses or {}

        recorded_inputs: dict[str, tuple[str, ...]] = {
            "claim_ids": tuple(c.claim_id for c in claims),
            "raw_source_ids": tuple(s.source_id for s in raw_sources),
            "evidence_ids": tuple(e.evidence_id for e in raw_evidence),
            "artifact_ids": tuple(a.artifact_id for a in raw_artifacts),
        }

        review_path: list[ReviewPathStep] = [
            ReviewPathStep(
                step_index=1,
                action="record_raw_inputs",
                input_ids=(
                    recorded_inputs["raw_source_ids"]
                    + recorded_inputs["evidence_ids"]
                    + recorded_inputs["artifact_ids"]
                ),
                notes="Recorded raw sources, evidence, and artifacts independently of synthesis.",
            )
        ]

        # Build searchable corpus from raw sources and raw evidence
        raw_corpus: list[tuple[str, str]] = [
            (s.source_id, " ".join(s.locators.values())) for s in raw_sources
        ] + [(e.evidence_id, e.content) for e in raw_evidence]

        reevaluations: list[ClaimReevaluation] = []
        missing_raw_claims: list[str] = []

        for claim in claims:
            claim_tokens = _tokenize(claim.statement)
            supporting: list[str] = []
            contradicting: list[str] = []

            for item_id, item_text in raw_corpus:
                item_tokens = _tokenize(item_text)
                if not claim_tokens:
                    continue
                overlap = len(claim_tokens & item_tokens) / len(claim_tokens)
                if overlap >= 0.35:
                    if _has_negation_conflict(claim.statement, item_text):
                        contradicting.append(item_id)
                    else:
                        supporting.append(item_id)

            if contradicting:
                raw_status = "contradicted"
                rationale = f"Contradicted by raw source(s): {', '.join(contradicting)}."
            elif supporting:
                raw_status = "supported"
                rationale = f"Supported by raw source(s): {', '.join(supporting)}."
            else:
                raw_status = "insufficient_raw_evidence"
                rationale = "No raw source or evidence sufficiently covers this claim."
                missing_raw_claims.append(claim.claim_id)

            orig_status = status_map.get(
                claim.claim_id,
                "supported" if original_synthesis else "unknown",
            )
            discrepancy = (
                raw_status == "contradicted"
                or (orig_status == "supported" and raw_status != "supported")
            )

            reevaluations.append(
                ClaimReevaluation(
                    claim_id=claim.claim_id,
                    claim_text=claim.statement,
                    original_synthesis_status=orig_status,
                    raw_evidence_status=raw_status,
                    supporting_source_ids=tuple(supporting),
                    contradicting_source_ids=tuple(contradicting),
                    discrepancy_detected=discrepancy,
                    rationale=rationale,
                )
            )

        review_path.append(
            ReviewPathStep(
                step_index=2,
                action="reevaluate_claims_against_raw_evidence",
                input_ids=recorded_inputs["claim_ids"],
                notes=(
                    f"Re-evaluated {len(reevaluations)} key claim(s) "
                    f"against {len(raw_corpus)} raw item(s)."
                ),
            )
        )

        limitations: list[IndependenceLimitation] = list(declared_limitations)
        if not raw_corpus and original_synthesis:
            limitations.append(
                IndependenceLimitation(
                    limitation_type="synthesis_only_fallback",
                    description=(
                        "No raw sources or evidence were provided; "
                        "review could not verify claims beyond original synthesis."
                    ),
                    severity="high",
                )
            )
        elif missing_raw_claims:
            limitations.append(
                IndependenceLimitation(
                    limitation_type="missing_raw_source",
                    description=(
                        "Raw sources/evidence were missing or insufficient for claim(s): "
                        f"{', '.join(missing_raw_claims)}."
                    ),
                    severity="medium",
                )
            )

        if (
            reviewer_model_family
            and producer_model_family
            and reviewer_model_family.strip().lower() == producer_model_family.strip().lower()
        ):
            limitations.append(
                IndependenceLimitation(
                    limitation_type="shared_model_family",
                    description=(
                        f"Reviewer and producer share model family '{reviewer_model_family}'; "
                        "correlated blind spots are possible."
                    ),
                    severity="medium",
                )
            )

        review_path.append(
            ReviewPathStep(
                step_index=3,
                action="disclose_independence_limitations",
                input_ids=tuple(lim.limitation_type for lim in limitations),
                notes=f"Disclosed {len(limitations)} independence limitation(s).",
            )
        )

        if any(
            r.discrepancy_detected or r.raw_evidence_status == "contradicted"
            for r in reevaluations
        ):
            overall_status = "discrepancy_found"
        elif any(r.raw_evidence_status == "insufficient_raw_evidence" for r in reevaluations):
            overall_status = "insufficient_raw_evidence"
        else:
            overall_status = "verified_from_raw"

        return ResearchReviewReport(
            review_id=review_id,
            reviewer=reviewer,
            producer_id=producer_id,
            recorded_inputs=recorded_inputs,
            review_path=tuple(review_path),
            claim_reevaluations=tuple(reevaluations),
            independence_limitations=tuple(limitations),
            overall_status=overall_status,
        )
