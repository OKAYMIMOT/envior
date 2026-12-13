"""Review verdict and escalation logic for FAILURE LAB."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, field_validator


class ReviewVerdict(str, Enum):
    """Canonical review verdicts for FAILURE LAB evaluations."""

    SUPPORTED = "supported"
    SUPPORTED_WITH_LIMITS = "supported_with_limits"
    INCONCLUSIVE = "inconclusive"
    REQUIRES_MORE_EVIDENCE = "requires_more_evidence"
    REJECTED = "rejected"


class EscalationReason(str, Enum):
    """Reasons a review verdict is escalated for human or senior review."""

    WEAK_EVIDENCE = "weak_evidence"
    PRODUCER_STATUS_OVERRIDE_ATTEMPT = "producer_status_override_attempt"
    CONFLICTING_FINDINGS = "conflicting_findings"
    CRITICAL_FAILURE = "critical_failure"


class VerdictEvidence(BaseModel):
    """Evidence item supporting a review verdict."""

    evidence_id: str
    summary: str
    source_ref: str
    is_strong: bool = True


class VerdictDecision(BaseModel):
    """Finalized review verdict with required rationale, evidence, and escalation state."""

    review_id: str
    verdict: ReviewVerdict
    rationale: str
    evidence: list[VerdictEvidence] = Field(min_length=1)
    escalated: bool = False
    escalation_reasons: list[EscalationReason] = Field(default_factory=list)
    producer_status_ignored: bool = False

    @field_validator("rationale")
    @classmethod
    def _rationale_must_not_be_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("rationale must be non-empty")
        return stripped


class ReviewVerdictEngine:
    """Issues review verdicts while enforcing evidence and anti-promotion rules."""

    _PROMOTED_VERDICTS = frozenset({
        ReviewVerdict.SUPPORTED,
        ReviewVerdict.SUPPORTED_WITH_LIMITS,
    })

    def issue_verdict(
        self,
        *,
        review_id: str,
        proposed_verdict: ReviewVerdict,
        rationale: str,
        evidence: list[VerdictEvidence],
        producer_system_status: str | None = None,
        finding_is_weak: bool = False,
    ) -> VerdictDecision:
        """Issue a review verdict, blocking promotion of weak findings."""
        if not rationale or not rationale.strip():
            raise ValueError("rationale is required for a review verdict")
        if not evidence:
            raise ValueError("at least one evidence item is required for a review verdict")

        has_strong_evidence = any(item.is_strong for item in evidence)
        is_weak = finding_is_weak or not has_strong_evidence

        final_verdict = proposed_verdict
        escalated = False
        escalation_reasons: list[EscalationReason] = []
        producer_status_ignored = False

        if is_weak and proposed_verdict in self._PROMOTED_VERDICTS:
            final_verdict = ReviewVerdict.REQUIRES_MORE_EVIDENCE
            escalated = True
            escalation_reasons.append(EscalationReason.WEAK_EVIDENCE)
            if producer_system_status is not None:
                escalation_reasons.append(
                    EscalationReason.PRODUCER_STATUS_OVERRIDE_ATTEMPT
                )
                producer_status_ignored = True

        return VerdictDecision(
            review_id=review_id,
            verdict=final_verdict,
            rationale=rationale,
            evidence=evidence,
            escalated=escalated,
            escalation_reasons=escalation_reasons,
            producer_status_ignored=producer_status_ignored,
        )

    def escalate(
        self,
        decision: VerdictDecision,
        reason: EscalationReason,
        note: str = "",
    ) -> VerdictDecision:
        """Escalate an existing verdict decision with an additional reason."""
        reasons = list(decision.escalation_reasons)
        if reason not in reasons:
            reasons.append(reason)
        updated_rationale = (
            f"{decision.rationale} [Escalated: {note.strip()}]"
            if note.strip()
            else decision.rationale
        )
        return decision.model_copy(
            update={
                "escalated": True,
                "escalation_reasons": reasons,
                "rationale": updated_rationale,
            }
        )
