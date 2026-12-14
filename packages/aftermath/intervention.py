"""PR 6.1 — Intervention model.

Represents an intervention, target mechanism, expected outcomes, costs, risks,
and assumptions while explicitly distinguishing evidence from assumptions.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class EpistemicStatus(StrEnum):
    """Distinguishes empirically grounded evidence from unverified assumptions."""

    EVIDENCE = "evidence"
    ASSUMPTION = "assumption"


class EvidenceRef(BaseModel):
    """Reference to empirical or documented evidence supporting an intervention."""

    source_id: str
    description: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    status: Literal[EpistemicStatus.EVIDENCE] = EpistemicStatus.EVIDENCE


class Assumption(BaseModel):
    """Explicitly declared assumption underlying an intervention."""

    assumption_id: str
    statement: str
    rationale: str = ""
    falsifiable_by: str | None = None
    status: Literal[EpistemicStatus.ASSUMPTION] = EpistemicStatus.ASSUMPTION


class ExpectedOutcome(BaseModel):
    """Expected outcome of an intervention, tagged with its epistemic status."""

    outcome_id: str
    description: str
    metric: str | None = None
    direction: Literal["increase", "decrease", "stabilize", "qualitative"] = "qualitative"
    magnitude_estimate: str | None = None
    epistemic_status: EpistemicStatus = EpistemicStatus.ASSUMPTION
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    assumption_ids: list[str] = Field(default_factory=list)


class CostItem(BaseModel):
    """Estimated cost associated with executing an intervention."""

    cost_id: str
    category: str
    description: str
    estimate: str | None = None
    epistemic_status: EpistemicStatus = EpistemicStatus.ASSUMPTION


class RiskItem(BaseModel):
    """Identified risk of an intervention."""

    risk_id: str
    description: str
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    likelihood: Literal["low", "medium", "high"] = "medium"
    mitigation: str | None = None
    epistemic_status: EpistemicStatus = EpistemicStatus.ASSUMPTION


class InterventionModel(BaseModel):
    """Structured intervention model separating evidence from assumptions."""

    intervention_id: str
    title: str
    description: str
    target_mechanism_id: str
    target_mechanism_summary: str = ""
    expected_outcomes: list[ExpectedOutcome] = Field(default_factory=list)
    costs: list[CostItem] = Field(default_factory=list)
    risks: list[RiskItem] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    assumptions: list[Assumption] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def _validate_outcome_evidence_links(self) -> InterventionModel:
        evidence_ids = {item.source_id for item in self.evidence}
        assumption_ids = {item.assumption_id for item in self.assumptions}
        for outcome in self.expected_outcomes:
            if (
                outcome.epistemic_status == EpistemicStatus.EVIDENCE
                and not outcome.supporting_evidence_ids
            ):
                raise ValueError(
                    f"Outcome '{outcome.outcome_id}' is marked as evidence but has no supporting_evidence_ids."
                )
            unknown_ev = set(outcome.supporting_evidence_ids) - evidence_ids
            if unknown_ev:
                raise ValueError(
                    f"Outcome '{outcome.outcome_id}' references unknown evidence IDs: {sorted(unknown_ev)}"
                )
            unknown_as = set(outcome.assumption_ids) - assumption_ids
            if unknown_as:
                raise ValueError(
                    f"Outcome '{outcome.outcome_id}' references unknown assumption IDs: {sorted(unknown_as)}"
                )
        return self

    def evidence_summary(self) -> list[EvidenceRef]:
        """Return all evidence items."""
        return list(self.evidence)

    def assumption_summary(self) -> list[Assumption]:
        """Return all declared assumptions."""
        return list(self.assumptions)

    def ungrounded_outcomes(self) -> list[ExpectedOutcome]:
        """Return outcomes that are not backed by evidence."""
        return [
            outcome
            for outcome in self.expected_outcomes
            if outcome.epistemic_status == EpistemicStatus.ASSUMPTION
        ]

    def epistemic_breakdown(self) -> dict[str, Any]:
        """Summarize counts of evidence vs assumptions across the intervention."""
        return {
            "evidence_count": len(self.evidence),
            "assumption_count": len(self.assumptions),
            "outcomes_grounded_in_evidence": sum(
                1 for o in self.expected_outcomes if o.epistemic_status == EpistemicStatus.EVIDENCE
            ),
            "outcomes_based_on_assumptions": sum(
                1
                for o in self.expected_outcomes
                if o.epistemic_status == EpistemicStatus.ASSUMPTION
            ),
            "costs_grounded_in_evidence": sum(
                1 for c in self.costs if c.epistemic_status == EpistemicStatus.EVIDENCE
            ),
            "costs_based_on_assumptions": sum(
                1 for c in self.costs if c.epistemic_status == EpistemicStatus.ASSUMPTION
            ),
            "risks_grounded_in_evidence": sum(
                1 for r in self.risks if r.epistemic_status == EpistemicStatus.EVIDENCE
            ),
            "risks_based_on_assumptions": sum(
                1 for r in self.risks if r.epistemic_status == EpistemicStatus.ASSUMPTION
            ),
        }
