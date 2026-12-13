"""Public research ingestion framework (PR 1.3).

Provides pluggable connectors, SSRF-safe fetching, parsing, normalization,
untrusted-content isolation, deduplication, rate limiting, and ingestion logs,
reusing ``packages.dscvrysrch.sources``.
"""

from __future__ import annotations

import hashlib
import html
import ipaddress
import re
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from packages.dscvrysrch.sources import (
    ConnectorError,
    ConnectorFetchResult,
    ConnectorQuota,
    ProvenanceMetadata,
    SourceConnector,
)

_PROMPT_INJECTION_PATTERNS = [
    re.compile(r"(?i)ignore\s+(all\s+)?previous\s+instructions"),
    re.compile(r"(?i)disregard\s+(all\s+)?(prior|above|system)\s+instructions"),
    re.compile(r"(?is)<\s*/?\s*system\s*>"),
    re.compile(r"(?is)\[\s*/?\s*INST\s*\]"),
]

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


class RateLimitExceededError(ConnectorError):
    """Raised when a connector or domain exceeds its configured rate limit."""

    retryable: bool = True


class UnsafeURLError(ConnectorError):
    """Raised when a URI targets a disallowed scheme or private/loopback host."""

    retryable: bool = False


class IngestionStatus(str, Enum):
    """Outcome status for an ingestion attempt."""

    SUCCESS = "success"
    FAILED = "failed"
    DUPLICATE = "duplicate"
    RATE_LIMITED = "rate_limited"


class NormalizedDocument(BaseModel):
    """Normalized, untrusted-isolated research document."""

    document_id: str
    uri: str
    connector_type: str
    title: str = ""
    text: str
    content_type: str
    content_hash: str
    provenance: ProvenanceMetadata
    untrusted: bool = True
    sanitization_applied: bool = False
    ingested_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class IngestionLogEntry(BaseModel):
    """Audit log entry for a single ingestion attempt."""

    log_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    connector_type: str
    uri: str
    status: IngestionStatus
    attempts: int = 0
    retryable: bool = False
    error_message: str | None = None
    document_id: str | None = None
    duplicate_of: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class IngestionResult(BaseModel):
    """Result returned by the ingestion pipeline."""

    status: IngestionStatus
    document: NormalizedDocument | None = None
    is_duplicate: bool = False
    duplicate_of: str | None = None
    log_entry: IngestionLogEntry


def validate_public_url(uri: str) -> None:
    """Validate that a URI is public HTTP(S) and not targeting private/loopback hosts."""
    parsed = urlparse(uri)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise UnsafeURLError(f"Unsupported or invalid URI scheme: {uri}")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname or hostname in {"localhost", "localhost.localdomain"}:
        raise UnsafeURLError(f"Disallowed local host in URI: {uri}")

    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        return

    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        raise UnsafeURLError(f"Disallowed non-public IP address in URI: {uri}")


class PublicHTTPConnector(SourceConnector):
    """SSRF-safe public HTTP(S) research connector."""

    connector_type = "public_http"

    def validate_uri(self, uri: str) -> None:
        validate_public_url(uri)


