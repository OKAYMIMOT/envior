"""Unit tests for HUMANITY ATLAS supply-demand matching hypotheses (PR 7.5)."""

from packages.humanity_atlas import (
    AccessConstraint,
    AccessConstraintType,
    DataCompleteness,
    GeographicResolution,
    MeasureUnit,
    MismatchType,
    ServiceAvailabilityPoint,
    ServiceCategory,
    SupplyDemandMatcher,
    UncertaintyLevel,
)


def test_supply_demand_matching_identifies_mismatches_and_redistribution() -> None:
    points = [
        ServiceAvailabilityPoint(
            region_id="reg-north",
            region_name="North District",
            resolution=GeographicResolution.COUNTRY,
            service_category=ServiceCategory.EMERGENCY_SHELTER,
            available_capacity=150.0,
            estimated_need=100.0,
            measure_unit=MeasureUnit.BEDS_AVAILABLE,
            source_id="src-1",
        ),
        ServiceAvailabilityPoint(
            region_id="reg-south",
            region_name="South District",
            resolution=GeographicResolution.COUNTRY,
            service_category=ServiceCategory.EMERGENCY_SHELTER,
            available_capacity=60.0,
            estimated_need=100.0,
            measure_unit=MeasureUnit.BEDS_AVAILABLE,
            source_id="src-2",
            data_completeness=DataCompleteness(
                completeness_ratio=0.8,
                missing_fields=["weekend_beds"],
                uncertainty_level=UncertaintyLevel.HIGH,
            ),
        ),
        ServiceAvailabilityPoint(
            region_id="reg-east",
            region_name="East District",
            resolution=GeographicResolution.COUNTRY,
            service_category=ServiceCategory.EMERGENCY_SHELTER,
            available_capacity=100.0,
            estimated_need=100.0,
            measure_unit=MeasureUnit.BEDS_AVAILABLE,
            source_id="src-3",
            access_constraints=[
                AccessConstraint(
                    constraint_type=AccessConstraintType.TRANSPORT,
                    description="No transit after 18:00",
                    severity=0.8,
                    documented_source="transit-audit",
                )
            ],
        ),
    ]

    matcher = SupplyDemandMatcher()
    hypotheses = matcher.generate_hypotheses(points)

    assert len(hypotheses) == 1
    hyp = hypotheses[0]
    assert hyp.is_aggregate_only is True
    assert hyp.infers_individual_eligibility is False
    assert hyp.makes_allocation_decisions is False
    assert hyp.uncertainty_level == UncertaintyLevel.HIGH

    assert len(hyp.oversupplied_regions) == 1
    assert hyp.oversupplied_regions[0].region_id == "reg-north"
    assert hyp.oversupplied_regions[0].mismatch_type == MismatchType.OVERSUPPLIED
    assert hyp.oversupplied_regions[0].net_balance == 50.0

    assert len(hyp.undersupplied_regions) == 1
    assert hyp.undersupplied_regions[0].region_id == "reg-south"
    assert hyp.undersupplied_regions[0].mismatch_type == MismatchType.UNDERSUPPLIED
    assert hyp.undersupplied_regions[0].net_balance == -40.0

    assert len(hyp.redistribution_opportunities) == 1
    opp = hyp.redistribution_opportunities[0]
    assert opp.source_region_id == "reg-north"
    assert opp.target_region_id == "reg-south"
    assert opp.suggested_transfer_capacity == 40.0
    assert len(opp.caveats) >= 1

    assert len(hyp.evidence) == 3
    assert any("no individual eligibility" in c.lower() for c in hyp.caveats)
    assert any("access constraints" in c.lower() for c in hyp.caveats)
    assert any("partial data completeness" in c.lower() for c in hyp.caveats)


def test_supply_demand_matching_empty_input() -> None:
    matcher = SupplyDemandMatcher()
    assert matcher.generate_hypotheses([]) == []
