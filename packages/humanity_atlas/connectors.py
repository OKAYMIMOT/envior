"""Public service and resource connectors for HUMANITY ATLAS."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from packages.humanity_atlas.governance import (
    ConsentScope,
    DataAccessAction,
    EthicalDataRecord,
    EthicalGovernanceEngine,
    GeographicResolution,
    GovernanceViolationError,
)


class SourceKind(str, Enum):
    """Supported public data source types."""

    PUBLIC_SERVICE_DIRECTORY = "public_service_directory"
    PUBLIC_DATASET = "public_dataset"
    PUBLISHED_RESOURCE_INVENTORY = "published_resource_inventory"


class UpdateFrequency(str, Enum):
    """Expected update cadence of a public source."""

    REALTIME = "realtime"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"
    IRREGULAR = "irregular"


_FRESHNESS_THRESHOLD_HOURS: dict[UpdateFrequency, float] = {
    UpdateFrequency.REALTIME: 1.0,
    UpdateFrequency.DAILY: 36.0,
    UpdateFrequency.WEEKLY: 24.0 * 9,
    UpdateFrequency.MONTHLY: 24.0 * 35,
    UpdateFrequency.QUARTERLY: 24.0 * 100,
    UpdateFrequency.ANNUAL: 24.0 * 380,
    UpdateFrequency.IRREGULAR: 24.0 * 365,
}


class GeographicCoverage(BaseModel):
    """Geographic coverage metadata for a public source."""

    regions: list[str] = Field(min_length=1)
    resolution: GeographicResolution
    coverage_ratio: float = Field(default=1.0, ge=0.0, le=1.0)
    notes: str = ""


class PublicSourceDescriptor(BaseModel):
    """Metadata describing an authorized public service or resource source."""

    source_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    kind: SourceKind
    publisher: str = Field(min_length=1)
    authorized: bool = True
    consent_scope: ConsentScope = ConsentScope.PUBLIC_AGGREGATE
    update_frequency: UpdateFrequency
    last_updated_at: datetime
    coverage: GeographicCoverage
    limitations: list[str] = Field(default_factory=list)
    url: str | None = None


class SourceFreshnessStatus(BaseModel):
    """Visibility snapshot of source freshness, coverage, and limitations."""

    source_id: str
    name: str
    kind: SourceKind
    update_frequency: UpdateFrequency
    last_updated_at: datetime
    age_hours: float
    is_stale: bool
    coverage_regions: list[str]
    coverage_resolution: GeographicResolution
    coverage_ratio: float
    limitations: list[str]


class IngestedResourceRecord(BaseModel):
    """Normalized aggregate resource record ingested from a public source."""

    record_id: str
    source_id: str
    source_kind: SourceKind
    service_name: str
    category: str
    region_code: str
    resolution: GeographicResolution
    resource_count: int = Field(ge=0)
    ethical_record: EthicalDataRecord
    ingested_at: datetime


class PublicResourceConnector:
    """Ingests authorized public directories, datasets, and resource inventories."""

    def __init__(self, governance_engine: EthicalGovernanceEngine | None = None) -> None:
        self._governance = governance_engine or EthicalGovernanceEngine()
        self._sources: dict[str, PublicSourceDescriptor] = {}
        self._records: list[IngestedResourceRecord] = []

    def register_source(self, source: PublicSourceDescriptor) -> PublicSourceDescriptor:
        """Register an authorized public source."""
        if not source.authorized:
            raise GovernanceViolationError(
                f"Source '{source.source_id}' is not authorized for ingestion"
            )
        self._sources[source.source_id] = source
        return source

    def ingest_records(
        self,
        source_id: str,
        raw_records: list[dict[str, Any]],
        now: datetime | None = None,
    ) -> list[IngestedResourceRecord]:
        """Validate and ingest aggregate records from a registered public source."""
        source = self._require_source(source_id)
        current_time = now or datetime.now(timezone.utc)
        ingested: list[IngestedResourceRecord] = []

        for idx, raw in enumerate(raw_records):
            record_id = str(raw.get("record_id") or f"{source_id}:{idx}")
            region_code = str(raw.get("region_code") or source.coverage.regions[0])
            resource_count = int(raw.get("resource_count", 0))
            population_size = int(raw.get("population_size", max(resource_count, 100)))
            cell_count = int(raw.get("cell_count", max(resource_count, 5)))
            resolution = GeographicResolution(
                raw.get("resolution", source.coverage.resolution.value)
            )
            attributes = dict(raw.get("attributes") or {})
            for key in ("service_name", "category", "resource_count"):
                if key in raw:
                    attributes.setdefault(key, raw[key])

            ethical_record = EthicalDataRecord(
                record_id=record_id,
                geography_id=region_code,
                resolution=resolution,
                population_size=population_size,
                cell_count=cell_count,
                consent_scope=source.consent_scope,
                collected_at=source.last_updated_at,
                attributes=attributes,
            )
            validated_record = self._governance.validate_record(
                ethical_record,
                now=current_time,
            )

            item = IngestedResourceRecord(
                record_id=record_id,
                source_id=source_id,
                source_kind=source.kind,
                service_name=str(raw.get("service_name", "unknown")),
                category=str(raw.get("category", "general")),
                region_code=region_code,
                resolution=resolution,
                resource_count=resource_count,
                ethical_record=validated_record,
                ingested_at=current_time,
            )
            self._records.append(item)
            ingested.append(item)

        return ingested

    def get_source_freshness(
        self, source_id: str, now: datetime | None = None
    ) -> SourceFreshnessStatus:
        """Return freshness and geographic coverage status for a registered source."""
        source = self._require_source(source_id)
        current_time = now or datetime.now(timezone.utc)
        last_updated = source.last_updated_at
        if last_updated.tzinfo is None:
            last_updated = last_updated.replace(tzinfo=timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)

        age_hours = max(0.0, (current_time - last_updated).total_seconds() / 3600.0)
        threshold = _FRESHNESS_THRESHOLD_HOURS[source.update_frequency]
        return SourceFreshnessStatus(
            source_id=source.source_id,
            name=source.name,
            kind=source.kind,
            update_frequency=source.update_frequency,
            last_updated_at=last_updated,
            age_hours=round(age_hours, 2),
            is_stale=age_hours > threshold,
            coverage_regions=list(source.coverage.regions),
            coverage_resolution=source.coverage.resolution,
            coverage_ratio=source.coverage.coverage_ratio,
            limitations=list(source.limitations),
        )

    def list_coverage_and_freshness(
        self, now: datetime | None = None
    ) -> list[SourceFreshnessStatus]:
        """Return freshness and geographic coverage visibility for all registered sources."""
        return [
            self.get_source_freshness(source_id, now=now)
            for source_id in self._sources
        ]

    @property
    def ingested_records(self) -> list[IngestedResourceRecord]:
        """Return all ingested aggregate resource records."""
        return list(self._records)

    def _require_source(self, source_id: str) -> PublicSourceDescriptor:
        if source_id not in self._sources:
            raise KeyError(f"Unknown public source '{source_id}'")
        return self._sources[source_id]
