"""Research synthesis separating sourced facts, interpretations, and hypotheses (PR 3.5)."""

from __future__ import annotations

from collections import defaultdict
from enum import Enum
from typing import Iterable

from pydantic import BaseModel, Field

from packages.evidence.synthesis import (
    ContradictionRecord,
    CorroborationStatus,
    EvidenceStance,
    SourceEvidenceRecord,
    synthesize_evidence,
)


class FindingCategory(str, Enum):
    """Epistemic category separating facts, interpretations, and hypotheses."""

    SOURCED_FACT = "sourced_fact"
    INTERPRETATION = "interpretation"
    HYPOTHESIS = "hypothesis"


class CitationRef(BaseModel):
    """Citation reference linking a finding to its underlying source and claim."""

    source_id: str
    claim_id: str
    quote: str | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class SourcedFact(BaseModel):
    """A directly sourced factual claim with explicit citations and uncertainty."""

    fact_id: str
    statement: str
    topic: str
    citations: list[CitationRef] = Field(default_factory=list)
    corroboration_status: CorroborationStatus
    uncertainty: float = Field(ge=0.0, le=1.0)


class Interpretation(BaseModel):
    """An analytical interpretation derived from one or more sourced facts."""

    interpretation_id: str
    statement: str
    topic: str
    supporting_fact_ids: list[str] = Field(default_factory=list)
    uncertainty: float = Field(ge=0.0, le=1.0)
    rationale: str


class Hypothesis(BaseModel):
    """A testable hypothesis formed where evidence is incomplete or contradicted."""

    hypothesis_id: str
    statement: str
    topic: str
    basis_fact_ids: list[str] = Field(default_factory=list)
    uncertainty: float = Field(ge=0.0, le=1.0)
    testable_question: str


class UnansweredQuestion(BaseModel):
    """An open question identified from contradictions, gaps, or low-corroboration topics."""

    question_id: str
    topic: str
    question: str
    reason: str
    related_claim_ids: list[str] = Field(default_factory=list)


class ResearchSynthesisReport(BaseModel):
    """Structured research synthesis separating facts, interpretations, and hypotheses."""

    sourced_facts: list[SourcedFact] = Field(default_factory=list)
    interpretations: list[Interpretation] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    contradictions: list[ContradictionRecord] = Field(default_factory=list)
    unanswered_questions: list[UnansweredQuestion] = Field(default_factory=list)
    overall_uncertainty: float = Field(default=0.0, ge=0.0, le=1.0)
    total_citations: int = Field(default=0, ge=0)


def synthesize_research(
    records: Iterable[SourceEvidenceRecord],
    open_questions: Iterable[str] | None = None,
) -> ResearchSynthesisReport:
    """Produce structured research findings with citations, contradictions, uncertainty, and open questions."""
    all_records = list(records)
    synthesis = synthesize_evidence(all_records)

    by_topic: dict[str, list[SourceEvidenceRecord]] = defaultdict(list)
    for rec in all_records:
        topic_key = rec.topic.strip() or "unspecified"
        by_topic[topic_key].append(rec)

    topic_status = {t.topic: t.corroboration_status for t in synthesis.topics}
    all_contradictions: list[ContradictionRecord] = []
    for t in synthesis.topics:
        all_contradictions.extend(t.contradictions)

    sourced_facts: list[SourcedFact] = []
    interpretations: list[Interpretation] = []
    hypotheses: list[Hypothesis] = []
    unanswered_questions: list[UnansweredQuestion] = []

    fact_idx = 0
    interp_idx = 0
    hyp_idx = 0
    q_idx = 0

    for topic, topic_records in sorted(by_topic.items()):
        status = topic_status.get(topic, CorroborationStatus.INCONCLUSIVE)
        topic_fact_ids: list[str] = []

        for rec in topic_records:
            fact_idx += 1
            fid = f"fact-{fact_idx}"
            topic_fact_ids.append(fid)
            sourced_facts.append(
                SourcedFact(
                    fact_id=fid,
                    statement=rec.claim_text,
                    topic=topic,
                    citations=[
                        CitationRef(
                            source_id=rec.source_id,
                            claim_id=rec.claim_id,
                            quote=rec.claim_text,
                            confidence=rec.confidence,
                        )
                    ],
                    corroboration_status=status,
                    uncertainty=round(1.0 - rec.confidence, 4),
                )
            )

        avg_conf = sum(r.confidence for r in topic_records) / len(topic_records)
        topic_uncertainty = round(1.0 - avg_conf, 4)
        claim_ids = [r.claim_id for r in topic_records]

        interp_idx += 1
        interpretations.append(
            Interpretation(
                interpretation_id=f"interp-{interp_idx}",
                statement=(
                    f"Evidence for '{topic}' is {status.value.replace('_', ' ')} "
                    f"across {len(topic_records)} claim(s)."
                ),
                topic=topic,
                supporting_fact_ids=topic_fact_ids,
                uncertainty=topic_uncertainty,
                rationale=f"Derived from {len(topic_records)} sourced fact(s) with status={status.value}.",
            )
        )

        if status in {
            CorroborationStatus.CONTRADICTED,
            CorroborationStatus.SINGLE_SOURCE,
            CorroborationStatus.REPEATED_REPORTING_ONLY,
            CorroborationStatus.INCONCLUSIVE,
        }:
            hyp_idx += 1
            testable_q = (
                f"What independent evidence resolves the {status.value.replace('_', ' ')} "
                f"findings for '{topic}'?"
            )
            hypotheses.append(
                Hypothesis(
                    hypothesis_id=f"hyp-{hyp_idx}",
                    statement=(
                        f"Additional independent sources will clarify '{topic}' "
                        f"(currently {status.value.replace('_', ' ')})."
                    ),
                    topic=topic,
                    basis_fact_ids=topic_fact_ids,
                    uncertainty=max(topic_uncertainty, 0.5),
                    testable_question=testable_q,
                )
            )
            q_idx += 1
            unanswered_questions.append(
                UnansweredQuestion(
                    question_id=f"uq-{q_idx}",
                    topic=topic,
                    question=testable_q,
                    reason=f"Topic status is {status.value}.",
                    related_claim_ids=claim_ids,
                )
            )

    for q_text in open_questions or []:
        cleaned = q_text.strip()
        if cleaned:
            q_idx += 1
            unanswered_questions.append(
                UnansweredQuestion(
                    question_id=f"uq-{q_idx}",
                    topic="general",
                    question=cleaned,
                    reason="Explicitly raised open question.",
                )
            )

    overall_uncertainty = (
        round(sum(f.uncertainty for f in sourced_facts) / len(sourced_facts), 4)
        if sourced_facts
        else 1.0
    )
    total_citations = sum(len(f.citations) for f in sourced_facts)

    return ResearchSynthesisReport(
        sourced_facts=sourced_facts,
        interpretations=interpretations,
        hypotheses=hypotheses,
        contradictions=all_contradictions,
        unanswered_questions=unanswered_questions,
        overall_uncertainty=overall_uncertainty,
        total_citations=total_citations,
    )
