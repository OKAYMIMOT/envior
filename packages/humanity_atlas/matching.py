"""Supply-demand matching hypotheses for HUMANITY ATLAS (PR 7.5)."""

from __future__ import annotations

from collections import defaultdict
from enum import StrEnum

from pydantic import BaseModel, Field

from packages.humanity_atlas.coverage import ServiceAvailabilityPoint, UncertaintyLevel
from packages.humanity_atlas.governance import GeographicResolution
from packages.humanity_atlas.taxonomy import MeasureUnit, ServiceCategory


class MismatchType(StrEnum):
    """Aggregate supply-demand mismatch classification."""

    UNDERSUPPLIED = "undersupplied"
    OVERSUPPLIED = "oversupplied"
    ACCESS_CONSTRAINED = "access_constrained"
    BALANCED = "balanced"


class MatchingPolicyError(ValueError):
    """Raised when a matching request violates aggregate-only or non-allocation rules."""


class RegionSupplyDemandBalance(BaseModel):
    """Aggregate supply-demand balance for a bounded geography."""

    region_id: str
    region_name: str
    resolution: GeographicResolution
    service_category: ServiceCategory
    measure_unit: MeasureUnit
    available_capacity: float = Field(ge=0.0)
    estimated_need: float = Field(ge=0.0)
    net_balance: float
    mismatch_type: MismatchType
    uncertainty_level: UncertaintyLevel
    source_id: str


class RedistributionOpportunity(BaseModel):
    """Aggregate hypothesis for potential capacity redistribution between regions."""

    opportunity_id: str
    source_region_id: str
    source_region_name: str
    target_region_id: str
    target_region_name: str
    service_category: ServiceCategory
    measure_unit: MeasureUnit
    suggested_transfer_capacity: float = Field(gt=0.0)
    rationale: str
    caveats: list[str] = Field(min_length=1)


class SupplyDemandHypothesis(BaseModel):
    """Aggregate research hypothesis with evidence and caveats (no individual eligibility or allocation)."""

    hypothesis_id: str
    service_category: ServiceCategory
    measure_unit: MeasureUnit
    summary: str
    is_aggregate_only: bool = True
    infers_individual_eligibility: bool = False
    makes_allocation_decisions: bool = False
    undersupplied_regions: list[RegionSupplyDemandBalance] = Field(default_factory=list)
    oversupplied_regions: list[RegionSupplyDemandBalance] = Field(default_factory=list)
    redistribution_opportunities: list[RedistributionOpportunity] = Field(default_factory=list)
    evidence: list[str] = Field(min_length=1)
    caveats: list[str] = Field(min_length=1)
    uncertainty_level: UncertaintyLevel


