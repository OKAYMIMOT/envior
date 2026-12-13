"""Geographic coverage and gap analysis for HUMANITY ATLAS (PR 7.4)."""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

from packages.humanity_atlas.connectors import GeographicCoverage
from packages.humanity_atlas.governance import GeographicResolution
from packages.humanity_atlas.taxonomy import MeasureUnit, ServiceCategory


class AccessConstraintType(str, Enum):
    """Types of access constraints affecting service availability."""

    TRANSPORT = "transport"
    COST = "cost"
    WAITLIST = "waitlist"
    ELIGIBILITY = "eligibility"
    HOURS = "hours"
    LANGUAGE = "language"
    DIGITAL_DIVIDE = "digital_divide"
    OTHER = "other"


class UncertaintyLevel(str, Enum):
    """Uncertainty level for coverage and gap estimates."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    UNKNOWN = "unknown"


class AccessConstraint(BaseModel):
    """Documented constraint limiting access to an otherwise available service."""

    constraint_type: AccessConstraintType
    description: str
    severity: float = Field(ge=0.0, le=1.0)
    documented_source: str


class DataCompleteness(BaseModel):
    """Explicit representation of missing data and uncertainty."""

    completeness_ratio: float = Field(ge=0.0, le=1.0)
    missing_fields: list[str] = Field(default_factory=list)
    uncertainty_level: UncertaintyLevel = UncertaintyLevel.MODERATE
    uncertainty_notes: str = ""


class ServiceAvailabilityPoint(BaseModel):
    """Aggregated service availability and need for a bounded geography."""

    region_id: str
    region_name: str
    resolution: GeographicResolution
    service_category: ServiceCategory
    available_capacity: float = Field(ge=0.0)
    estimated_need: float = Field(ge=0.0)
    measure_unit: MeasureUnit
    source_id: str
    access_constraints: list[AccessConstraint] = Field(default_factory=list)
    data_completeness: DataCompleteness = Field(
        default_factory=lambda: DataCompleteness(completeness_ratio=1.0, uncertainty_level=UncertaintyLevel.LOW)
    )


class CoverageGapClaim(BaseModel):
    """Traceable geographic coverage gap claim with documented measures and limits."""

    claim_id: str
    region_id: str
    region_name: str
    service_category: ServiceCategory
    measure_unit: MeasureUnit
    gap_magnitude: float = Field(ge=0.0)
    gap_ratio: float = Field(ge=0.0, le=1.0)
    severity: str
    documented_measures: list[str] = Field(min_length=1)
    coverage_limits: list[str] = Field(min_length=1)
    access_constraints: list[AccessConstraint] = Field(default_factory=list)
    uncertainty_level: UncertaintyLevel
    missing_data_summary: list[str] = Field(default_factory=list)


class GeographicCoverageAnalyzer:
    """Analyzes service availability, access constraints, and coverage gaps."""

    @staticmethod
    def _classify_severity(gap_ratio: float, constraints: list[AccessConstraint]) -> str:
        max_constraint = max((c.severity for c in constraints), default=0.0)
        if gap_ratio >= 0.5 or (gap_ratio >= 0.25 and max_constraint >= 0.8):
            return "critical"
        if gap_ratio >= 0.25 or max_constraint >= 0.7:
            return "high"
        if gap_ratio > 0.0 or max_constraint >= 0.4:
            return "moderate"
        return "none"

    def analyze_region(
        self,
        point: ServiceAvailabilityPoint,
        coverage: Optional[GeographicCoverage] = None,
    ) -> CoverageGapClaim:
        """Compute a traceable coverage gap claim for a single region and service."""
        gap_magnitude = max(0.0, point.estimated_need - point.available_capacity)
        gap_ratio = (gap_magnitude / point.estimated_need) if point.estimated_need > 0 else 0.0
        gap_ratio = min(1.0, gap_ratio)

        documented_measures = [
            (
                f"unit={point.measure_unit.value}; available={point.available_capacity}; "
                f"need={point.estimated_need}; source={point.source_id}"
            )
        ]

        coverage_limits: list[str] = [
            f"resolution={point.resolution.value}",
            f"completeness_ratio={point.data_completeness.completeness_ratio:.2f}",
        ]
        if point.data_completeness.uncertainty_notes:
            coverage_limits.append(point.data_completeness.uncertainty_notes)
        if coverage is not None:
            coverage_limits.append(f"source_coverage_ratio={coverage.coverage_ratio:.2f}")
            if coverage.notes:
                coverage_limits.append(coverage.notes)

        return CoverageGapClaim(
            claim_id=f"gap-{point.region_id}-{point.service_category.value}",
            region_id=point.region_id,
            region_name=point.region_name,
            service_category=point.service_category,
            measure_unit=point.measure_unit,
            gap_magnitude=gap_magnitude,
            gap_ratio=gap_ratio,
            severity=self._classify_severity(gap_ratio, point.access_constraints),
            documented_measures=documented_measures,
            coverage_limits=coverage_limits,
            access_constraints=point.access_constraints,
            uncertainty_level=point.data_completeness.uncertainty_level,
            missing_data_summary=list(point.data_completeness.missing_fields),
        )

    def analyze_batch(
        self,
        points: list[ServiceAvailabilityPoint],
        coverages: Optional[dict[str, GeographicCoverage]] = None,
    ) -> list[CoverageGapClaim]:
        """Analyze a batch of service availability points."""
        coverage_map = coverages or {}
        claims: list[CoverageGapClaim] = []
        for point in points:
            cov = coverage_map.get(point.region_id) or coverage_map.get(point.source_id)
            claims.append(self.analyze_region(point, coverage=cov))
        return claims
