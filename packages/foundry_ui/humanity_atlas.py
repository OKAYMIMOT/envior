"""Humanity Atlas UI models and service (PR 19.10).

Provides public resource and needs mapping with source freshness,
eligibility/capacity caveats, and data-quality uncertainty surfacing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Dict, List, Optional


class FreshnessStatus(str, Enum):
    FRESH = "fresh"
    STALE = "stale"
    UNVERIFIED = "unverified"


@dataclass(frozen=True)
class NeedRecord:
    """A public need mapped to a taxonomy category and aggregated region."""

    need_id: str
    category: str
    region: str
    description: str
    severity: str = "moderate"
    evidence_refs: List[str] = field(default_factory=list)


@dataclass
class PublicResourceRecord:
    """A public resource/service with provenance, freshness, and caveats."""

    resource_id: str
    name: str
    category: str
    region: str
    source: str
    eligibility: str = "unspecified"
    capacity_caveat: str = "Capacity not verified"
    last_verified_at: Optional[datetime] = None
    freshness_status: FreshnessStatus = FreshnessStatus.UNVERIFIED
    availability_confirmed: bool = False
    data_quality_caveats: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class ResourceMatch:
    """A candidate resource matched to a need, with explicit uncertainty."""

    need_id: str
    resource_id: str
    resource_name: str
    freshness_status: FreshnessStatus
    availability_confirmed: bool
    caveats: List[str]


@dataclass(frozen=True)
class CoverageGap:
    """An identified gap where a need lacks fresh, verified resource coverage."""

    need_id: str
    category: str
    region: str
    reason: str


@dataclass(frozen=True)
class HumanityAtlasSummary:
    """Aggregated summary of needs, resources, freshness, and coverage gaps."""

    total_needs: int
    total_resources: int
    fresh_resources: int
    stale_resources: int
    unverified_resources: int
    coverage_gaps: List[CoverageGap]


class HumanityAtlasService:
    """Service for managing Humanity Atlas needs, resources, and coverage."""

    def __init__(self, stale_after_days: int = 30) -> None:
        self._stale_after = timedelta(days=stale_after_days)
        self._needs: Dict[str, NeedRecord] = {}
        self._resources: Dict[str, PublicResourceRecord] = {}

    def register_need(self, need: NeedRecord) -> NeedRecord:
        self._needs[need.need_id] = need
        return need

    def register_resource(
        self,
        resource: PublicResourceRecord,
        now: Optional[datetime] = None,
    ) -> PublicResourceRecord:
        ref_now = now or datetime.now(timezone.utc)
        caveats = list(resource.data_quality_caveats)

        if resource.last_verified_at is None:
            freshness = FreshnessStatus.UNVERIFIED
            if "Unverified source timestamp" not in caveats:
                caveats.append("Unverified source timestamp")
        else:
            verified_at = resource.last_verified_at
            if verified_at.tzinfo is None:
                verified_at = verified_at.replace(tzinfo=timezone.utc)
            if ref_now - verified_at > self._stale_after:
                freshness = FreshnessStatus.STALE
                if "Source verification is stale" not in caveats:
                    caveats.append("Source verification is stale")
            else:
                freshness = FreshnessStatus.FRESH

        # Never imply a candidate resource is available without fresh verification.
        availability_confirmed = (
            resource.availability_confirmed and freshness == FreshnessStatus.FRESH
        )
        if resource.availability_confirmed and not availability_confirmed:
            caveats.append("Availability unconfirmed due to stale or unverified source")

        normalized = PublicResourceRecord(
            resource_id=resource.resource_id,
            name=resource.name,
            category=resource.category,
            region=resource.region,
            source=resource.source,
            eligibility=resource.eligibility,
            capacity_caveat=resource.capacity_caveat,
            last_verified_at=resource.last_verified_at,
            freshness_status=freshness,
            availability_confirmed=availability_confirmed,
            data_quality_caveats=caveats,
        )
        self._resources[normalized.resource_id] = normalized
        return normalized

    def match_resources_for_need(self, need_id: str) -> List[ResourceMatch]:
        if need_id not in self._needs:
            raise KeyError(f"Unknown need_id: {need_id}")
        need = self._needs[need_id]
        matches: List[ResourceMatch] = []
        for res in self._resources.values():
            if res.category == need.category and res.region == need.region:
                caveats = list(res.data_quality_caveats)
                if res.capacity_caveat and res.capacity_caveat not in caveats:
                    caveats.append(res.capacity_caveat)
                matches.append(
                    ResourceMatch(
                        need_id=need.need_id,
                        resource_id=res.resource_id,
                        resource_name=res.name,
                        freshness_status=res.freshness_status,
                        availability_confirmed=res.availability_confirmed,
                        caveats=caveats,
                    )
                )
        return matches

    def get_summary(self) -> HumanityAtlasSummary:
        fresh = sum(
            1
            for r in self._resources.values()
            if r.freshness_status == FreshnessStatus.FRESH
        )
        stale = sum(
            1
            for r in self._resources.values()
            if r.freshness_status == FreshnessStatus.STALE
        )
        unverified = sum(
            1
            for r in self._resources.values()
            if r.freshness_status == FreshnessStatus.UNVERIFIED
        )

        gaps: List[CoverageGap] = []
        for need in self._needs.values():
            matches = self.match_resources_for_need(need.need_id)
            if not matches:
                gaps.append(
                    CoverageGap(
                        need_id=need.need_id,
                        category=need.category,
                        region=need.region,
                        reason="No matching public resources registered",
                    )
                )
            elif not any(m.freshness_status == FreshnessStatus.FRESH for m in matches):
                gaps.append(
                    CoverageGap(
                        need_id=need.need_id,
                        category=need.category,
                        region=need.region,
                        reason="Only stale or unverified resources available",
                    )
                )

        return HumanityAtlasSummary(
            total_needs=len(self._needs),
            total_resources=len(self._resources),
            fresh_resources=fresh,
            stale_resources=stale,
            unverified_resources=unverified,
            coverage_gaps=gaps,
        )
