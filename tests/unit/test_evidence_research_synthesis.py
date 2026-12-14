"""Unit tests for research synthesis (PR 3.5)."""

from packages.evidence.research_synthesis import (
    FindingCategory,
    ResearchSynthesisReport,
    synthesize_research,
)
from packages.evidence.synthesis import (
    CorroborationStatus,
    EvidenceStance,
    SourceEvidenceRecord,
)


def test_synthesize_research_separates_facts_interpretations_and_hypotheses() -> None:
    records = [
        SourceEvidenceRecord(
            source_id="src-1",
            claim_id="c-1",
            claim_text="Model latency dropped 25% after caching.",
            topic="latency",
            stance=EvidenceStance.SUPPORTS,
            confidence=0.9,
        ),
        SourceEvidenceRecord(
            source_id="src-2",
            claim_id="c-2",
            claim_text="Model latency dropped 22% in independent benchmark.",
            topic="latency",
            stance=EvidenceStance.SUPPORTS,
            confidence=0.8,
        ),
        SourceEvidenceRecord(
            source_id="src-3",
            claim_id="c-3",
            claim_text="Memory usage doubled under burst load.",
            topic="memory",
            stance=EvidenceStance.SUPPORTS,
            confidence=0.7,
        ),
    ]

    report = synthesize_research(records)
    assert isinstance(report, ResearchSynthesisReport)
    assert len(report.sourced_facts) == 3
    assert report.total_citations == 3
    assert len(report.interpretations) == 2
    # Only the single-source 'memory' topic generates a hypothesis & unanswered question
    assert len(report.hypotheses) == 1
    assert report.hypotheses[0].topic == "memory"
    assert len(report.unanswered_questions) == 1
    assert report.unanswered_questions[0].topic == "memory"
    assert FindingCategory.SOURCED_FACT.value == "sourced_fact"


def test_synthesize_research_preserves_contradictions_and_uncertainty() -> None:
    records = [
        SourceEvidenceRecord(
            source_id="src-a",
            claim_id="c-a",
            claim_text="Batching improves throughput.",
            topic="throughput",
            stance=EvidenceStance.SUPPORTS,
            confidence=0.8,
        ),
        SourceEvidenceRecord(
            source_id="src-b",
            claim_id="c-b",
            claim_text="Batching degrades throughput under small payloads.",
            topic="throughput",
            stance=EvidenceStance.REFUTES,
            confidence=0.6,
        ),
    ]

    report = synthesize_research(
        records, open_questions=["What payload size is the inflection point?"]
    )
    assert len(report.contradictions) == 1
    assert report.sourced_facts[0].corroboration_status == CorroborationStatus.CONTRADICTED
    assert report.overall_uncertainty == 0.3
    assert len(report.hypotheses) == 1
    assert len(report.unanswered_questions) == 2
    assert any("inflection point" in q.question for q in report.unanswered_questions)


def test_synthesize_research_empty_records() -> None:
    report = synthesize_research([])
    assert report.sourced_facts == []
    assert report.interpretations == []
    assert report.hypotheses == []
    assert report.contradictions == []
    assert report.unanswered_questions == []
    assert report.overall_uncertainty == 1.0
    assert report.total_citations == 0
