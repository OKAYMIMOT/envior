"""Opportunity Portfolio service for Discovery Network / Foundry UI (PR 19.11).

Supports alternative comparisons, risk tracking, evidence quality assessment,
prioritization, and portfolio decisions while surfacing uncertainty caveats.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class EvidenceQuality(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INSUFFICIENT = "insufficient"


class DecisionStatus(StrEnum):
    PROPOSED = "proposed"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    DEFERRED = "deferred"
    REJECTED = "rejected"


@dataclass
class RiskItem:
    id: str
    description: str
    severity: str  # low, medium, high, critical
    likelihood: str  # low, medium, high
    mitigation: str | None = None
    evidence_refs: list[str] = field(default_factory=list)


@dataclass
class OpportunityAlternative:
    id: str
    title: str
    description: str
    expected_impact: float  # 0.0 to 10.0
    effort_score: float  # 1.0 to 10.0
    confidence: float  # 0.0 to 1.0
    evidence_quality: EvidenceQuality = EvidenceQuality.LOW
    evidence_refs: list[str] = field(default_factory=list)
    uncertainty_notes: str = "Outcome is not predictive without supporting evidence."
    risks: list[RiskItem] = field(default_factory=list)

    def value_effort_ratio(self) -> float:
        return round(self.expected_impact / max(self.effort_score, 0.1), 3)


@dataclass
class PortfolioDecision:
    opportunity_id: str
    chosen_alternative_id: str | None
    status: DecisionStatus
    rationale: str
    decided_by: str
    evidence_refs: list[str] = field(default_factory=list)


@dataclass
class OpportunityPortfolioItem:
    id: str
    title: str
    problem_statement: str
    priority_score: float
    alternatives: list[OpportunityAlternative] = field(default_factory=list)
    risks: list[RiskItem] = field(default_factory=list)
    evidence_quality: EvidenceQuality = EvidenceQuality.LOW
    uncertainty_caveat: str = (
        "Candidate opportunities and scenarios are not predictive without verified evidence."
    )
    decision: PortfolioDecision | None = None


class OpportunityPortfolioService:
    """Manages opportunity comparisons, risks, evidence quality, prioritization, and decisions."""

    def __init__(self) -> None:
        self._opportunities: dict[str, OpportunityPortfolioItem] = {}

    def add_opportunity(self, item: OpportunityPortfolioItem) -> OpportunityPortfolioItem:
        self._opportunities[item.id] = item
        return item

    def get_opportunity(self, opportunity_id: str) -> OpportunityPortfolioItem | None:
        return self._opportunities.get(opportunity_id)

    def compare_alternatives(self, opportunity_id: str) -> dict[str, object]:
        item = self._opportunities.get(opportunity_id)
        if item is None:
            raise KeyError(f"Opportunity not found: {opportunity_id}")

        ranked = sorted(
            item.alternatives,
            key=lambda alt: (alt.value_effort_ratio(), alt.confidence),
            reverse=True,
        )
        return {
            "opportunity_id": item.id,
            "title": item.title,
            "evidence_quality": item.evidence_quality.value,
            "uncertainty_caveat": item.uncertainty_caveat,
            "alternatives": [
                {
                    "id": alt.id,
                    "title": alt.title,
                    "expected_impact": alt.expected_impact,
                    "effort_score": alt.effort_score,
                    "value_effort_ratio": alt.value_effort_ratio(),
                    "confidence": alt.confidence,
                    "evidence_quality": alt.evidence_quality.value,
                    "evidence_count": len(alt.evidence_refs),
                    "risk_count": len(alt.risks),
                    "uncertainty_notes": alt.uncertainty_notes,
                }
                for alt in ranked
            ],
        }

    def prioritize_opportunities(self) -> list[OpportunityPortfolioItem]:
        quality_weight = {
            EvidenceQuality.HIGH: 4,
            EvidenceQuality.MEDIUM: 3,
            EvidenceQuality.LOW: 2,
            EvidenceQuality.INSUFFICIENT: 1,
        }
        return sorted(
            self._opportunities.values(),
            key=lambda opp: (opp.priority_score, quality_weight[opp.evidence_quality]),
            reverse=True,
        )

    def record_decision(
        self,
        opportunity_id: str,
        chosen_alternative_id: str | None,
        status: DecisionStatus,
        rationale: str,
        decided_by: str,
        evidence_refs: list[str] | None = None,
    ) -> PortfolioDecision:
        item = self._opportunities.get(opportunity_id)
        if item is None:
            raise KeyError(f"Opportunity not found: {opportunity_id}")

        if chosen_alternative_id is not None:
            alt_ids = {alt.id for alt in item.alternatives}
            if chosen_alternative_id not in alt_ids:
                raise ValueError(
                    f"Alternative {chosen_alternative_id} not found in opportunity {opportunity_id}"
                )

        decision = PortfolioDecision(
            opportunity_id=opportunity_id,
            chosen_alternative_id=chosen_alternative_id,
            status=status,
            rationale=rationale,
            decided_by=decided_by,
            evidence_refs=evidence_refs or [],
        )
        item.decision = decision
        return decision

    def get_portfolio_summary(self) -> dict[str, object]:
        status_counts: dict[str, int] = {s.value: 0 for s in DecisionStatus}
        evidence_counts: dict[str, int] = {q.value: 0 for q in EvidenceQuality}

        for opp in self._opportunities.values():
            evidence_counts[opp.evidence_quality.value] += 1
            if opp.decision is not None:
                status_counts[opp.decision.status.value] += 1
            else:
                status_counts[DecisionStatus.PROPOSED.value] += 1

        prioritized = self.prioritize_opportunities()
        return {
            "total_opportunities": len(self._opportunities),
            "decision_status_counts": status_counts,
            "evidence_quality_counts": evidence_counts,
            "top_priorities": [
                {
                    "id": opp.id,
                    "title": opp.title,
                    "priority_score": opp.priority_score,
                    "evidence_quality": opp.evidence_quality.value,
                }
                for opp in prioritized[:5]
            ],
        }
