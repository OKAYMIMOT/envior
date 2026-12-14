"""Literature and public-record connectors for EVIDENCE (PR 3.2).

Provides connectors for public research repositories (arXiv, PubMed) and
government/public-record sources (Federal Register, SEC EDGAR) with explicit
robots, terms, rate-limit, licensing, access-restriction enforcement,
source provenance, and structured failure reporting.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from packages.evidence.methodology import CandidateSource


class AccessPolicy(BaseModel):
    """Policy governing robots, terms, rate limits, licensing, and access."""

    respect_robots_txt: bool = True
    terms_accepted: bool = True
    requests_per_second: float = Field(default=1.0, gt=0.0)
    max_requests_per_run: int = Field(default=100, ge=1)
    require_open_license: bool = False
    allowed_licenses: list[str] = Field(
        default_factory=lambda: [
            "CC-BY-4.0",
            "CC0-1.0",
            "MIT",
            "Apache-2.0",
            "Public Domain",
            "US-Gov-Public-Domain",
        ]
    )
    disallowed_paths: list[str] = Field(default_factory=list)
    user_agent: str = "EnviorEvidenceBot/1.0 (+https://enviorlab.app)"


class SourceProvenance(BaseModel):
    """Immutable provenance metadata for a fetched record."""

    connector_name: str
    source_url: str
    fetched_at: str
    license: str = "unknown"
    terms_url: str = ""
    raw_id: str = ""
    content_hash: str


class ConnectorRecord(BaseModel):
    """Normalized record returned by a literature or public-record connector."""

    record_id: str
    title: str
    authors: list[str] = Field(default_factory=list)
    published_year: int | None = None
    abstract: str = ""
    source_type: str = "other"
    domain: str = "general"
    provenance: SourceProvenance

    def to_candidate_source(self) -> CandidateSource:
        """Convert this connector record into a PR 3.1 CandidateSource."""
        return CandidateSource(
            source_id=self.record_id,
            title=self.title,
            document_type=self.source_type,
            publication_year=self.published_year,
            domain=self.domain,
            metadata={
                "abstract": self.abstract,
                "connector": self.provenance.connector_name,
                "source_url": self.provenance.source_url,
                "license": self.provenance.license,
                "content_hash": self.provenance.content_hash,
                "fetched_at": self.provenance.fetched_at,
            },
        )


class ConnectorFailure(BaseModel):
    """Structured failure report from a connector."""

    connector_name: str
    error_code: str
    message: str
    retryable: bool = False
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class ConnectorResult(BaseModel):
    """Result envelope returned by a connector fetch."""

    connector_name: str
    query: str
    records: list[ConnectorRecord] = Field(default_factory=list)
    failures: list[ConnectorFailure] = Field(default_factory=list)

    @property
    def success(self) -> bool:
        """Return True if no failures occurred."""
        return len(self.failures) == 0


TransportFn = Callable[[str, str, int], list[dict[str, Any]]]


def _compute_content_hash(payload: dict[str, Any]) -> str:
    serialized = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


class BaseConnector:
    """Base class for literature and public-record connectors."""

    name: str = "base"
    category: str = "general"
    base_url: str = ""
    terms_url: str = ""
    default_source_type: str = "other"
    default_license: str = "unknown"

    def __init__(
        self,
        policy: AccessPolicy | None = None,
        transport: TransportFn | None = None,
    ) -> None:
        self.policy = policy or AccessPolicy()
        self._transport = transport
        self._request_count = 0

    def _fail(
        self,
        error_code: str,
        message: str,
        retryable: bool = False,
    ) -> ConnectorFailure:
        return ConnectorFailure(
            connector_name=self.name,
            error_code=error_code,
            message=message,
            retryable=retryable,
        )

    def _check_policy(self, query: str) -> ConnectorFailure | None:
        if not self.policy.terms_accepted:
            return self._fail(
                "terms_not_accepted",
                f"Terms of service not accepted for connector '{self.name}'.",
            )
        if self._request_count >= self.policy.max_requests_per_run:
            return self._fail(
                "rate_limit_exceeded",
                f"Max requests per run ({self.policy.max_requests_per_run}) reached for '{self.name}'.",
                retryable=True,
            )
        if self.policy.respect_robots_txt and self.base_url:
            parsed_path = urlparse(self.base_url).path or "/"
            for disallowed in self.policy.disallowed_paths:
                if disallowed and parsed_path.startswith(disallowed):
                    return self._fail(
                        "robots_disallowed",
                        f"Path '{parsed_path}' is disallowed by robots policy for '{self.name}'.",
                    )
        if not query.strip():
            return self._fail(
                "invalid_query",
                "Query string must not be empty.",
            )
        return None

    def _normalize_item(self, item: dict[str, Any]) -> ConnectorRecord:
        raw_id = str(item.get("raw_id") or item.get("id") or "")
        record_id = (
            f"{self.name}:{raw_id}" if raw_id else f"{self.name}:{_compute_content_hash(item)[:12]}"
        )
        source_url = str(item.get("source_url") or self.base_url)
        license_name = str(item.get("license") or self.default_license)
        provenance = SourceProvenance(
            connector_name=self.name,
            source_url=source_url,
            fetched_at=datetime.now(UTC).isoformat(),
            license=license_name,
            terms_url=self.terms_url,
            raw_id=raw_id,
            content_hash=_compute_content_hash(item),
        )
        return ConnectorRecord(
            record_id=record_id,
            title=str(item.get("title") or "Untitled"),
            authors=list(item.get("authors") or []),
            published_year=item.get("published_year"),
            abstract=str(item.get("abstract") or ""),
            source_type=str(item.get("source_type") or self.default_source_type),
            domain=str(item.get("domain") or "general"),
            provenance=provenance,
        )

    def fetch(self, query: str, limit: int = 10) -> ConnectorResult:
        """Fetch records for a query while enforcing policy and provenance."""
        policy_failure = self._check_policy(query)
        if policy_failure is not None:
            return ConnectorResult(
                connector_name=self.name,
                query=query,
                failures=[policy_failure],
            )

        if self._transport is None:
            return ConnectorResult(
                connector_name=self.name,
                query=query,
                failures=[
                    self._fail(
                        "transport_not_configured",
                        f"No transport configured for connector '{self.name}'.",
                    )
                ],
            )

        self._request_count += 1
        try:
            raw_items = self._transport(self.name, query, limit)
        except PermissionError as exc:
            return ConnectorResult(
                connector_name=self.name,
                query=query,
                failures=[self._fail("access_restricted", str(exc))],
            )
        except TimeoutError as exc:
            return ConnectorResult(
                connector_name=self.name,
                query=query,
                failures=[self._fail("network_timeout", str(exc), retryable=True)],
            )
        except Exception as exc:  # noqa: BLE001
            return ConnectorResult(
                connector_name=self.name,
                query=query,
                failures=[self._fail("fetch_error", str(exc), retryable=True)],
            )

        records: list[ConnectorRecord] = []
        failures: list[ConnectorFailure] = []
        for item in raw_items[:limit]:
            try:
                record = self._normalize_item(item)
            except Exception as exc:  # noqa: BLE001
                failures.append(self._fail("parse_error", str(exc)))
                continue

            if (
                self.policy.require_open_license
                and record.provenance.license not in self.policy.allowed_licenses
            ):
                failures.append(
                    self._fail(
                        "license_restricted",
                        f"Record '{record.record_id}' has license '{record.provenance.license}' not in allowed licenses.",
                    )
                )
                continue

            records.append(record)

        return ConnectorResult(
            connector_name=self.name,
            query=query,
            records=records,
            failures=failures,
        )


class ArxivConnector(BaseConnector):
    """Connector for arXiv public research preprints."""

    name = "arxiv"
    category = "public_research"
    base_url = "https://export.arxiv.org/api/query"
    terms_url = "https://info.arxiv.org/help/api/tou.html"
    default_source_type = "preprint"
    default_license = "CC-BY-4.0"


class PubMedConnector(BaseConnector):
    """Connector for PubMed / NCBI biomedical literature."""

    name = "pubmed"
    category = "public_research"
    base_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
    terms_url = "https://www.ncbi.nlm.nih.gov/home/about/policies/"
    default_source_type = "peer_reviewed"
    default_license = "Public Domain"


class FederalRegisterConnector(BaseConnector):
    """Connector for US Federal Register government public records."""

    name = "federal_register"
    category = "government_public_record"
    base_url = "https://www.federalregister.gov/api/v1/documents.json"
    terms_url = "https://www.federalregister.gov/reader-aids/developer-resources"
    default_source_type = "government_record"
    default_license = "US-Gov-Public-Domain"


class SecEdgarConnector(BaseConnector):
    """Connector for SEC EDGAR public corporate filings."""

    name = "sec_edgar"
    category = "government_public_record"
    base_url = "https://data.sec.gov/api/xbrl/"
    terms_url = "https://www.sec.gov/os/accessing-edgar-data"
    default_source_type = "government_record"
    default_license = "US-Gov-Public-Domain"


class ConnectorRegistry:
    """Registry for managing and querying literature/public-record connectors."""

    def __init__(self) -> None:
        self._connectors: dict[str, BaseConnector] = {}

    def register(self, connector: BaseConnector) -> None:
        """Register a connector instance by its name."""
        self._connectors[connector.name] = connector

    def get(self, name: str) -> BaseConnector:
        """Retrieve a registered connector by name."""
        if name not in self._connectors:
            raise KeyError(f"Connector '{name}' is not registered.")
        return self._connectors[name]

    def list_connectors(self) -> list[str]:
        """Return sorted list of registered connector names."""
        return sorted(self._connectors.keys())

    def search_all(
        self,
        query: str,
        connector_names: list[str] | None = None,
        limit: int = 10,
    ) -> list[ConnectorResult]:
        """Run a query across selected (or all) registered connectors."""
        names = connector_names if connector_names is not None else self.list_connectors()
        results: list[ConnectorResult] = []
        for name in names:
            connector = self.get(name)
            results.append(connector.fetch(query=query, limit=limit))
        return results
