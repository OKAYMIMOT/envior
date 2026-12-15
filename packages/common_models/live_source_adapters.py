"""Canonical Pydantic data models for P5-01 Live-Source Adapter Framework.

Reuses existing ENVIOR Discovery contracts (`packages/discovery_contracts/models.py`)
and `packages/dscvrysrch/sources.py` provenance primitives.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator

from packages.discovery_contracts.models import SCHEMA_VERSION, VersionedResearchModel
from packages.dscvrysrch.sources import ConnectorQuota, ProvenanceMetadata


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class SourceClass(StrEnum):
    """Permitted Discovery live-source classes (P5-01)."""

    OFFICIAL_DOCS = "official_docs"
    CODE_REPOSITORY = "code_repository"
    STANDARD_SPEC = "standard_spec"
    RESEARCH_PUBLICATION = "research_publication"
    PUBLIC_DATASET = "public_dataset"
    NEWS_INDUSTRY = "news_industry"
    COMMUNITY_DISCUSSION = "community_discussion"


class SourceExecutionMode(StrEnum):
    """Strict separation between live-source retrieval and synthetic test fixtures."""

    LIVE = "live"
    SYNTHETIC_FIXTURE = "synthetic_fixture"


class SourceFetchStatus(StrEnum):
    """Normalized outcome status for every adapter fetch attempt."""

    OK = "ok"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    VALIDATION_ERROR = "validation_error"
    QUOTA_EXCEEDED = "quota_exceeded"
    POLICY_BLOCKED = "policy_blocked"
    ERROR = "error"


class RateLimitPolicy(BaseModel):
    """Per-adapter sliding-window rate-limit policy."""

    requests_per_window: int = Field(default=60, ge=1)
    window_seconds: float = Field(default=60.0, gt=0.0)
    respect_retry_after: bool = True


class LiveSourceAdapterConfig(BaseModel):
    """Runtime configuration for a live-source adapter."""

    adapter_name: str = Field(min_length=1)
    source_class: SourceClass
    allowed_schemes: tuple[str, ...] = ("https", "http")
    allow_local_urls: bool = False
    quota: ConnectorQuota = Field(default_factory=ConnectorQuota)
    rate_limit: RateLimitPolicy = Field(default_factory=RateLimitPolicy)
    default_license: str = "unknown"
    default_access_level: str = "public"
    adapter_version: str = "1.0.0"


class LiveSourceRecord(VersionedResearchModel):
    """Normalized source record emitted by every P5-01 live-source adapter.

    Retrieval time (`retrieved_at`) is strictly separated from publication time
    (`published_at`) and source update time (`updated_at`).
    """

    source_id: str = Field(default_factory=lambda: _new_id("lsrc"))
    adapter_name: str = Field(min_length=1)
    source_class: SourceClass
    title: str = Field(min_length=1, max_length=500)
    url: str = Field(min_length=4, max_length=4000)
    canonical_url: str = Field(min_length=4, max_length=4000)
    publisher: str = Field(default="unknown", min_length=1)
    author: str | None = None
    license: str = Field(default="unknown", min_length=1)
    content_type: str = Field(default="text/plain", min_length=1)
    content_excerpt: str = ""
    content_hash: str = Field(min_length=8)
    size_bytes: int = Field(ge=0)
    # Strictly separated timestamps
    retrieved_at: datetime = Field(default_factory=_utcnow)
    published_at: datetime | None = None
    updated_at: datetime | None = None
    source_version: str = Field(default="1.0.0", min_length=1)
    execution_mode: SourceExecutionMode = SourceExecutionMode.LIVE
    provenance: ProvenanceMetadata
    http_status: int | None = None
    etag: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    schema_version: str = SCHEMA_VERSION

    @field_validator("retrieved_at", "published_at", "updated_at")
    @classmethod
    def _ensure_utc_datetime(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class SourceFetchOutcome(BaseModel):
    """Structured audit record for every fetch attempt, including errors and rate limits."""

    event_id: str = Field(default_factory=lambda: _new_id("fevt"))
    adapter_name: str = Field(min_length=1)
    source_class: SourceClass
    url: str = Field(min_length=1)
    canonical_url: str | None = None
    status: SourceFetchStatus
    execution_mode: SourceExecutionMode
    http_status: int | None = None
    retry_after_seconds: float | None = None
    attempts: int = Field(default=1, ge=0)
    duration_ms: float = Field(default=0.0, ge=0.0)
    error_code: str | None = None
    error_message: str | None = None
    record: LiveSourceRecord | None = None
    recorded_at: datetime = Field(default_factory=_utcnow)


class LiveSourceFetchRequest(BaseModel):
    """API/service request to fetch a single source via its adapter."""

    source_class: SourceClass
    url: str = Field(min_length=1, max_length=4000)
    title_hint: str | None = None
    publisher_hint: str | None = None
    license_hint: str | None = None
    source_version: str = "1.0.0"
    access_level: str = "public"
    execution_mode: SourceExecutionMode = SourceExecutionMode.LIVE
    metadata: dict[str, Any] = Field(default_factory=dict)


class LiveSourceBatchRequest(BaseModel):
    """Batch fetch request enforcing a single execution_mode (never mixing live + synthetic)."""

    execution_mode: SourceExecutionMode = SourceExecutionMode.LIVE
    items: list[LiveSourceFetchRequest] = Field(min_length=1)


class LiveSourceBatchResult(BaseModel):
    """Batch fetch result partitioned strictly by execution_mode."""

    batch_id: str = Field(default_factory=lambda: _new_id("lbatch"))
    execution_mode: SourceExecutionMode
    total_requested: int = Field(ge=0)
    succeeded: int = Field(ge=0)
    failed: int = Field(ge=0)
    rate_limited: int = Field(ge=0)
    unavailable: int = Field(ge=0)
    records: list[LiveSourceRecord] = Field(default_factory=list)
    outcomes: list[SourceFetchOutcome] = Field(default_factory=list)
    completed_at: datetime = Field(default_factory=_utcnow)


class URLValidationResult(BaseModel):
    """Result of validating and canonicalizing a source URL."""

    url: str
    valid: bool
    canonical_url: str | None = None
    host: str | None = None
    scheme: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class AdapterDiagnosticsSummary(BaseModel):
    """Aggregate operational telemetry for recorded adapter events."""

    total_events: int = 0
    live_events: int = 0
    synthetic_events: int = 0
    ok_count: int = 0
    rate_limited_count: int = 0
    unavailable_count: int = 0
    timeout_count: int = 0
    validation_error_count: int = 0
    quota_exceeded_count: int = 0
    policy_blocked_count: int = 0
    error_count: int = 0
    by_source_class: dict[str, int] = Field(default_factory=dict)
