"""Unit tests for transparent source-quality assessment (PR 3.3)."""

from datetime import date

from packages.evidence.source_quality import (
    ConflictOfInterestStatus,
    DirectnessLevel,
    FactorLevel,
    SourceAuthorityType,
    SourceQualityInput,
    assess_source_quality,
    assess_sources_quality,
)


def test_high_quality_primary_peer_reviewed_source():
    src = SourceQualityInput(
        source_id="src-1",
        title="Randomized Trial of X",
        authority_type=SourceAuthorityType.PEER_REVIEWED,
        publisher="Nature",
        peer_reviewed=True,
        methodology_described=True,
        methodology_notes="Double-blind RCT with n=500.",
        published_date=date(2026, 6, 1),
        coi_status=ConflictOfInterestStatus.NONE_DISCLOSED,
        directness=DirectnessLevel.PRIMARY,
        stated_limitations=("Single-country cohort", "Short follow-up"),
    )
    res = assess_source_quality(src, reference_date=date(2026, 12, 1))

    assert res.is_opaque_score_omitted is True
    factors = res.factors()
    assert set(factors.keys()) == {
        "authority",
        "methodology",
        "recency",
        "conflicts_of_interest",
        "directness",
        "limitations",
    }
    assert all(f.level == FactorLevel.STRONG for f in factors.values())
    assert len(res.strengths) == 6
    assert res.concerns == ()


def test_low_quality_source_surfaces_transparent_concerns():
    src = SourceQualityInput(
        source_id="src-2",
        authority_type=SourceAuthorityType.SOCIAL_OR_FORUM,
        peer_reviewed=False,
        methodology_described=False,
        published_date=None,
        coi_status=ConflictOfInterestStatus.UNDISCLOSED_SUSPECTED,
        directness=DirectnessLevel.TERTIARY,
        stated_limitations=(),
    )
    res = assess_source_quality(src, reference_date=date(2026, 12, 1))

    assert res.authority.level == FactorLevel.INSUFFICIENT
    assert res.methodology.level == FactorLevel.INSUFFICIENT
    assert res.recency.level == FactorLevel.UNKNOWN
    assert res.conflicts_of_interest.level == FactorLevel.INSUFFICIENT
    assert res.directness.level == FactorLevel.WEAK
    assert res.limitations.level == FactorLevel.WEAK
    assert len(res.concerns) >= 6


def test_recency_windows_and_future_date():
    ref = date(2026, 12, 1)
    adequate = assess_source_quality(
        SourceQualityInput(source_id="s-adeq", published_date=date(2024, 1, 1)),
        reference_date=ref,
    )
    old = assess_source_quality(
        SourceQualityInput(source_id="s-old", published_date=date(2015, 1, 1)),
        reference_date=ref,
    )
    future = assess_source_quality(
        SourceQualityInput(source_id="s-fut", published_date=date(2027, 1, 1)),
        reference_date=ref,
    )

    assert adequate.recency.level == FactorLevel.ADEQUATE
    assert old.recency.level == FactorLevel.WEAK
    assert future.recency.level == FactorLevel.UNKNOWN


def test_assess_sources_quality_preserves_order():
    sources = [
        SourceQualityInput(
            source_id="a",
            authority_type=SourceAuthorityType.GOVERNMENT_OR_STANDARDS,
        ),
        SourceQualityInput(
            source_id="b",
            authority_type=SourceAuthorityType.BLOG_OR_OPINION,
        ),
    ]
    results = assess_sources_quality(sources, reference_date=date(2026, 12, 1))
    assert [r.source_id for r in results] == ["a", "b"]
    assert results[0].authority.level == FactorLevel.STRONG
    assert results[1].authority.level == FactorLevel.WEAK
