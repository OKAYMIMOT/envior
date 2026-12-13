"""Source registry and connector framework (PR 1.4)."""

from __future__ import annotations

import hashlib
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from fastapi import HTTPException, status
from pydantic import BaseModel, Field


class ProvenanceMetadata(BaseModel):
    """Complete provenance metadata recorded for every registered source."""

    license: str = Field(min_length=1)
    access_level: str = Field(default="public", min_length=1)
    source_owner: str = Field(min_length=1)
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source_version: str = Field(min_length=1)
    checksum_sha256: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class SourceRecord(BaseModel):
    """Canonical source record stored in the SourceRegistry."""

    source_id: str
    name: str = Field(min_length=1)
    connector_type: str = Field(min_length=1)
    uri: str = Field(min_length=1)
    provenance: ProvenanceMetadata
    publisher: str | None = None
    published_at: datetime | None = None
    content_hash: str | None = None
    access_conditions: str | None = None
    freshness_status: str = "fresh"
    reliability_notes: str | None = None
    content_type: str = "application/octet-stream"
    size_bytes: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ConnectorQuota(BaseModel):
    """Connector-specific quotas and retry policy."""

    max_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    timeout_seconds: float = Field(default=30.0, gt=0)
    max_retries: int = Field(default=2, ge=0)
    backoff_base_seconds: float = Field(default=0.0, ge=0.0)


class ConnectorFetchResult(BaseModel):
    """Result returned by a connector fetch operation."""

    uri: str
    content_type: str
    payload: str
    size_bytes: int
    provenance: ProvenanceMetadata
    attempts: int


class ConnectorError(Exception):
    """Raised when a connector fails validation, quota, or retrieval."""


class QuotaExceededError(ConnectorError):
    """Raised when a fetched payload exceeds the connector's byte quota."""


TransportFn = Callable[[str, float], tuple[str, str]]


def _default_transport(uri: str, timeout_seconds: float) -> tuple[str, str]:
    """Minimal default transport for public HTTP(S) URIs."""
    import urllib.request

    with urllib.request.urlopen(uri, timeout=timeout_seconds) as resp:  # noqa: S310
        content_type = resp.headers.get("Content-Type", "text/plain")
        body = resp.read().decode("utf-8", errors="replace")
        return content_type, body


class SourceConnector(ABC):
    """Abstract base class for source connectors with quota and retry handling."""

    connector_type: str

    def __init__(
        self,
        quota: ConnectorQuota | None = None,
        transport: TransportFn | None = None,
    ) -> None:
        self.quota = quota or ConnectorQuota()
        self._transport = transport or _default_transport

    @abstractmethod
    def validate_uri(self, uri: str) -> None:
        """Validate that the URI is supported by this connector."""

    def fetch(
        self,
        uri: str,
        *,
        source_owner: str,
        license_id: str,
        source_version: str,
        access_level: str = "public",
    ) -> ConnectorFetchResult:
        """Fetch a source with retry handling, quota enforcement, and provenance."""
        self.validate_uri(uri)

        last_exc: Exception | None = None
        attempts = 0
        max_attempts = self.quota.max_retries + 1

        for attempt in range(1, max_attempts + 1):
            attempts = attempt
            try:
                content_type, payload = self._transport(uri, self.quota.timeout_seconds)
                size_bytes = len(payload.encode("utf-8"))
                if size_bytes > self.quota.max_bytes:
                    raise QuotaExceededError(
                        f"Payload size {size_bytes} bytes exceeds quota {self.quota.max_bytes} bytes"
                    )
                checksum = hashlib.sha256(payload.encode("utf-8")).hexdigest()
                provenance = ProvenanceMetadata(
                    license=license_id,
                    access_level=access_level,
                    source_owner=source_owner,
                    retrieved_at=datetime.now(timezone.utc),
                    source_version=source_version,
                    checksum_sha256=checksum,
                )
                return ConnectorFetchResult(
                    uri=uri,
                    content_type=content_type,
                    payload=payload,
                    size_bytes=size_bytes,
                    provenance=provenance,
                    attempts=attempts,
                )
            except QuotaExceededError:
                raise
            except Exception as exc:  # pragma: no cover - exercised in retry tests
                last_exc = exc
                if attempt < max_attempts and self.quota.backoff_base_seconds > 0:
                    time.sleep(self.quota.backoff_base_seconds * (2 ** (attempt - 1)))

        raise ConnectorError(
            f"Connector '{self.connector_type}' failed after {attempts} attempt(s): {last_exc}"
        ) from last_exc


class PublicWebDocumentConnector(SourceConnector):
    """Connector foundation for public web pages and documents (HTTP/HTTPS)."""

    connector_type = "web_document"

    def validate_uri(self, uri: str) -> None:
        parsed = urlparse(uri)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ConnectorError(
                f"Invalid web_document URI '{uri}': must use http:// or https://"
            )