class SupplyDemandMatcher:
    """Generates aggregate supply-demand matching hypotheses without individual eligibility or allocation."""

    _UNCERTAINTY_RANK = {
        UncertaintyLevel.LOW: 0,
        UncertaintyLevel.MODERATE: 1,
        UncertaintyLevel.HIGH: 2,
        UncertaintyLevel.UNKNOWN: 3,
    }

    @classmethod
    def _max_uncertainty(cls, levels: list[UncertaintyLevel]) -> UncertaintyLevel:
        if not levels:
            return UncertaintyLevel.UNKNOWN
        return max(levels, key=lambda lvl: cls._UNCERTAINTY_RANK[lvl])

    @staticmethod
    def _classify_mismatch(point: ServiceAvailabilityPoint, net_balance: float) -> MismatchType:
        if net_balance < 0:
            return MismatchType.UNDERSUPPLIED
        if any(c.severity >= 0.7 for c in point.access_constraints):
            return MismatchType.ACCESS_CONSTRAINED
        if net_balance > 0:
            return MismatchType.OVERSUPPLIED
        return MismatchType.BALANCED

    def generate_hypotheses(
        self,
        points: list[ServiceAvailabilityPoint],
    ) -> list[SupplyDemandHypothesis]:
        """Identify potential aggregate mismatches and redistribution opportunities."""
        if not points:
            return []

        grouped: dict[tuple[ServiceCategory, MeasureUnit], list[ServiceAvailabilityPoint]] = (
            defaultdict(list)
        )
        for point in points:
            grouped[(point.service_category, point.measure_unit)].append(point)

        hypotheses: list[SupplyDemandHypothesis] = []
        for (category, unit), group_points in grouped.items():
            balances: list[RegionSupplyDemandBalance] = []
            for point in group_points:
                net = point.available_capacity - point.estimated_need
                mismatch = self._classify_mismatch(point, net)
                balances.append(
                    RegionSupplyDemandBalance(
                        region_id=point.region_id,
                        region_name=point.region_name,
                        resolution=point.resolution,
                        service_category=category,
                        measure_unit=unit,
                        available_capacity=point.available_capacity,
                        estimated_need=point.estimated_need,
                        net_balance=net,
                        mismatch_type=mismatch,
                        uncertainty_level=point.data_completeness.uncertainty_level,
                        source_id=point.source_id,
                    )
                )

            undersupplied = [b for b in balances if b.mismatch_type == MismatchType.UNDERSUPPLIED]
            oversupplied = [b for b in balances if b.mismatch_type == MismatchType.OVERSUPPLIED]

            opportunities: list[RedistributionOpportunity] = []
            remaining_surplus = {b.region_id: b.net_balance for b in oversupplied}
            remaining_deficit = {b.region_id: abs(b.net_balance) for b in undersupplied}

            opp_idx = 1
            for src in oversupplied:
                for tgt in undersupplied:
                    surplus = remaining_surplus[src.region_id]
                    deficit = remaining_deficit[tgt.region_id]
                    if surplus <= 0 or deficit <= 0:
                        continue
                    transfer = min(surplus, deficit)
                    remaining_surplus[src.region_id] -= transfer
                    remaining_deficit[tgt.region_id] -= transfer
                    opportunities.append(
                        RedistributionOpportunity(
                            opportunity_id=f"opp-{category.value}-{opp_idx}",
                            source_region_id=src.region_id,
                            source_region_name=src.region_name,
                            target_region_id=tgt.region_id,
                            target_region_name=tgt.region_name,
                            service_category=category,
                            measure_unit=unit,
                            suggested_transfer_capacity=transfer,
                            rationale=(
                                f"Aggregate surplus of {src.net_balance:.2f} {unit.value} in {src.region_name} "
                                f"could offset aggregate deficit of {abs(tgt.net_balance):.2f} {unit.value} "
                                f"in {tgt.region_name}."
                            ),
                            caveats=[
                                "Aggregate research hypothesis only; does not infer individual eligibility.",
                                "Does not make operational allocation decisions; subject to local feasibility.",
                            ],
                        )
                    )
                    opp_idx += 1

            evidence = [
                f"{b.region_id} ({b.region_name}): capacity={b.available_capacity}, "
                f"need={b.estimated_need}, net={b.net_balance:+.2f} {unit.value} [source={b.source_id}]"
                for b in balances
            ]
            caveats = [
                "Aggregate-only analysis: no individual eligibility is inferred.",
                "No allocation decisions are made; redistribution opportunities are research hypotheses.",
            ]
            if any(p.access_constraints for p in group_points):
                caveats.append(
                    "Access constraints exist in one or more regions and may limit effective capacity."
                )
            if any(p.data_completeness.completeness_ratio < 1.0 for p in group_points):
                caveats.append(
                    "Partial data completeness in one or more regions increases estimate uncertainty."
                )

            overall_uncertainty = self._max_uncertainty([b.uncertainty_level for b in balances])
            hypotheses.append(
                SupplyDemandHypothesis(
                    hypothesis_id=f"hyp-{category.value}-{unit.value}",
                    service_category=category,
                    measure_unit=unit,
                    summary=(
                        f"Identified {len(undersupplied)} undersupplied and {len(oversupplied)} oversupplied "
                        f"regions for {category.value} ({unit.value}) with {len(opportunities)} "
                        f"redistribution hypotheses."
                    ),
                    undersupplied_regions=undersupplied,
                    oversupplied_regions=oversupplied,
                    redistribution_opportunities=opportunities,
                    evidence=evidence,
                    caveats=caveats,
                    uncertainty_level=overall_uncertainty,
                )
            )

        return hypotheses
