"""Unit tests for HUMANITY ATLAS geographic coverage and gap analysis (PR 7.4)."""

from packages.humanity_atlas import (
    AccessConstraint,
    AccessConstraintType,
    DataCompleteness,
    GeographicCoverage,
    GeographicCoverageAnalyzer,
    GeographicResolution,
    MeasureUnit,
    ServiceAvailabilityPoint,
    ServiceCategory,
    UncertaintyLevel,
)


def test_analyze_region_traces_measures_and_coverage_limits() -> None:
    analyzer = GeographicCoverageAnalyzer()
    point = ServiceAvailabilityPoint(
        region_id="county-001",
        region_name="Example County",
        resolution=GeographicResolution.COUNTY_DISTRICT,
        service_category=ServiceCategory.OUTPATIENT_CLINIC,
        available_capacity=20.0,
        estimated_need=50.0,
        measure_unit=MeasureUnit.INDIVIDUALS_SERVED,
        source_id="src-hrsa-2026",
        access_constraints=[
            AccessConstraint(
                constraint_type=AccessConstraintType.TRANSPORT,
                description="Limited rural transit routes",
                severity=0.8,
                documented_source="county-transit-survey-2026",
            )
        ],
        data_completeness=DataCompleteness(
            completeness_ratio=0.75,
            missing_fields=["mobile_clinic_hours"],
            uncertainty_level=UncertaintyLevel.MODERATE,
            uncertainty_notes="Mobile clinic schedules not reported",
        ),
    )
    coverage = GeographicCoverage(
        regions=["county-001"],
        resolution=GeographicResolution.COUNTY_DISTRICT,
        coverage_ratio=0.85,
        notes="Excludes informal mutual-aid clinics",
    )

    claim = analyzer.analyze_region(point, coverage=coverage)

    assert claim.gap_magnitude == 30.0
    assert claim.gap_ratio == 0.6
    assert claim.severity == "critical"
    assert any(
        "unit=individuals_served" in m and "src-hrsa-2026" in m for m in claim.documented_measures
    )
    assert any("Excludes informal mutual-aid clinics" in lim for lim in claim.coverage_limits)
    assert "mobile_clinic_hours" in claim.missing_data_summary
    assert claim.uncertainty_level == UncertaintyLevel.MODERATE


def test_analyze_batch_handles_no_gap_and_high_constraint() -> None:
    analyzer = GeographicCoverageAnalyzer()
    points = [
        ServiceAvailabilityPoint(
            region_id="zip-90001",
            region_name="South Central",
            resolution=GeographicResolution.POSTAL_PREFIX,
            service_category=ServiceCategory.FOOD_PANTRY_DISTRIBUTION,
            available_capacity=100.0,
            estimated_need=80.0,
            measure_unit=MeasureUnit.MEALS_PER_WEEK,
            source_id="src-food-2026",
            access_constraints=[
                AccessConstraint(
                    constraint_type=AccessConstraintType.HOURS,
                    description="Open only during weekday business hours",
                    severity=0.75,
                    documented_source="community-audit-2026",
                )
            ],
        ),
        ServiceAvailabilityPoint(
            region_id="zip-90002",
            region_name="Watts",
            resolution=GeographicResolution.POSTAL_PREFIX,
            service_category=ServiceCategory.EMERGENCY_SHELTER,
            available_capacity=40.0,
            estimated_need=40.0,
            measure_unit=MeasureUnit.BEDS_AVAILABLE,
            source_id="src-shelter-2026",
        ),
    ]

    claims = analyzer.analyze_batch(points)

    assert len(claims) == 2
    assert claims[0].gap_magnitude == 0.0
    assert claims[0].severity == "high"
    assert claims[1].gap_magnitude == 0.0
    assert claims[1].severity == "none"