class RateLimiter:
    """Sliding-window rate limiter keyed by connector or domain."""

    def __init__(
        self,
        max_requests: int = 60,
        window_seconds: float = 60.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clock = clock or time.monotonic
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check_and_record(self, key: str) -> None:
        """Record a request for ``key`` or raise ``RateLimitExceededError``."""
        now = self._clock()
        cutoff = now - self.window_seconds
        bucket = self._events[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            raise RateLimitExceededError(
                f"Rate limit exceeded for '{key}': {self.max_requests} per {self.window_seconds}s"
            )
        bucket.append(now)


def sanitize_untrusted_text(raw_text: str) -> tuple[str, bool]:
    """Strip HTML tags and neutralize prompt-injection patterns in untrusted text."""
    text = html.unescape(_HTML_TAG_RE.sub(" ", raw_text))
    sanitized = False
    for pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(text):
            text = pattern.sub("[REDACTED_INSTRUCTION]", text)
            sanitized = True
    normalized = _WHITESPACE_RE.sub(" ", text).strip()
    return normalized, sanitized


def normalize_fetch_result(
    fetch_result: ConnectorFetchResult,
    connector_type: str,
    title: str = "",
) -> NormalizedDocument:
    """Parse and normalize a ``ConnectorFetchResult`` into a ``NormalizedDocument``."""
    clean_text, sanitized = sanitize_untrusted_text(fetch_result.payload)
    content_hash = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()
    return NormalizedDocument(
        document_id=str(uuid.uuid4()),
        uri=fetch_result.uri,
        connector_type=connector_type,
        title=title.strip(),
        text=clean_text,
        content_type=fetch_result.content_type,
        content_hash=content_hash,
        provenance=fetch_result.provenance,
        untrusted=True,
        sanitization_applied=sanitized,
    )


class ConnectorRegistry:
    """Registry for pluggable ``SourceConnector`` instances."""

    def __init__(self) -> None:
        self._connectors: dict[str, SourceConnector] = {}

    def register(self, connector: SourceConnector) -> None:
        self._connectors[connector.connector_type] = connector

    def get(self, connector_type: str) -> SourceConnector:
        if connector_type not in self._connectors:
            raise ConnectorError(f"Unknown connector type: {connector_type}")
        return self._connectors[connector_type]

    def list_types(self) -> list[str]:
        return sorted(self._connectors.keys())


class ResearchIngestionPipeline:
    """End-to-end public research ingestion pipeline with dedup, rate limits, and logs."""

    def __init__(
        self,
        registry: ConnectorRegistry | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.registry = registry or ConnectorRegistry()
        self.rate_limiter = rate_limiter or RateLimiter()
        self._by_hash: dict[str, NormalizedDocument] = {}
        self._by_uri: dict[str, NormalizedDocument] = {}
        self._logs: list[IngestionLogEntry] = []

    def ingest(
        self,
        connector_type: str,
        uri: str,
        provenance: ProvenanceMetadata,
        title: str = "",
    ) -> IngestionResult:
        """Fetch, normalize, deduplicate, and log a public research source."""
        connector = self.registry.get(connector_type)
        domain = urlparse(uri).hostname or connector_type
        rate_key = f"{connector_type}:{domain}"

        try:
            self.rate_limiter.check_and_record(rate_key)
        except RateLimitExceededError as exc:
            entry = IngestionLogEntry(
                connector_type=connector_type,
                uri=uri,
                status=IngestionStatus.RATE_LIMITED,
                attempts=0,
                retryable=True,
                error_message=str(exc),
            )
            self._logs.append(entry)
            return IngestionResult(status=IngestionStatus.RATE_LIMITED, log_entry=entry)

        try:
            fetch_result = connector.fetch(
                uri,
                source_owner=provenance.source_owner,
                license_id=provenance.license,
                source_version=provenance.source_version,
                access_level=provenance.access_level,
            )
        except UnsafeURLError as exc:
            entry = IngestionLogEntry(
                connector_type=connector_type,
                uri=uri,
                status=IngestionStatus.FAILED,
                attempts=1,
                retryable=False,
                error_message=str(exc),
            )
            self._logs.append(entry)
            return IngestionResult(status=IngestionStatus.FAILED, log_entry=entry)
        except ConnectorError as exc:
            entry = IngestionLogEntry(
                connector_type=connector_type,
                uri=uri,
                status=IngestionStatus.FAILED,
                attempts=connector.quota.max_retries + 1,
                retryable=True,
                error_message=str(exc),
            )
            self._logs.append(entry)
            return IngestionResult(status=IngestionStatus.FAILED, log_entry=entry)

        doc = normalize_fetch_result(fetch_result, connector_type=connector_type, title=title)
        existing = self._by_hash.get(doc.content_hash) or self._by_uri.get(doc.uri)
        if existing is not None:
            entry = IngestionLogEntry(
                connector_type=connector_type,
                uri=uri,
                status=IngestionStatus.DUPLICATE,
                attempts=fetch_result.attempts,
                retryable=False,
                duplicate_of=existing.document_id,
            )
            self._logs.append(entry)
            return IngestionResult(
                status=IngestionStatus.DUPLICATE,
                document=existing,
                is_duplicate=True,
                duplicate_of=existing.document_id,
                log_entry=entry,
            )

        self._by_hash[doc.content_hash] = doc
        self._by_uri[doc.uri] = doc
        entry = IngestionLogEntry(
            connector_type=connector_type,
            uri=uri,
            status=IngestionStatus.SUCCESS,
            attempts=fetch_result.attempts,
            retryable=False,
            document_id=doc.document_id,
        )
        self._logs.append(entry)
        return IngestionResult(status=IngestionStatus.SUCCESS, document=doc, log_entry=entry)

    def get_logs(self) -> list[IngestionLogEntry]:
        """Return all recorded ingestion log entries."""
        return list(self._logs)
