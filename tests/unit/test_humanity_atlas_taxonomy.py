"""Unit tests for PR 7.3: HUMANITY ATLAS needs and service taxonomy."""

from __future__ import annotations

import pytest

from packages.humanity_atlas.taxonomy import (
    DomainReviewRecord,
    DomainReviewStatus,
    EligibilityType,
    IncompatibleMeasureError,
    MeasureUnit,
    NeedCategory,
    ResourceType,
    ServiceCategory,
    TaxonomyEntry,
    TaxonomyRegistry,
    TaxonomyVersion,
)


def _sample_entries() -> dict[str, TaxonomyEntry]:
    return {
        "food-pantry": TaxonomyEntry(
            entry_id="food-pantry",
            need_category=NeedCategory.FOOD_SECURITY,
            service_category=ServiceCategory.FOOD_PANTRY_DISTRIBUTION,
            eligibility_types=[EligibilityType.UNIVERSAL, EligibilityType.GEOGRAPHIC_RESIDENCY],
            resource_type=ResourceType.PHYSICAL_GOODS,
            measure_unit=MeasureUnit.MEALS_PER_WEEK,
            description="Community food pantry weekly meal distribution.",
            domain_tags=["nutrition", "emergency-food"],
        ),
        "emergency-shelter": TaxonomyEntry(
            entry_id="emergency-shelter",
            need_category=NeedCategory.HOUSING_SHELTER,
            service_category=ServiceCategory.EMERGENCY_SHELTER,
            eligibility_types=[EligibilityType.CRISIS_REFERRAL],
            resource_type=ResourceType.BED_CAPACITY,
            measure_unit=MeasureUnit.BEDS_AVAILABLE,
            description="Overnight emergency shelter bed capacity.",
            domain_tags=["housing", "crisis"],
        ),
    }


def test_taxonomy_versioning_and_domain_review() -> None:
    registry = TaxonomyRegistry()
    taxonomy = TaxonomyVersion(version="1.0.0", entries=_sample_entries())
    registry.register_version(taxonomy)

    assert not registry.is_validated("1.0.0")

    review = DomainReviewRecord(
        reviewer_id="rev-001",
        reviewer_role="Public Health Domain Lead",
        status=DomainReviewStatus.VALIDATED,
        notes="Categories and measure units verified.",
    )
    updated = registry.record_domain_review("1.0.0", review)

    assert updated.status == DomainReviewStatus.VALIDATED
    assert len(updated.review_records) == 1
    assert registry.is_validated("1.0.0")


def test_incompatible_measures_cannot_be_equated() -> None:
    assert TaxonomyRegistry.check_measure_compatibility(
        MeasureUnit.MEALS_PER_WEEK, MeasureUnit.MEALS_PER_WEEK
    )
    assert not TaxonomyRegistry.check_measure_compatibility(
        MeasureUnit.MEALS_PER_WEEK, MeasureUnit.BEDS_AVAILABLE
    )

    TaxonomyRegistry.assert_compatible_measures(
        MeasureUnit.BEDS_AVAILABLE, MeasureUnit.BEDS_AVAILABLE
    )

    with pytest.raises(IncompatibleMeasureError, match="incompatible measures"):
        TaxonomyRegistry.assert_compatible_measures(
            MeasureUnit.MEALS_PER_WEEK, MeasureUnit.BEDS_AVAILABLE
        )


def test_query_entries_by_domain_categories() -> None:
    registry = TaxonomyRegistry()
    registry.register_version(TaxonomyVersion(version="1.0.0", entries=_sample_entries()))

    food_entries = registry.query_entries("1.0.0", need_category=NeedCategory.FOOD_SECURITY)
    assert len(food_entries) == 1
    assert food_entries[0].entry_id == "food-pantry"

    crisis_entries = registry.query_entries(
        "1.0.0", eligibility_type=EligibilityType.CRISIS_REFERRAL
    )
    assert len(crisis_entries) == 1
    assert crisis_entries[0].entry_id == "emergency-shelter"
