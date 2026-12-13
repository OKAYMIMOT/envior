"""HUMANITY ATLAS benchmark against reference datasets and expert review (PR 7.7)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

from packages.humanity_atlas.connectors import SourceFreshnessStatus
from packages.humanity_atlas.coverage import CoverageGapClaim, ServiceAvailabilityPoint
from packages.humanity_atlas.review import CommunityFeedbackEntry, FeedbackAction
from packages.humanity_atlas.taxonomy import ServiceCategory


class BenchmarkGapClassification(str, Enum):
    """Classification of a mapped gap claim against reference data."""

    TRUE_GAP = "true_gap"
    FALSE_GAP = "false_gap"
    MISSED_GAP = "missed_gap"


class ReferenceDatasetRecord(BaseModel):
    """Known reference dataset entry for a bounded geography and service."""

    region_id: str
    service_category: ServiceCategory
    expected_service_count: int = Field(ge=0)
    expected_population_covered: int = Field(ge=0)
    reference_has_gap: bool = False
    source_name: str
    reference_date: str


class FalseGapFinding(BaseModel):
    """A discrepancy between mapped gap claims and reference/expert evidence."""

    region_id: str
    service_category: ServiceCategory
    classification: BenchmarkGapClassification
    mapped_claim_id: Optional[str] = None
    reference_source: str
    reason: str


class MissingPopulationFinding(BaseModel):
    """A population or region missing or undercounted in mapped coverage."""

    region_id: str
    service_category: ServiceCategory
    expected_population_covered: int = Field(ge=0)
    mapped_service_count: int = Field(ge=0)
    undercount_ratio: float = Field(ge=0.0, le=1.0)
    flagged_by_expert_review: bool = False
    notes: str = ""


class FreshnessSummary(BaseModel):
    """Aggregated freshness metrics across benchmarked data sources."""

    total_sources: int = Field(ge=0)
    fresh_count: int = Field(ge=0)
    stale_count: int = Field(ge=0)
    fresh_ratio: float = Field(ge=0.0, le=1.0)


class HumanityAtlasBenchmarkReport(BaseModel):
    """Published benchmark report for HUMANITY ATLAS (PR 7.7)."""

    benchmark_id: str
    geography_scope: str
    domain_scope: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    total_reference_regions: int = Field(ge=0)
    covered_reference_regions: int = Field(ge=0)
    coverage_recall: float = Field(ge=0.0, le=1.0)
    false_gap_rate: float = Field(ge=0.0, le=1.0)
    freshness_summary: FreshnessSummary
    false_gaps: list[FalseGapFinding] = Field(default_factory=list)
    missing_populations: list[MissingPopulationFinding] = Field(default_factory=list)
    expert_review_alignment: float = Field(ge=0.0, le=1.0)
    reproducible_without_pii: bool = True
    summary_notes: list[str] = Field(default_factory=list)


class HumanityAtlasBenchmark:
    """Benchmarks mapped HUMANITY ATLAS coverage against reference datasets and expert review."""

    def summarize_freshness(
        self, statuses: list[SourceFreshnessStatus]
    ) -> FreshnessSummary:
        """Aggregate source freshness counts and fresh ratio."""
        total = len(statuses)
        stale = sum(1 for s in statuses if s.is_stale)
        fresh = total - stale
        ratio = round(fresh / total, 4) if total > 0 else 0.0
        return FreshnessSummary(
            total_sources=total,
            fresh_count=fresh,
            stale_count=stale,
            fresh_ratio=ratio,
        )

    def run_benchmark(
        self,
        *,
        benchmark_id: str,
        geography_scope: str,
        domain_scope: str,
        mapped_points: list[ServiceAvailabilityPoint],
        gap_claims: list[CoverageGapClaim],
        reference_records: list[ReferenceDatasetRecord],
        freshness_statuses: list[SourceFreshnessStatus],
        expert_reviews: Optional[list[CommunityFeedbackEntry]] = None,
    ) -> HumanityAtlasBenchmarkReport:
        """Compare mapped coverage and gap claims with reference datasets and expert review."""
        reviews = expert_reviews or []
        freshness_summary = self.summarize_freshness(freshness_statuses)

        # Index mapped service counts by (region_id, service_category)
        mapped_counts: dict[tuple[str, ServiceCategory], int] = {}
        for pt in mapped_points:
            key = (pt.region_id, pt.service_category)
            mapped_counts[key] = mapped_counts.get(key, 0) + int(pt.available_capacity)

        # Index gap claims by (region_id, service_category)
        claims_by_key: dict[tuple[str, ServiceCategory], CoverageGapClaim] = {
            (claim.region_id, claim.service_category): claim for claim in gap_claims
        }

        # Track expert review flags per target_id (region_id)
        disputed_regions = {
            r.target_id
            for r in reviews
            if r.action in (FeedbackAction.DISPUTE, FeedbackAction.CORRECT)
        }

        false_gaps: list[FalseGapFinding] = []
        missing_populations: list[MissingPopulationFinding] = []
        covered_count = 0

        for ref in reference_records:
            key = (ref.region_id, ref.service_category)
            mapped_count = mapped_counts.get(key, 0)
            claim = claims_by_key.get(key)

            if mapped_count > 0:
                covered_count += 1

            # Detect false gaps: mapped claim says gap, but reference says no gap
            if claim is not None and not ref.reference_has_gap:
                false_gaps.append(
                    FalseGapFinding(
                        region_id=ref.region_id,
                        service_category=ref.service_category,
                        classification=BenchmarkGapClassification.FALSE_GAP,
                        mapped_claim_id=claim.claim_id,
                        reference_source=ref.source_name,
                        reason="Mapped gap claim contradicted by reference dataset.",
                    )
                )
            elif claim is None and ref.reference_has_gap:
                false_gaps.append(
                    FalseGapFinding(
                        region_id=ref.region_id,
                        service_category=ref.service_category,
                        classification=BenchmarkGapClassification.MISSED_GAP,
                        mapped_claim_id=None,
                        reference_source=ref.source_name,
                        reason="Reference dataset indicates a gap not present in mapped claims.",
                    )
                )

            # Detect missing or undercounted populations
            if ref.expected_service_count > 0 and mapped_count < ref.expected_service_count:
                undercount_ratio = round(
                    1.0 - (mapped_count / ref.expected_service_count), 4
                )
                if undercount_ratio >= 0.5 or mapped_count == 0:
                    missing_populations.append(
                        MissingPopulationFinding(
                            region_id=ref.region_id,
                            service_category=ref.service_category,
                            expected_population_covered=ref.expected_population_covered,
                            mapped_service_count=mapped_count,
                            undercount_ratio=undercount_ratio,
                            flagged_by_expert_review=ref.region_id in disputed_regions,
                            notes=(
                                "Region completely missing from mapped coverage."
                                if mapped_count == 0
                                else "Mapped service count undercounts reference by >=50%."
                            ),
                        )
                    )

        total_refs = len(reference_records)
        coverage_recall = round(covered_count / total_refs, 4) if total_refs > 0 else 0.0
        false_gap_count = sum(
            1
            for fg in false_gaps
            if fg.classification == BenchmarkGapClassification.FALSE_GAP
        )
        false_gap_rate = (
            round(false_gap_count / len(gap_claims), 4) if gap_claims else 0.0
        )

        # Expert review alignment: fraction of reviews that are confirmations or
        # disputes/corrections that correspond to a detected finding.
        if reviews:
            finding_regions = {fg.region_id for fg in false_gaps} | {
                mp.region_id for mp in missing_populations
            }
            aligned = sum(
                1
                for r in reviews
                if r.action == FeedbackAction.CONFIRM or r.target_id in finding_regions
            )
            expert_alignment = round(aligned / len(reviews), 4)
        else:
            expert_alignment = 1.0

        notes = [
            f"Benchmarked {total_refs} reference region-service pairs.",
            f"Coverage recall: {coverage_recall:.2%}; False-gap rate: {false_gap_rate:.2%}.",
            f"Fresh sources: {freshness_summary.fresh_count}/{freshness_summary.total_sources}.",
        ]

        return HumanityAtlasBenchmarkReport(
            benchmark_id=benchmark_id,
            geography_scope=geography_scope,
            domain_scope=domain_scope,
            total_reference_regions=total_refs,
            covered_reference_regions=covered_count,
            coverage_recall=coverage_recall,
            false_gap_rate=false_gap_rate,
            freshness_summary=freshness_summary,
            false_gaps=false_gaps,
            missing_populations=missing_populations,
            expert_review_alignment=expert_alignment,
            reproducible_without_pii=True,
            summary_notes=notes,
        )
