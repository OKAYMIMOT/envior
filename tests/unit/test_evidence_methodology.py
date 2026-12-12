"""Unit tests for PR 3.1: EVIDENCE service and review methodology."""

from packages.evidence import (
    CandidateSource,
    EvidenceGrade,
    EvidenceService,
    InclusionExclusionCriteria,
    ReviewStage,
    evaluate_source_inclusion,
    grade_source_evidence,
)


def test_inclusion_exclusion_criteria_filters_sources():
    criteria = InclusionExclusionCriteria(
        included_domains=["biomedical"],
        min_publication_year=2020,
        required_document_types=["paper"],
        require_peer_review=True,
    )

    valid = CandidateSource(
        source_id="src-1",
        title="RCT on Sleep",
        domain="biomedical",
        document_type="paper",
        publication_year=2023,
        peer_reviewed=True,
        study_design="randomized_controlled_trial",
        has_limitations_disclosed=True,
    )
    old_preprint = CandidateSource(
        source_id="src-2",
        title="Old Preprint",
        domain="biomedical",
        document_type="preprint",
        publication_year=2018,
        peer_reviewed=False,
    )

    d1 = evaluate_source_inclusion(valid, criteria)
    d2 = evaluate_source_inclusion(old_preprint, criteria)

    assert d1.included is True
    assert d1.reasons == ["meets_all_inclusion_criteria"]
    assert d2.included is False
    assert "publication_year_below_min:2018<2020" in d2.reasons
    assert "document_type_not_required:preprint" in d2.reasons
    assert "not_peer_reviewed" in d2.reasons


def test_domain_evidence_grading_and_downgrades():
    high_bio = CandidateSource(
        source_id="bio-1",
        title="Meta-analysis",
        domain="biomedical",
        peer_reviewed=True,
        study_design="meta_analysis",
        has_limitations_disclosed=True,
    )
    downgraded_bio = CandidateSource(
        source_id="bio-2",
        title="RCT without limitations",
        domain="biomedical",
        peer_reviewed=False,
        study_design="randomized_controlled_trial",
        has_limitations_disclosed=False,
    )
    se_bench = CandidateSource(
        source_id="se-1",
        title="Compiler Benchmark",
        domain="software_engineering",
        peer_reviewed=False,
        study_design="benchmark_study",
        has_limitations_disclosed=True,
    )

    g1 = grade_source_evidence(high_bio)
    g2 = grade_source_evidence(downgraded_bio)
    g3 = grade_source_evidence(se_bench)

    assert g1.grade == EvidenceGrade.HIGH
    assert g1.downgrade_factors == []

    assert g2.grade == EvidenceGrade.LOW
    assert "not_peer_reviewed" in g2.downgrade_factors
    assert "limitations_not_disclosed" in g2.downgrade_factors

    assert g3.grade == EvidenceGrade.HIGH


def test_evidence_service_reproducible_review():
    service = EvidenceService()
    protocol = service.create_protocol(
        protocol_id="prot-3-1",
        title="LLM Code Review Evidence",
        research_question="Do automated reviews reduce defect escape rate?",
        domain="software_engineering",
        search_strategy="ACM + IEEE 2021-2026",
        criteria=InclusionExclusionCriteria(
            included_domains=["software_engineering"],
            min_publication_year=2021,
        ),
    )

    sources = [
        CandidateSource(
            source_id="s-b",
            title="Benchmark Study",
            domain="software_engineering",
            publication_year=2024,
            study_design="benchmark_study",
            has_limitations_disclosed=True,
        ),
        CandidateSource(
            source_id="s-a",
            title="Out of Scope Bio",
            domain="biomedical",
            publication_year=2024,
        ),
    ]

    out1 = service.run_review(protocol, sources)
    out2 = service.run_review(protocol, list(reversed(sources)))

    assert out1.stage == ReviewStage.EVIDENCE_GRADING
    assert out1.total_screened == 2
    assert len(out1.included_sources) == 1
    assert len(out1.excluded_sources) == 1
    assert out1.graded_evidence[0].grade == EvidenceGrade.HIGH
    assert out1.reproducible_hash == out2.reproducible_hash
