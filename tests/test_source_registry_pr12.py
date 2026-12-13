"""Unit tests for PR 1.2 — Source registry."""

from __future__ import annotations

from datetime import datetime, timezone

from packages.dscvrysrch.sources import ProvenanceMetadata, SourceRegistry


def _make_provenance(checksum: str = "abc123") -> ProvenanceMetadata:
    return ProvenanceMetadata(
        license="CC-BY-4.0",
        access_level="public",
        source_owner="who-org",
        source_version="2026.1",
        checksum_sha256=checksum,
    )


def test_source_registry_tracks_pr12_metadata() -> None:
    registry = SourceRegistry()
    published = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)

    record = registry.register_source(
        name="WHO Global Health Report",
        connector_type="http",
        uri="https://example.org/who-report.pdf",
        provenance=_make_provenance("sha256-deadbeef"),
        publisher="World Health Organization",
        published_at=published,
        access_conditions="Attribution required; non-commercial",
        freshness_status="fresh",
        reliability_notes="Peer-reviewed primary institutional dataset",
    )

    assert record.source_id.startswith("src_")
    assert record.publisher == "World Health Organization"
    assert record.uri == "https://example.org/who-report.pdf"
    assert record.published_at == published
    assert record.provenance.retrieved_at is not None
    assert record.content_hash == "sha256-deadbeef"
    assert record.provenance.license == "CC-BY-4.0"
    assert record.access_conditions == "Attribution required; non-commercial"
    assert record.freshness_status == "fresh"
    assert record.reliability_notes == "Peer-reviewed primary institutional dataset"


def test_source_registry_identifies_duplicates_by_uri_and_hash() -> None:
    registry = SourceRegistry()
    first = registry.register_source(
        name="Primary Report",
        connector_type="http",
        uri="https://example.org/report.pdf",
        provenance=_make_provenance("hash-111"),
        publisher="Org A",
    )

    dup_by_uri = registry.find_duplicate(uri="https://example.org/report.pdf")
    assert dup_by_uri is not None
    assert dup_by_uri.source_id == first.source_id

    dup_by_hash = registry.find_duplicate(content_hash="hash-111")
    assert dup_by_hash is not None
    assert dup_by_hash.source_id == first.source_id

    deduped = registry.register_source(
        name="Mirror Report",
        connector_type="http",
        uri="https://mirror.example.org/report.pdf",
        provenance=_make_provenance("hash-111"),
        deduplicate=True,
    )
    assert deduped.source_id == first.source_id
    assert len(registry.list_sources()) == 1


def test_source_metadata_survives_export_and_import() -> None:
    registry = SourceRegistry()
    published = datetime(2026, 2, 1, 8, 30, tzinfo=timezone.utc)
    original = registry.register_source(
        name="Climate Dataset",
        connector_type="http",
        uri="https://example.org/climate.csv",
        provenance=_make_provenance("hash-climate"),
        publisher="NOAA",
        published_at=published,
        access_conditions="Open data",
        freshness_status="stale",
        reliability_notes="Updated annually",
        metadata={"region": "global"},
    )

    exported = registry.export_sources()
    assert len(exported) == 1

    restored_registry = SourceRegistry()
    imported = restored_registry.import_sources(exported)
    assert len(imported) == 1

    restored = restored_registry.get_source(original.source_id)
    assert restored.publisher == "NOAA"
    assert restored.published_at == published
    assert restored.content_hash == "hash-climate"
    assert restored.access_conditions == "Open data"
    assert restored.freshness_status == "stale"
    assert restored.reliability_notes == "Updated annually"
    assert restored.metadata == {"region": "global"}
