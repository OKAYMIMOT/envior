"""Counterexample and alternative explanation search for FAILURE LAB (PR 4.3 / PR 7.2)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Sequence


class EvidenceDirection(str, Enum):
    """Whether an evidence item supports or contradicts a conclusion."""

    FOR = "for"
    AGAINST = "against"


class TargetType(str, Enum):
    """What a counterexample contradicts: a claim, mechanism, or intervention assumption."""

    CLAIM = "claim"
    MECHANISM = "mechanism"
    INTERVENTION_ASSUMPTION = "intervention_assumption"


@dataclass(frozen=True)
class SourceProvenance:
    """Source provenance metadata retained by counterexamples."""

    source_id: str
    source_uri: str | None = None
    source_title: str | None = None
    excerpt: str | None = None
    retrieved_at: str | None = None
    commit_or_version: str | None = None

    def __post_init__(self) -> None:
        if not self.source_id.strip():
            raise ValueError("source_id must not be empty")


@dataclass(frozen=True)
class CounterexampleCase:
    """A concrete case that contradicts a claim, mechanism, or intervention assumption."""

    case_id: str
    target_type: TargetType
    target_id: str
    summary: str
    context: str
    provenance: SourceProvenance
    contradiction_strength: float = 1.0
    tags: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.context.strip():
            raise ValueError("CounterexampleCase must retain non-empty context")
        if not 0.0 <= self.contradiction_strength <= 1.0:
            raise ValueError("contradiction_strength must be between 0.0 and 1.0")


@dataclass(frozen=True)
class CounterexampleCaseReport:
    """Report of counterexample cases contradicting a claim, mechanism, or assumption."""

    target_id: str
    target_type: TargetType
    target_statement: str
    counterexamples: tuple[CounterexampleCase, ...]
    has_counterexamples: bool
    summary: str


@dataclass(frozen=True)
class EvidenceItem:
    """A piece of evidence evaluated for or against a conclusion."""

    evidence_id: str
    summary: str
    direction: EvidenceDirection
    source_id: str
    tags: tuple[str, ...] = ()
    confidence: float = 1.0
    context: str = ""
    provenance: SourceProvenance | None = None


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

    def search_cases(
        self,
        target_id: str,
        target_type: TargetType,
        target_statement: str,
        case_pool: Sequence[CounterexampleCase],
        tags: Sequence[str] = (),
        min_strength: float = 0.0,
    ) -> CounterexampleCaseReport:
        """Search for counterexample cases contradicting a claim, mechanism, or assumption."""
        tag_filter = {t.lower() for t in tags}
        matched: list[CounterexampleCase] = []
        for case in case_pool:
            if case.target_type != target_type:
                continue
            if case.target_id and case.target_id != target_id:
                continue
            if case.contradiction_strength < min_strength:
                continue
            if tag_filter and not any(t.lower() in tag_filter for t in case.tags):
                continue
            matched.append(case)

        sorted_cases = tuple(
            sorted(matched, key=lambda c: c.contradiction_strength, reverse=True)
        )
        has_counterexamples = len(sorted_cases) > 0
        summary = (
            f"Found {len(sorted_cases)} counterexample case(s) contradicting "
            f"{target_type.value} '{target_id}'."
        )
        return CounterexampleCaseReport(
            target_id=target_id,
            target_type=target_type,
            target_statement=target_statement,
            counterexamples=sorted_cases,
            has_counterexamples=has_counterexamples,
            summary=summary,
        )