class PublicDatasetConnector(SourceConnector):
    """Connector foundation for public datasets (HTTP/HTTPS/S3/HF/Dataset URIs)."""

    connector_type = "public_dataset"
    _ALLOWED_SCHEMES = {"http", "https", "s3", "hf", "dataset"}

    def validate_uri(self, uri: str) -> None:
        parsed = urlparse(uri)
        if parsed.scheme not in self._ALLOWED_SCHEMES or not parsed.netloc:
            raise ConnectorError(
                f"Invalid public_dataset URI '{uri}': unsupported scheme '{parsed.scheme}'"
            )


class ConnectorRegistry:
    """Registry of available source connectors."""

    def __init__(self, connectors: list[SourceConnector] | None = None) -> None:
        self._connectors: dict[str, SourceConnector] = {}
        defaults = connectors or [
            PublicWebDocumentConnector(),
            PublicDatasetConnector(),
        ]
        for connector in defaults:
            self.register(connector)

    def register(self, connector: SourceConnector) -> None:
        self._connectors[connector.connector_type] = connector

    def get(self, connector_type: str) -> SourceConnector:
        connector = self._connectors.get(connector_type)
        if connector is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Connector '{connector_type}' is not registered",
            )
        return connector

    def list_connectors(self) -> list[dict[str, Any]]:
        return [
            {
                "connector_type": c.connector_type,
                "quota": c.quota.model_dump(mode="json"),
            }
            for c in self._connectors.values()
        ]


class SourceRegistry:
    """In-memory registry of sources with complete provenance."""

    def __init__(self, connector_registry: ConnectorRegistry | None = None) -> None:
        self._sources: dict[str, SourceRecord] = {}
        self.connector_registry = connector_registry or ConnectorRegistry()

    def register_source(
        self,
        *,
        name: str,
        connector_type: str,
        uri: str,
        provenance: ProvenanceMetadata,
        publisher: str | None = None,
        published_at: datetime | None = None,
        content_hash: str | None = None,
        access_conditions: str | None = None,
        freshness_status: str = "fresh",
        reliability_notes: str | None = None,
        content_type: str = "application/octet-stream",
        size_bytes: int = 0,
        metadata: dict[str, Any] | None = None,
        source_id: str | None = None,
        deduplicate: bool = False,
    ) -> SourceRecord:
        effective_hash = content_hash or provenance.checksum_sha256
        if deduplicate:
            existing = self.find_duplicate(uri=uri, content_hash=effective_hash)
            if existing is not None:
                return existing

        sid = source_id or f"src_{uuid.uuid4().hex[:12]}"
        record = SourceRecord(
            source_id=sid,
            name=name,
            connector_type=connector_type,
            uri=uri,
            provenance=provenance,
            publisher=publisher,
            published_at=published_at,
            content_hash=effective_hash,
            access_conditions=access_conditions,
            freshness_status=freshness_status,
            reliability_notes=reliability_notes,
            content_type=content_type,
            size_bytes=size_bytes,
            metadata=metadata or {},
        )
        self._sources[sid] = record
        return record

    def find_duplicate(
        self,
        *,
        uri: str | None = None,
        content_hash: str | None = None,
    ) -> SourceRecord | None:
        """Identify an existing source matching the same locator (URI) or content hash."""
        for record in self._sources.values():
            if uri is not None and record.uri == uri:
                return record
            record_hash = record.content_hash or record.provenance.checksum_sha256
            if content_hash is not None and record_hash is not None and record_hash == content_hash:
                return record
        return None

    def export_sources(self) -> list[dict[str, Any]]:
        """Export all registered sources with full metadata for serialization."""
        return [record.model_dump(mode="json") for record in self._sources.values()]

    def import_sources(self, records: list[dict[str, Any]]) -> list[SourceRecord]:
        """Import exported source records, preserving all metadata."""
        imported: list[SourceRecord] = []
        for item in records:
            record = SourceRecord.model_validate(item)
            self._sources[record.source_id] = record
            imported.append(record)
        return imported

    def ingest_from_connector(
        self,
        *,
        connector_type: str,
        uri: str,
        name: str,
        source_owner: str,
        license_id: str,
        source_version: str,
        access_level: str = "public",
        metadata: dict[str, Any] | None = None,
    ) -> SourceRecord:
        connector = self.connector_registry.get(connector_type)
        try:
            result = connector.fetch(
                uri,
                source_owner=source_owner,
                license_id=license_id,
                source_version=source_version,
                access_level=access_level,
            )
        except QuotaExceededError as exc:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=str(exc),
            ) from exc
        except ConnectorError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        merged_meta = dict(metadata or {})
        merged_meta["fetch_attempts"] = result.attempts
        return self.register_source(
            name=name,
            connector_type=connector_type,
            uri=uri,
            provenance=result.provenance,
            content_type=result.content_type,
            size_bytes=result.size_bytes,
            metadata=merged_meta,
        )

    def get_source(self, source_id: str) -> SourceRecord:
        record = self._sources.get(source_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Source '{source_id}' not found",
            )
        return record

    def list_sources(self, connector_type: str | None = None) -> list[SourceRecord]:
        records = list(self._sources.values())
        if connector_type is not None:
            records = [r for r in records if r.connector_type == connector_type]
        return records
