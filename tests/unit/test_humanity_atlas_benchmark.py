"""Unit tests for HUMANITY ATLAS benchmark (PR 7.7)."""

from packages.humanity_atlas import (
    BenchmarkGapClassification,
    CommunityFeedbackEntry,
    ConsentRecord,
    ConsentScope,
    CoverageGapClaim,
    DataCompleteness,
    FeedbackAction,
    FeedbackProvenance,
    FeedbackTargetType,
    GeographicResolution,
    HumanityAtlasBenchmark,
    MeasureUnit,
    ReferenceDatasetRecord,
    ReviewerRole,
    ServiceAvailabilityPoint,
    ServiceCategory,
    SourceFreshnessStatus,
    UncertaintyLevel,
)


def _point(region_id: str, count: int) -> ServiceAvailabilityPoint:
    return ServiceAvailabilityPoint(
        region_id=region_id,
        region_name=region_id,
        resolution=GeographicResolution.COUNTRY,
        service_category=ServiceCategory.OUTPATIENT_CLINIC,
        available_capacity=float(count),
        estimated_need=10.0,
        measure_unit=MeasureUnit.INDIVIDUALS_SERVED,
        data_completeness=DataCompleteness(
            completeness_ratio=1.0, uncertainty_level=UncertaintyLevel.LOW
        ),
        source_id="src-1",
    )


def _claim(claim_id: str, region_id: str) -> CoverageGapClaim:
    return CoverageGapClaim(
        claim_id=claim_id,
        region_id=region_id,
        region_name=region_id,
        service_category=ServiceCategory.OUTPATIENT_CLINIC,
        measure_unit=MeasureUnit.INDIVIDUALS_SERVED,
        gap_magnitude=5.0,
        gap_ratio=0.5,
        severity="high",
        documented_measures=["facility_count"],
        coverage_limits=["partial_reporting"],
        uncertainty_level=UncertaintyLevel.MODERATE,
    )


def _freshness(source_id: str, is_stale: bool) -> SourceFreshnessStatus:
    return SourceFreshnessStatus(
        source_id=source_id,
        name=source_id,
        kind="public_dataset",
        update_frequency="monthly",
        last_updated_at="2026-01-01T00:00:00Z",
        age_hours=100.0 if is_stale else 1.0,
        is_stale=is_stale,
        coverage_regions=["county-a"],
        coverage_resolution="country",
        coverage_ratio=1.0,
        limitations=[],
    )


def _review(entry_id: str, target_id: str, action: FeedbackAction) -> CommunityFeedbackEntry:
    return CommunityFeedbackEntry(
        entry_id=entry_id,
        target_type=list(FeedbackTargetType)[0],
        target_id=target_id,
        action=action,
        summary="Expert field verification.",
        consent=ConsentRecord(
            consent_id=f"consent-{entry_id}",
            scope=list(ConsentScope)[0],
            granted_by="exp-1",
            granted_at="2026-01-01T00:00:00Z",
            granted=True,
        ),
        provenance=FeedbackProvenance(
            reviewer_id="exp-1",
            role=ReviewerRole.DOMAIN_EXPERT,
            geographic_region=target_id,
        ),
    )


def test_benchmark_detects_false_gaps_missed_gaps_and_missing_populations() -> None:
    bench = HumanityAtlasBenchmark()
    mapped_points = [
        _point("county-a", 10),  # matches ref
        _point("county-b", 2),  # undercounted (ref=10)
        # county-c missing completely
    ]
    gap_claims = [
        _claim("claim-a", "county-a"),  # false gap: ref says no gap
    ]
    reference_records = [
        ReferenceDatasetRecord(
            region_id="county-a",
            service_category=ServiceCategory.OUTPATIENT_CLINIC,
            expected_service_count=10,
            expected_population_covered=50000,
            reference_has_gap=False,
            source_name="HRSA-2026",
            reference_date="2026-01-01",
        ),
        ReferenceDatasetRecord(
            region_id="county-b",
            service_category=ServiceCategory.OUTPATIENT_CLINIC,
            expected_service_count=10,
            expected_population_covered=40000,
            reference_has_gap=True,  # missed gap: no mapped claim
            source_name="HRSA-2026",
            reference_date="2026-01-01",
        ),
        ReferenceDatasetRecord(
            region_id="county-c",
            service_category=ServiceCategory.OUTPATIENT_CLINIC,
            expected_service_count=5,
            expected_population_covered=25000,
            reference_has_gap=False,
            source_name="HRSA-2026",
            reference_date="2026-01-01",
        ),
    ]
    reviews = [
        _review("rev-1", "county-b", FeedbackAction.DISPUTE),
        _review("rev-2", "county-a", FeedbackAction.CONFIRM),
    ]

    report = bench.run_benchmark(
        benchmark_id="bench-7.7-01",
        geography_scope="state-x-counties",
        domain_scope="primary_care",
        mapped_points=mapped_points,
        gap_claims=gap_claims,
        reference_records=reference_records,
        freshness_statuses=[
            _freshness("s1", False),
            _freshness("s2", False),
            _freshness("s3", True),
            _freshness("s4", True),
        ],
        expert_reviews=reviews,
    )

    assert report.total_reference_regions == 3
    assert report.covered_reference_regions == 2
    assert report.coverage_recall == 0.6667
    assert report.false_gap_rate == 1.0
    assert report.reproducible_without_pii is True
    assert report.expert_review_alignment == 1.0

    assert report.freshness_summary.total_sources == 4
    assert report.freshness_summary.fresh_count == 2
    assert report.freshness_summary.stale_count == 2
    assert report.freshness_summary.fresh_ratio == 0.5

    classifications = {fg.region_id: fg.classification for fg in report.false_gaps}
    assert classifications["county-a"] == BenchmarkGapClassification.FALSE_GAP
    assert classifications["county-b"] == BenchmarkGapClassification.MISSED_GAP

    missing_by_region = {mp.region_id: mp for mp in report.missing_populations}
    assert "county-b" in missing_by_region
    assert missing_by_region["county-b"].flagged_by_expert_review is True
    assert missing_by_region["county-b"].undercount_ratio == 0.8
    assert "county-c" in missing_by_region
    assert missing_by_region["county-c"].undercount_ratio == 1.0


def test_benchmark_clean_match_no_gaps() -> None:
    bench = HumanityAtlasBenchmark()
    report = bench.run_benchmark(
        benchmark_id="bench-7.7-02",
        geography_scope="county-a",
        domain_scope="primary_care",
        mapped_points=[_point("county-a", 10)],
        gap_claims=[],
        reference_records=[
            ReferenceDatasetRecord(
                region_id="county-a",
                service_category=ServiceCategory.OUTPATIENT_CLINIC,
                expected_service_count=10,
                expected_population_covered=50000,
                reference_has_gap=False,
                source_name="HRSA-2026",
                reference_date="2026-01-01",
            )
        ],
        freshness_statuses=[_freshness("s1", False)],
    )

    assert report.coverage_recall == 1.0
    assert report.false_gap_rate == 0.0
    assert report.false_gaps == []
    assert report.missing_populations == []
    assert report.freshness_summary.fresh_ratio == 1.0
