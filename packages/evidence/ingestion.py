"""Public research ingestion framework (PR 1.3).

Builds on ``packages.evidence.connectors`` to provide:
- Pluggable connector orchestration via ``ConnectorRegistry``
- Safe fetching (URL/SSRF validation and untrusted content isolation)
- Parsing, normalization, and content-hash deduplication
- Per-connector rate limiting and retryable failure handling
- Structured ingestion logs with preserved source provenance
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from packages.evidence.connectors import (
    ConnectorFailure,
    ConnectorRecord,
    ConnectorRegistry,
    ConnectorResult,
    SourceProvenance,
)

_INJECTION_PATTERNS = [
    re.compile(r"(?i)\bignore\s+(all\s+)?previous\s+instructions\b"),
    re.compile(r"(?i)\bdisregard\s+(all\s+)?(prior|above|system)\s+instructions\b"),
    re.compile(r"(?i)^\s*(system|assistant|developer)\s*:\s*", re.MULTILINE),
    re.compile(r"<\|im_start\|>|<\|im_end\|>|<\|system\|>"),
]


def is_safe_public_url(url: str) -> bool:
    """Validate that a URL is public http/https and not a local/private SSRF target."""
    if not url:
        return False
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    host = (parsed.hostname or "").lower()
    if not host or host in {"localhost", "0.0.0.0"} or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False
    except ValueError:
        # Hostname is a domain name, not an IP literal.
        pass
    return True


def sanitize_untrusted_text(text: str) -> str:
    """Neutralize instruction-like sequences in untrusted external content."""
    cleaned = text or ""
    for pattern in _INJECTION_PATTERNS:
        cleaned = pattern.sub("[REDACTED_INSTRUCTION]", cleaned)
    return cleaned.strip()


class NormalizedResearchRecord(BaseModel):
    """Normalized, deduplicated research record with preserved provenance."""

    record_id: str
    title: str
    abstract: str = ""
    authors: list[str] = Field(default_factory=list)
    published_year: int | None = None
    source_type: str = "other"
    domain: str = "general"
    content_hash: str
    provenance: SourceProvenance
    untrusted_isolated: bool = True

    @classmethod
    def from_connector_record(cls, record: ConnectorRecord) -> NormalizedResearchRecord:
        """Normalize a ConnectorRecord and sanitize untrusted text fields."""
        title = sanitize_untrusted_text(record.title)
        abstract = sanitize_untrusted_text(record.abstract)
        canonical = f"{title.lower()}|{abstract.lower()}|{record.provenance.source_url}"
        content_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return cls(
            record_id=record.record_id,
            title=title,
            abstract=abstract,
            authors=[sanitize_untrusted_text(a) for a in record.authors],
            published_year=record.published_year,
            source_type=record.source_type,
            domain=record.domain,
            content_hash=content_hash,
            provenance=record.provenance,
            untrusted_isolated=True,
        )


class IngestionLogEntry(BaseModel):
    """Structured log entry for an ingestion step."""

    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    connector_name: str
    event: str
    detail: str = ""
    attempt: int = 1


class IngestionResult(BaseModel):
    """Result of an ingestion run across one or more connectors."""

    run_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    query: str
    status: str = "success"  # success | partial | failed
    fetched_count: int = 0
    deduplicated_count: int = 0
    records: list[NormalizedResearchRecord] = Field(default_factory=list)
    failures: list[ConnectorFailure] = Field(default_factory=list)
    logs: list[IngestionLogEntry] = Field(default_factory=list)


class RateLimiter:
    """Simple per-connector rate limiter."""

    def __init__(
        self,
        requests_per_second: float = 2.0,
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], None] | None = None,
    ) -> None:
        if requests_per_second <= 0:
            raise ValueError("requests_per_second must be > 0")
        self._min_interval = 1.0 / requests_per_second
        self._clock = clock or time.monotonic
        self._sleeper = sleeper or time.sleep
        self._last_call: dict[str, float] = {}

    def wait(self, key: str) -> float:
        """Wait if needed to respect rate limit; returns seconds slept."""
        now = self._clock()
        last = self._last_call.get(key)
        slept = 0.0
        if last is not None:
            elapsed = now - last
            if elapsed < self._min_interval:
                slept = self._min_interval - elapsed
                self._sleeper(slept)
        self._last_call[key] = self._clock()
        return slept


def deduplicate_records(
    records: list[NormalizedResearchRecord],
) -> tuple[list[NormalizedResearchRecord], int]:
    """Deduplicate normalized records by content_hash and source_url."""
    seen_hashes: set[str] = set()
    seen_urls: set[str] = set()
    unique: list[NormalizedResearchRecord] = []
    duplicates = 0
    for rec in records:
        url = rec.provenance.source_url
        if rec.content_hash in seen_hashes or (url and url in seen_urls):
            duplicates += 1
            continue
        seen_hashes.add(rec.content_hash)
        if url:
            seen_urls.add(url)
        unique.append(rec)
    return unique, duplicates


class IngestionPipeline:
    """Orchestrates pluggable connectors with rate limits, retries, and logging."""

    def __init__(
        self,
        registry: ConnectorRegistry,
        rate_limiter: RateLimiter | None = None,
        max_retries: int = 1,
    ) -> None:
        self.registry = registry
        self.rate_limiter = rate_limiter or RateLimiter()
        self.max_retries = max(0, max_retries)

    def ingest(
        self,
        query: str,
        connector_names: list[str] | None = None,
        limit_per_connector: int = 10,
    ) -> IngestionResult:
        """Run ingestion across selected (or all) registered connectors."""
        names = connector_names or self.registry.list_connectors()
        raw_normalized: list[NormalizedResearchRecord] = []
        failures: list[ConnectorFailure] = []
        logs: list[IngestionLogEntry] = []

        for name in names:
            try:
                connector = self.registry.get(name)
            except KeyError:
                failures.append(
                    ConnectorFailure(
                        connector_name=name,
                        error_code="CONNECTOR_NOT_FOUND",
                        message=f"Connector '{name}' is not registered.",
                        retryable=False,
                    )
                )
                logs.append(
                    IngestionLogEntry(
                        connector_name=name,
                        event="connector_missing",
                        detail=f"Connector '{name}' not found",
                    )
                )
                continue

            result = self._fetch_with_retries(connector, query, limit_per_connector, logs)
            failures.extend(result.failures)
            for rec in result.records:
                if not is_safe_public_url(rec.provenance.source_url):
                    failures.append(
                        ConnectorFailure(
                            connector_name=name,
                            error_code="UNSAFE_SOURCE_URL",
                            message=f"Rejected unsafe URL: {rec.provenance.source_url}",
                            retryable=False,
                        )
                    )
                    logs.append(
                        IngestionLogEntry(
                            connector_name=name,
                            event="unsafe_url_rejected",
                            detail=rec.provenance.source_url,
                        )
                    )
                    continue
                raw_normalized.append(NormalizedResearchRecord.from_connector_record(rec))

        unique_records, dup_count = deduplicate_records(raw_normalized)
        status = "success"
        if failures and unique_records:
            status = "partial"
        elif failures and not unique_records:
            status = "failed"

        return IngestionResult(
            query=query,
            status=status,
            fetched_count=len(raw_normalized),
            deduplicated_count=dup_count,
            records=unique_records,
            failures=failures,
            logs=logs,
        )

    def _fetch_with_retries(
        self,
        connector: Any,
        query: str,
        limit: int,
        logs: list[IngestionLogEntry],
    ) -> ConnectorResult:
        attempt = 1
        while True:
            self.rate_limiter.wait(connector.name)
            logs.append(
                IngestionLogEntry(
                    connector_name=connector.name,
                    event="fetch_attempt",
                    detail=f"query={query!r}, limit={limit}",
                    attempt=attempt,
                )
            )
            result = connector.fetch(query=query, limit=limit)
            has_retryable = any(f.retryable for f in result.failures)
            if not result.failures or not has_retryable or attempt > self.max_retries:
                if result.failures:
                    logs.append(
                        IngestionLogEntry(
                            connector_name=connector.name,
                            event="fetch_failed",
                            detail="; ".join(f.error_code for f in result.failures),
                            attempt=attempt,
                        )
                    )
                else:
                    logs.append(
                        IngestionLogEntry(
                            connector_name=connector.name,
                            event="fetch_succeeded",
                            detail=f"records={len(result.records)}",
                            attempt=attempt,
                        )
                    )
                return result  # type: ignore[no-any-return]
            attempt += 1
