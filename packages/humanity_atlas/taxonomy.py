"""PR 7.3: Needs and service taxonomy for HUMANITY ATLAS."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class IncompatibleMeasureError(ValueError):
    """Raised when incompatible measures are treated as equivalent."""


class NeedCategory(str, Enum):
    """Domain-specific categories for human needs."""

    FOOD_SECURITY = "food_security"
    HOUSING_SHELTER = "housing_shelter"
    PRIMARY_HEALTHCARE = "primary_healthcare"
    MENTAL_HEALTH = "mental_health"
    FINANCIAL_ASSISTANCE = "financial_assistance"
    CHILDCARE_EDUCATION = "childcare_education"
    LEGAL_AID = "legal_aid"
    UTILITIES_ENERGY = "utilities_energy"
    TRANSPORTATION = "transportation"
    EMERGENCY_RELIEF = "emergency_relief"


class ServiceCategory(str, Enum):
    """Domain-specific categories for public and community services."""

    FOOD_PANTRY_DISTRIBUTION = "food_pantry_distribution"
    EMERGENCY_SHELTER = "emergency_shelter"
    OUTPATIENT_CLINIC = "outpatient_clinic"
    CRISIS_COUNSELING = "crisis_counseling"
    CASH_BENEFIT = "cash_benefit"
    EARLY_LEARNING = "early_learning"
    CIVIL_LEGAL_SUPPORT = "civil_legal_support"
    UTILITY_SUBSIDY = "utility_subsidy"
    TRANSIT_VOUCHER = "transit_voucher"
    DISASTER_RESPONSE = "disaster_response"


class EligibilityType(str, Enum):
    """Categories of service eligibility criteria."""

    UNIVERSAL = "universal"
    INCOME_TESTED = "income_tested"
    AGE_RESTRICTED = "age_restricted"
    GEOGRAPHIC_RESIDENCY = "geographic_residency"
    VETERAN_STATUS = "veteran_status"
    DISABILITY_STATUS = "disability_status"
    CRISIS_REFERRAL = "crisis_referral"


class ResourceType(str, Enum):
    """Types of resources delivered by services."""

    PHYSICAL_GOODS = "physical_goods"
    BED_CAPACITY = "bed_capacity"
    CLINICAL_APPOINTMENT = "clinical_appointment"
    FINANCIAL_GRANT = "financial_grant"
    STAFF_HOUR = "staff_hour"
    INFORMATION_REFERRAL = "information_referral"


class MeasureUnit(str, Enum):
    """Explicit units of measurement to prevent incompatible comparisons."""

    MEALS_PER_WEEK = "meals_per_week"
    BEDS_AVAILABLE = "beds_available"
    HOUSEHOLDS_SERVED = "households_served"
    DOLLARS_ALLOCATED = "dollars_allocated"
    HOURS_PER_WEEK = "hours_per_week"
    INDIVIDUALS_SERVED = "individuals_served"


class DomainReviewStatus(str, Enum):
    """Validation status of a taxonomy version."""

    DRAFT = "draft"
    UNDER_REVIEW = "under_review"
    VALIDATED = "validated"
    DEPRECATED = "deprecated"


class TaxonomyEntry(BaseModel):
    """A single categorized need-service-resource mapping in the taxonomy."""

    entry_id: str = Field(..., min_length=1)
    need_category: NeedCategory
    service_category: ServiceCategory
    eligibility_types: list[EligibilityType] = Field(..., min_length=1)
    resource_type: ResourceType
    measure_unit: MeasureUnit
    description: str = Field(..., min_length=1)
    domain_tags: list[str] = Field(default_factory=list)


class DomainReviewRecord(BaseModel):
    """Record of domain expert review for a taxonomy version."""

    reviewer_id: str = Field(..., min_length=1)
    reviewer_role: str = Field(..., min_length=1)
    reviewed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    status: DomainReviewStatus
    notes: str = ""


class TaxonomyVersion(BaseModel):
    """Versioned needs and service taxonomy."""

    version: str = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    entries: dict[str, TaxonomyEntry] = Field(default_factory=dict)
    review_records: list[DomainReviewRecord] = Field(default_factory=list)
    status: DomainReviewStatus = DomainReviewStatus.DRAFT


class TaxonomyRegistry:
    """Manages versioned taxonomies, domain reviews, and measure compatibility."""

    def __init__(self) -> None:
        self._versions: dict[str, TaxonomyVersion] = {}

    def register_version(self, taxonomy: TaxonomyVersion) -> TaxonomyVersion:
        """Register a new taxonomy version."""
        if taxonomy.version in self._versions:
            raise ValueError(f"Taxonomy version '{taxonomy.version}' is already registered.")
        self._versions[taxonomy.version] = taxonomy
        return taxonomy

    def get_version(self, version: str) -> TaxonomyVersion:
        """Retrieve a registered taxonomy version."""
        if version not in self._versions:
            raise KeyError(f"Taxonomy version '{version}' not found.")
        return self._versions[version]

    def record_domain_review(self, version: str, review: DomainReviewRecord) -> TaxonomyVersion:
        """Attach a domain review record and update the taxonomy status."""
        taxonomy = self.get_version(version)
        taxonomy.review_records.append(review)
        taxonomy.status = review.status
        return taxonomy

    def is_validated(self, version: str) -> bool:
        """Return True if the taxonomy version has been validated by domain review."""
        taxonomy = self.get_version(version)
        return taxonomy.status == DomainReviewStatus.VALIDATED and any(
            r.status == DomainReviewStatus.VALIDATED for r in taxonomy.review_records
        )

    @staticmethod
    def check_measure_compatibility(unit_a: MeasureUnit, unit_b: MeasureUnit) -> bool:
        """Return True only when two measure units are strictly equivalent."""
        return unit_a == unit_b

    @classmethod
    def assert_compatible_measures(cls, unit_a: MeasureUnit, unit_b: MeasureUnit) -> None:
        """Raise IncompatibleMeasureError if two measure units cannot be equated."""
        if not cls.check_measure_compatibility(unit_a, unit_b):
            raise IncompatibleMeasureError(
                f"Cannot treat incompatible measures '{unit_a.value}' and '{unit_b.value}' as equivalent."
            )

    def query_entries(
        self,
        version: str,
        need_category: NeedCategory | None = None,
        service_category: ServiceCategory | None = None,
        eligibility_type: EligibilityType | None = None,
        resource_type: ResourceType | None = None,
    ) -> list[TaxonomyEntry]:
        """Filter taxonomy entries by domain categories."""
        taxonomy = self.get_version(version)
        results: list[TaxonomyEntry] = []
        for entry in taxonomy.entries.values():
            if need_category is not None and entry.need_category != need_category:
                continue
            if service_category is not None and entry.service_category != service_category:
                continue
            if eligibility_type is not None and eligibility_type not in entry.eligibility_types:
                continue
            if resource_type is not None and entry.resource_type != resource_type:
                continue
            results.append(entry)
        return results
