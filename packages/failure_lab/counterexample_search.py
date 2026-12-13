"""Counterexample and alternative explanation search for FAILURE LAB (PR 4.3)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Sequence


class EvidenceDirection(str, Enum):
    """Whether an evidence item supports or contradicts a conclusion."""

    FOR = "for"
    AGAINST = "against"


@dataclass(frozen=True)
class EvidenceItem:
    """A piece of evidence evaluated for or against a conclusion."""

    evidence_id: str
    summary: str
    direction: EvidenceDirection
    source_id: str
    tags: tuple[str, ...] = ()
    confidence: float = 1.0


@dataclass(frozen=True)
class AlternativeExplanation:
    """A plausible alternative cause or explanation for observed findings."""

    explanation_id: str
    hypothesis: str
    plausibility: float
    supporting_evidence_ids: tuple[str, ...] = ()
    distinguishing_test: str | None = None


@dataclass(frozen=True)
class CounterexampleSearchReport:
    """Review report containing evidence for and against a conclusion plus alternatives."""

    conclusion_id: str
    conclusion_statement: str
    evidence_for: tuple[EvidenceItem, ...]
    evidence_against: tuple[EvidenceItem, ...]
    counterexamples: tuple[EvidenceItem, ...]
    alternative_explanations: tuple[AlternativeExplanation, ...]
    has_contradictory_evidence: bool
    balance_summary: str


class CounterexampleSearcher:
    """Searches an evidence pool for contradictory data, counterexamples, and alternatives."""

    def search(
        self,
        conclusion_id: str,
        conclusion_statement: str,
        evidence_pool: Sequence[EvidenceItem],
        candidate_alternatives: Sequence[AlternativeExplanation] = (),
        conclusion_tags: Sequence[str] = (),
    ) -> CounterexampleSearchReport:
        """Return a report with evidence for and against the conclusion and plausible alternatives."""
        tag_filter = {t.lower() for t in conclusion_tags}
        relevant: list[EvidenceItem] = []
        for item in evidence_pool:
            if not tag_filter or any(t.lower() in tag_filter for t in item.tags):
                relevant.append(item)

        evidence_for = tuple(
            item for item in relevant if item.direction == EvidenceDirection.FOR
        )
        evidence_against = tuple(
            item for item in relevant if item.direction == EvidenceDirection.AGAINST
        )

        plausible_alternatives = tuple(
            sorted(
                (alt for alt in candidate_alternatives if alt.plausibility > 0.0),
                key=lambda alt: alt.plausibility,
                reverse=True,
            )
        )

        has_contradictory = len(evidence_against) > 0
        balance_summary = (
            f"Found {len(evidence_for)} supporting and {len(evidence_against)} "
            f"contradictory evidence items, with {len(plausible_alternatives)} "
            f"plausible alternative explanations."
        )

        return CounterexampleSearchReport(
            conclusion_id=conclusion_id,
            conclusion_statement=conclusion_statement,
            evidence_for=evidence_for,
            evidence_against=evidence_against,
            counterexamples=evidence_against,
            alternative_explanations=plausible_alternatives,
            has_contradictory_evidence=has_contradictory,
            balance_summary=balance_summary,
        )
