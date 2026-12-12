"""Unit tests for reproducible research report (PR 3.7)."""

from packages.evidence import (
    CandidateSource,
    CitationSpan,
    ClaimType,
    ContradictionRecord,
    EvidenceService,
    ExtractedClaim,
    InclusionExclusionCriteria,
    RetrievalVariability,
    SynthesisResult,
    TopicSynthesis,
    generate_research_report,
    render_report_markdown,
    verify_report_reproducibility,
)


def _sample_protocol_and_sources():
    service = EvidenceService()
    protocol = service.create_protocol(
        protocol_id="proto-3-7",
        title="Cache Coherence in Distributed Agents",
        research_question="Does semantic caching reduce token usage without accuracy loss?",
        domain="systems",
        search_strategy="arxiv AND (semantic cache OR distributed agent) [2022..2026]",
        criteria=InclusionExclusionCriteria(
            min_publication_year=2022, required_document_types=["paper"]
        ),
    )
    sources = [
        CandidateSource(
            source_id="src-1",
            title="Semantic Caching at Scale",
            document_type="paper",
            publication_year=2024,
            peer_reviewed=True,
        ),
        CandidateSource(
            source_id="src-2",
            title="Old Cache Study",
            document_type="paper",
            publication_year=2019,
            peer_reviewed=True,
        ),
        CandidateSource(
            source_id="src-3",
            title="Distributed Agent Memory",
            document_type="paper",
            publication_year=2025,
            peer_reviewed=True,
        ),
    ]
    return service, protocol, sources


def test_generate_research_report_structure_and_determinism():
    service, protocol, sources = _sample_protocol_and_sources()
    review = service.run_review(protocol, sources)

    claims = [
        ExtractedClaim(
            claim_id="c-1",
            source_id="src-1",
            text="Semantic caching reduced token usage by 42%.",
            claim_type=ClaimType.EMPIRICAL,
            confidence=0.9,
            citation=CitationSpan(
                source_id="src-1",
                start_char=0,
                end_char=44,
                line_start=1,
                line_end=1,
                matched_text="Semantic caching reduced token usage by 42%.",
                context_snippet="Semantic caching reduced token usage by 42%.",
            ),
        )
    ]
    synthesis = SynthesisResult(
        total_claims=1,
        total_contradictions=1,
        independent_corroboration_topics=0,
        repeated_reporting_only_topics=0,
        topics=[
            TopicSynthesis(
                topic="latency",
                corroboration_status="contradicted",
                total_claims=2,
                total_sources=2,
                independent_supporting_groups=1,
                independent_refuting_groups=1,
                repeated_reporting_count=0,
                supporting_source_ids=["src-1"],
                refuting_source_ids=["src-3"],
                contradictions=[
                    ContradictionRecord(
                        topic="latency",
                        supporting_claim_ids=["c-1"],
                        refuting_claim_ids=["c-2"],
                        supporting_source_ids=["src-1"],
                        refuting_source_ids=["src-3"],
                        description=(
                            "src-1 reports lower latency while src-3 reports tail-latency spikes."
                        ),
                    )
                ],
                duplicated_dataset_groups=[],
                dependent_citation_links=[],
            )
        ],
    )
    limitations = ["Only English-language preprints were screened."]

    r1 = generate_research_report(
        report_id="rep-1",
        protocol=protocol,
        review_output=review,
        candidate_sources=sources,
        search_date_start="2026-01-01",
        search_date_end="2026-01-15",
        claims=claims,
        synthesis=synthesis,
        limitations=limitations,
    )
    r2 = generate_research_report(
        report_id="rep-1",
        protocol=protocol,
        review_output=service.run_review(protocol, list(reversed(sources))),
        candidate_sources=list(reversed(sources)),
        search_date_start="2026-01-01",
        search_date_end="2026-01-15",
        claims=claims,
        synthesis=synthesis,
        limitations=limitations,
    )

    assert r1.source_set_hash == r2.source_set_hash
    assert r1.report_hash == r2.report_hash
    assert len(r1.sources) == 3
    assert sum(1 for s in r1.sources if s.included) == 2
    assert len(r1.claims) == 1
    assert len(r1.contradictions) == 1
    assert r1.limitations == limitations

    check = verify_report_reproducibility(r1, r2)
    assert check.reproduced is True
    assert check.within_declared_variability is True
    assert check.drift_ratio == 0.0


def test_verify_report_reproducibility_within_and_outside_variability():
    service, protocol, sources = _sample_protocol_and_sources()
    review1 = service.run_review(protocol, sources)
    r1 = generate_research_report(
        report_id="rep-1",
        protocol=protocol,
        review_output=review1,
        candidate_sources=sources,
        search_date_start="2026-01-01",
        search_date_end="2026-01-15",
        retrieval_variability=RetrievalVariability(
            max_source_drift_ratio=0.5,
            expected_deterministic=False,
            variability_notes="ArXiv index updates",
        ),
    )

    # Second run drops src-3 (1 of 2 included -> overlap 0.5, drift 0.5 <= 0.5)
    review2 = service.run_review(protocol, sources[:2])
    r2 = generate_research_report(
        report_id="rep-2",
        protocol=protocol,
        review_output=review2,
        candidate_sources=sources[:2],
        search_date_start="2026-01-01",
        search_date_end="2026-01-15",
    )
    check_ok = verify_report_reproducibility(r1, r2)
    assert check_ok.reproduced is False
    assert check_ok.drift_ratio == 0.5
    assert check_ok.within_declared_variability is True
    assert check_ok.missing_source_ids == ["src-3"]

    # Strict variability (0.0) should fail when drift is 0.5
    r1_strict = generate_research_report(
        report_id="rep-1-strict",
        protocol=protocol,
        review_output=review1,
        candidate_sources=sources,
        search_date_start="2026-01-01",
        search_date_end="2026-01-15",
        retrieval_variability=RetrievalVariability(max_source_drift_ratio=0.0),
    )
    check_fail = verify_report_reproducibility(r1_strict, r2)
    assert check_fail.within_declared_variability is False


def test_render_report_markdown():
    service, protocol, sources = _sample_protocol_and_sources()
    review = service.run_review(protocol, sources)
    report = generate_research_report(
        report_id="rep-md",
        protocol=protocol,
        review_output=review,
        candidate_sources=sources,
        search_date_start="2026-01-01",
        search_date_end="2026-01-15",
        limitations=["Small sample size."],
    )
    md = render_report_markdown(report)
    assert "# Cache Coherence in Distributed Agents" in md
    assert "## Search Strategy" in md
    assert "## Inclusion Criteria" in md
    assert "## Sources" in md
    assert "## Claims" in md
    assert "## Contradictions" in md
    assert "## Limitations" in md
    assert "Small sample size." in md
