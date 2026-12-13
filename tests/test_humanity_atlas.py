"""Unit tests for Humanity Atlas UI models and service (PR 19.10)."""

from datetime import datetime, timedelta, timezone
import pytest

from packages.foundry_ui.humanity_atlas import (
    FreshnessStatus,
    HumanityAtlasService,
    NeedRecord,
    PublicResourceRecord,
)


def test_unverified_resource_forces_availability_false():
    service = HumanityAtlasService(stale_after_days=30)
    res = service.register_resource(
        PublicResourceRecord(
            resource_id="res-1",
            name="Community Pantry",
            category="food",
            region="north-district",
            source="public-dir",
            last_verified_at=None,
            availability_confirmed=True,
        )
    )
    assert res.freshness_status == FreshnessStatus.UNVERIFIED
    assert res.availability_confirmed is False
    assert "Unverified source timestamp" in res.data_quality_caveats
    assert "Availability unconfirmed due to stale or unverified source" in res.data_quality_caveats


def test_stale_resource_forces_availability_false():
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    service = HumanityAtlasService(stale_after_days=30)
    res = service.register_resource(
        PublicResourceRecord(
            resource_id="res-2",
            name="Winter Shelter",
            category="housing",
            region="central",
            source="city-open-data",
            last_verified_at=now - timedelta(days=45),
            availability_confirmed=True,
        ),
        now=now,
    )
    assert res.freshness_status == FreshnessStatus.STALE
    assert res.availability_confirmed is False
    assert "Source verification is stale" in res.data_quality_caveats


def test_fresh_resource_preserves_availability():
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    service = HumanityAtlasService(stale_after_days=30)
    res = service.register_resource(
        PublicResourceRecord(
            resource_id="res-3",
            name="Mobile Clinic",
            category="healthcare",
            region="east",
            source="county-health",
            last_verified_at=now - timedelta(days=5),
            availability_confirmed=True,
        ),
        now=now,
    )
    assert res.freshness_status == FreshnessStatus.FRESH
    assert res.availability_confirmed is True


def test_match_resources_and_missing_need_raises():
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    service = HumanityAtlasService(stale_after_days=30)
    service.register_need(
        NeedRecord(
            need_id="need-1",
            category="healthcare",
            region="east",
            description="Primary care access",
            evidence_refs=["ev-1"],
        )
    )
    service.register_resource(
        PublicResourceRecord(
            resource_id="res-3",
            name="Mobile Clinic",
            category="healthcare",
            region="east",
            source="county-health",
            capacity_caveat="20 patients/day",
            last_verified_at=now - timedelta(days=2),
            availability_confirmed=True,
        ),
        now=now,
    )
    matches = service.match_resources_for_need("need-1")
    assert len(matches) == 1
    assert matches[0].resource_id == "res-3"
    assert "20 patients/day" in matches[0].caveats

    with pytest.raises(KeyError):
        service.match_resources_for_need("missing-need")


def test_summary_reports_freshness_counts_and_coverage_gaps():
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    service = HumanityAtlasService(stale_after_days=30)
    service.register_need(
        NeedRecord(
            need_id="need-uncovered",
            category="housing",
            region="west",
            description="Emergency shelter",
        )
    )
    service.register_need(
        NeedRecord(
            need_id="need-stale",
            category="food",
            region="south",
            description="Food assistance",
        )
    )
    service.register_resource(
        PublicResourceRecord(
            resource_id="res-stale",
            name="South Pantry",
            category="food",
            region="south",
            source="ngo-list",
            last_verified_at=now - timedelta(days=60),
        ),
        now=now,
    )
    service.register_resource(
        PublicResourceRecord(
            resource_id="res-unverified",
            name="West Clinic",
            category="healthcare",
            region="west",
            source="community-wiki",
        ),
        now=now,
    )

    summary = service.get_summary()
    assert summary.total_needs == 2
    assert summary.total_resources == 2
    assert summary.fresh_resources == 0
    assert summary.stale_resources == 1
    assert summary.unverified_resources == 1
    assert len(summary.coverage_gaps) == 2
    gap_ids = {g.need_id for g in summary.coverage_gaps}
    assert gap_ids == {"need-uncovered", "need-stale"}
