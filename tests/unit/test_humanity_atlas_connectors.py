"""Unit tests for HUMANITY ATLAS public service and resource connectors (PR 7.2)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from packages.humanity_atlas import (
    ConsentScope,
    GeographicCoverage,
    GeographicResolution,
    GovernanceViolationError,
    PublicResourceConnector,
    PublicSourceDescriptor,
    SourceKind,
    UpdateFrequency,
)


def _make_source(
    source_id: str = "src-211-ca",
    kind: SourceKind = SourceKind.PUBLIC_SERVICE_DIRECTORY,
    update_frequency: UpdateFrequency = UpdateFrequency.WEEKLY,
    last_updated_at: datetime | None = None,
    authorized: bool = True,
) -> PublicSourceDescriptor:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    return PublicSourceDescriptor(
        source_id=source_id,
        name="California 211 Public Directory",
        kind=kind,
        publisher="211 California",
        authorized=authorized,
        consent_scope=ConsentScope.PUBLIC_AGGREGATE,
        update_frequency=update_frequency,
        last_updated_at=last_updated_at or (now - timedelta(days=2)),
        coverage=GeographicCoverage(
            regions=["US-CA", "US-CA-001"],
            resolution=GeographicResolution.COUNTY_DISTRICT,
            coverage_ratio=0.92,
            notes="Excludes seasonal pop-up shelters",
        ),
        limitations=["Rural counties updated monthly", "Self-reported capacity"],
        url="https://example.org/211-ca",
    )


def test_register_and_ingest_public_directory_and_dataset() -> None:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    connector = PublicResourceConnector()
    connector.register_source(_make_source("src-dir", SourceKind.PUBLIC_SERVICE_DIRECTORY))
    connector.register_source(_make_source("src-inv", SourceKind.PUBLISHED_RESOURCE_INVENTORY))

    records = connector.ingest_records(
        "src-dir",
        [
            {
                "record_id": "rec-1",
                "service_name": "Community Food Bank",
                "category": "food_assistance",
                "region_code": "US-CA-001",
                "resource_count": 45,
                "group_size": 45,
            }
        ],
        now=now,
    )

    assert len(records) == 1
    assert records[0].source_kind == SourceKind.PUBLIC_SERVICE_DIRECTORY
    assert records[0].resource_count == 45
    assert records[0].ethical_record.geography_id == "US-CA-001"
    assert len(connector.ingested_records) == 1


def test_rejects_unauthorized_source_and_pii_records() -> None:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    connector = PublicResourceConnector()

    with pytest.raises(GovernanceViolationError):
        connector.register_source(_make_source("src-unauth", authorized=False))

    connector.register_source(_make_source("src-ok"))
    with pytest.raises(GovernanceViolationError):
        connector.ingest_records(
            "src-ok",
            [
                {
                    "record_id": "rec-pii",
                    "service_name": "Clinic",
                    "category": "health",
                    "resource_count": 20,
                    "attributes": {"email": "person@example.org"},
                }
            ],
            now=now,
        )


def test_source_freshness_and_geographic_coverage_visibility() -> None:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    connector = PublicResourceConnector()
    connector.register_source(
        _make_source(
            "src-fresh",
            kind=SourceKind.PUBLIC_DATASET,
            update_frequency=UpdateFrequency.DAILY,
            last_updated_at=now - timedelta(hours=12),
        )
    )
    connector.register_source(
        _make_source(
            "src-stale",
            kind=SourceKind.PUBLISHED_RESOURCE_INVENTORY,
            update_frequency=UpdateFrequency.DAILY,
            last_updated_at=now - timedelta(days=5),
        )
    )

    statuses = {s.source_id: s for s in connector.list_coverage_and_freshness(now=now)}
    assert statuses["src-fresh"].is_stale is False
    assert statuses["src-fresh"].age_hours == 12.0
    assert statuses["src-fresh"].coverage_regions == ["US-CA", "US-CA-001"]
    assert statuses["src-fresh"].coverage_resolution == GeographicResolution.COUNTY_DISTRICT
    assert "Rural counties updated monthly" in statuses["src-fresh"].limitations

    assert statuses["src-stale"].is_stale is True
    assert statuses["src-stale"].age_hours == 120.0
