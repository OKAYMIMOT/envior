"""Unit tests for FAILURE LAB counterexample and alternative explanation search (PR 4.3)."""

from packages.failure_lab import (
    AlternativeExplanation,
    CounterexampleSearcher,
    EvidenceDirection,
    EvidenceItem,
)


def test_search_reports_evidence_for_and_against_conclusion() -> None:
    searcher = CounterexampleSearcher()
    evidence_pool = [
        EvidenceItem(
            evidence_id="ev-1",
            summary="Cache hit rate improved latency by 35% in benchmark A.",
            direction=EvidenceDirection.FOR,
            source_id="src-1",
            tags=("caching", "latency"),
        ),
        EvidenceItem(
            evidence_id="ev-2",
            summary="Tail latency regressed by 18% under cold-cache bursts.",
            direction=EvidenceDirection.AGAINST,
            source_id="src-2",
            tags=("caching", "latency"),
        ),
        EvidenceItem(
            evidence_id="ev-3",
            summary="Unrelated UI rendering metric.",
            direction=EvidenceDirection.FOR,
            source_id="src-3",
            tags=("frontend",),
        ),
    ]
    alternatives = [
        AlternativeExplanation(
            explanation_id="alt-1",
            hypothesis="Warm-up period differences caused the apparent speedup.",
            plausibility=0.75,
            supporting_evidence_ids=("ev-2",),
            distinguishing_test="Run cold-start and steady-state benchmarks separately.",
        ),
        AlternativeExplanation(
            explanation_id="alt-2",
            hypothesis="Zero-plausibility noise hypothesis.",
            plausibility=0.0,
        ),
    ]

    report = searcher.search(
        conclusion_id="conc-1",
        conclusion_statement="Caching consistently reduces latency.",
        evidence_pool=evidence_pool,
        candidate_alternatives=alternatives,
        conclusion_tags=("caching",),
    )

    assert len(report.evidence_for) == 1
    assert report.evidence_for[0].evidence_id == "ev-1"
    assert len(report.evidence_against) == 1
    assert report.evidence_against[0].evidence_id == "ev-2"
    assert report.counterexamples == report.evidence_against
    assert report.has_contradictory_evidence is True
    assert len(report.alternative_explanations) == 1
    assert report.alternative_explanations[0].explanation_id == "alt-1"
    assert "1 supporting and 1 contradictory" in report.balance_summary


def test_search_without_contradictory_evidence_or_tag_filter() -> None:
    searcher = CounterexampleSearcher()
    evidence_pool = [
        EvidenceItem(
            evidence_id="ev-10",
            summary="Deterministic pass across all 100 seeds.",
            direction=EvidenceDirection.FOR,
            source_id="src-10",
        ),
    ]

    report = searcher.search(
        conclusion_id="conc-2",
        conclusion_statement="Algorithm converges reliably.",
        evidence_pool=evidence_pool,
    )

    assert len(report.evidence_for) == 1
    assert len(report.evidence_against) == 0
    assert report.has_contradictory_evidence is False
    assert report.alternative_explanations == ()


def test_search_sorts_alternatives_by_plausibility_descending() -> None:
    searcher = CounterexampleSearcher()
    alternatives = [
        AlternativeExplanation(
            explanation_id="alt-low",
            hypothesis="Minor confounding variable.",
            plausibility=0.2,
        ),
        AlternativeExplanation(
            explanation_id="alt-high",
            hypothesis="Batch size difference explains the effect.",
            plausibility=0.85,
        ),
    ]

    report = searcher.search(
        conclusion_id="conc-3",
        conclusion_statement="New optimizer is faster.",
        evidence_pool=(),
        candidate_alternatives=alternatives,
    )

    assert [a.explanation_id for a in report.alternative_explanations] == [
        "alt-high",
        "alt-low",
    ]


def test_search_cases_retains_context_and_provenance() -> None:
    from packages.failure_lab.counterexample_search import (
        CounterexampleCase,
        SourceProvenance,
        TargetType,
    )

    searcher = CounterexampleSearcher()
    prov = SourceProvenance(
        source_id="src-paper-42",
        source_uri="https://example.org/paper/42",
        source_title="Replication Study 2026",
        excerpt="Effect disappeared under high-load conditions.",
        commit_or_version="v1.2.0",
    )
    case_pool = [
        CounterexampleCase(
            case_id="ce-1",
            target_type=TargetType.MECHANISM,
            target_id="mech-1",
            summary="Caching fails to reduce latency when cache invalidation spikes.",
            context="Observed in production cluster with >10k writes/sec.",
            provenance=prov,
            contradiction_strength=0.9,
            tags=("latency", "caching"),
            conditions=("write_rate > 10000/s",),
        ),
        CounterexampleCase(
            case_id="ce-2",
            target_type=TargetType.CLAIM,
            target_id="claim-9",
            summary="Unrelated claim counterexample.",
            context="Different subsystem.",
            provenance=SourceProvenance(source_id="src-other"),
            contradiction_strength=0.5,
        ),
    ]

    report = searcher.search_cases(
        target_id="mech-1",
        target_type=TargetType.MECHANISM,
        target_statement="Write-through caching always reduces p99 latency.",
        case_pool=case_pool,
        tags=("caching",),
        min_strength=0.5,
    )

    assert report.has_counterexamples is True
    assert len(report.counterexamples) == 1
    ce = report.counterexamples[0]
    assert ce.case_id == "ce-1"
    assert ce.context == "Observed in production cluster with >10k writes/sec."
    assert ce.provenance.source_id == "src-paper-42"
    assert ce.provenance.source_uri == "https://example.org/paper/42"
    assert ce.conditions == ("write_rate > 10000/s",)


def test_counterexample_case_requires_context_and_source_id() -> None:
    import pytest

    from packages.failure_lab.counterexample_search import (
        CounterexampleCase,
        SourceProvenance,
        TargetType,
    )

    with pytest.raises(ValueError, match="source_id"):
        SourceProvenance(source_id="   ")

    with pytest.raises(ValueError, match="context"):
        CounterexampleCase(
            case_id="ce-bad",
            target_type=TargetType.INTERVENTION_ASSUMPTION,
            target_id="int-1",
            summary="Missing context",
            context="  ",
            provenance=SourceProvenance(source_id="src-1"),
        )
