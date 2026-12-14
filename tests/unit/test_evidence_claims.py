"""Unit tests for EVIDENCE claim extraction and citation localization (PR 3.3)."""

from packages.evidence import (
    ClaimExtractor,
    ClaimType,
    SourceDocument,
    extract_claims,
    localize_citation,
)


def test_localize_citation_exact_and_line_numbers() -> None:
    doc = SourceDocument(
        source_id="src-1",
        title="Sample Paper",
        text="Line one intro.\nThe treatment reduced errors by 42% in trials.\nLine three outro.",
    )

    span = localize_citation("The treatment reduced errors by 42% in trials.", doc)
    assert span is not None
    assert span.source_id == "src-1"
    assert span.match_type == "exact"
    assert span.confidence == 1.0
    assert span.line_start == 2
    assert span.line_end == 2
    assert (
        doc.text[span.start_char : span.end_char]
        == "The treatment reduced errors by 42% in trials."
    )
    assert "Line one intro." in span.context_snippet


def test_localize_citation_case_insensitive_and_normalized() -> None:
    doc = SourceDocument(
        source_id="src-2",
        text="First line.\nWe observed   significant\nimprovements in latency.",
    )

    ci_span = localize_citation("first line.", doc)
    assert ci_span is not None
    assert ci_span.match_type == "case_insensitive"
    assert ci_span.confidence == 0.95
    assert ci_span.line_start == 1

    norm_span = localize_citation("We observed significant improvements in latency.", doc)
    assert norm_span is not None
    assert norm_span.match_type == "normalized"
    assert norm_span.confidence == 0.85
    assert norm_span.line_start == 2
    assert norm_span.line_end == 3

    missing = localize_citation("This sentence does not exist.", doc)
    assert missing is None


def test_extract_claims_classifies_and_localizes() -> None:
    doc = SourceDocument(
        source_id="src-3",
        text=(
            "Why does this matter? "
            "In our cohort (n = 120), accuracy improved by 18.5% with p < 0.01. "
            "Caching reduces tail latency under heavy load. "
            "We observed that batching stabilizes throughput. "
            "We propose a two-stage verification pipeline. "
            "Services must validate all external inputs."
        ),
    )

    result = extract_claims(doc)
    assert result.source_id == "src-3"
    assert result.total_sentences == 6
    # Question "Why does this matter?" should be filtered out (< 0.3 confidence)
    assert len(result.claims) == 5
    assert result.localized_count == 5

    types = [c.claim_type for c in result.claims]
    assert types == [
        ClaimType.STATISTICAL,
        ClaimType.CAUSAL,
        ClaimType.EMPIRICAL,
        ClaimType.METHODOLOGICAL,
        ClaimType.NORMATIVE,
    ]
    assert "18.5%" in result.claims[0].entities_or_metrics
    assert all(c.citation is not None for c in result.claims)


def test_claim_extractor_batch_and_determinism() -> None:
    docs = [
        SourceDocument(source_id="d1", text="Latency dropped by 30% after indexing."),
        SourceDocument(source_id="d2", text="We propose a lightweight index."),
    ]
    extractor = ClaimExtractor()
    r1 = extractor.extract_batch(docs)
    r2 = extractor.extract_batch(docs)

    assert len(r1) == 2
    assert r1[0].claims[0].claim_id == r2[0].claims[0].claim_id
    assert r1[1].claims[0].claim_id == r2[1].claims[0].claim_id


def test_claim_extraction_retains_scope_dates_geography_qualifiers_and_provenance() -> None:
    doc = SourceDocument(
        source_id="src-pr31",
        title="Regional Energy Report",
        url="https://example.org/report-2024",
        text=(
            "In January 2024, solar adoption in California increased by approximately 18% "
            "and may reduce peak grid load in some cases."
        ),
    )

    result = extract_claims(doc)
    assert len(result.claims) == 1
    claim = result.claims[0]

    assert claim.citation is not None
    assert claim.citation.source_id == "src-pr31"
    assert "January 2024" in claim.dates
    assert "California" in claim.geography
    assert "approximately" in claim.qualifiers
    assert "may" in claim.qualifiers
    assert "in some cases" in claim.qualifiers
    assert claim.extraction_provenance is not None
    assert claim.extraction_provenance.source_url == "https://example.org/report-2024"
    assert claim.extraction_provenance.extractor == "envior.evidence.claims.ClaimExtractor"
    assert claim.extraction_provenance.extracted_at
