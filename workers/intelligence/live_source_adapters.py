"""P5-01 Live-Source Adapter Framework for ENVIOR Discovery.

Connects Discovery to real sources across all 7 permitted source classes with
consistent provenance, URL validation, separate retrieval/publication/update
timestamps, rate-limit/error/unavailability recording, and strict separation
between live-source runs and synthetic test fixtures.
"""

from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from packages.common_models.live_source_adapters import (
    AdapterDiagnosticsSummary,
    LiveSourceAdapterConfig,
    LiveSourceBatchRequest,
    LiveSourceBatchResult,
    LiveSourceFetchRequest,
    LiveSourceRecord,
    RateLimitPolicy,
    SourceClass,
    SourceExecutionMode,
    SourceFetchOutcome,
    SourceFetchStatus,
    URLValidationResult,
)
from packages.discovery_contracts.models import SourceRecord as ContractSourceRecord
from packages.dscvrysrch.sources import (
    ConnectorQuota,
    ProvenanceMetadata,
    SourceRegistry,
)
from packages.dscvrysrch.sources import (
    SourceRecord as DscvrySourceRecord,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated adapter execution container blueprint",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic extraction & normalized source record contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Control-plane API routing & structured response serialization",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "HTTP client retry, timeout, and error-envelope container blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-adapter handoff and batch execution result contracts",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Normalized document metadata & content-hash indexing compatibility",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Policy gating and permitted source-class feature flag controls",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Rate-limit, Retry-After, and idempotent HTTP transport conventions",
    },
}

_BLOCKED_HOSTS = frozenset({"localhost", "localhost.localdomain", "0.0.0.0"})
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_META_TAG_RE = re.compile(r"<meta\s+([^>]+?)/?>", re.IGNORECASE | re.DOTALL)
_ATTR_RE = re.compile(r'([a-zA-Z0-9_:-]+)\s*=\s*["\']([^"\']*)["\']')
_TAG_STRIP_RE = re.compile(r"<[^>]+>")


class MixedExecutionModeError(ValueError):
    """Raised when synthetic fixtures are mixed with live-source execution or results."""


@dataclass
class HttpTransportResponse:
    """Normalized low-level transport response returned by live or injected transports."""

    status_code: int
    body: str
    headers: dict[str, str] = field(default_factory=dict)
    final_url: str | None = None

    def header(self, name: str, default: str | None = None) -> str | None:
        lower = name.lower()
        for key, value in self.headers.items():
            if key.lower() == lower:
                return value
        return default


TransportCallable = Callable[[str, float], HttpTransportResponse]


def default_live_http_transport(url: str, timeout_seconds: float) -> HttpTransportResponse:
    """Real HTTP(S) transport for live Discovery source retrieval."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "ENVIOR-Discovery-LiveAdapter/1.0 (+https://enviorlab.app)",
            "Accept": "application/json, application/atom+xml, application/rss+xml, text/html, text/plain;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:  # noqa: S310
            headers = {k: v for k, v in resp.headers.items()}
            raw = resp.read()
            body = raw.decode("utf-8", errors="replace")
            return HttpTransportResponse(
                status_code=getattr(resp, "status", 200),
                body=body,
                headers=headers,
                final_url=resp.geturl(),
            )
    except urllib.error.HTTPError as exc:
        headers = {k: v for k, v in exc.headers.items()} if exc.headers else {}
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            body = str(exc)
        return HttpTransportResponse(
            status_code=exc.code,
            body=body,
            headers=headers,
            final_url=exc.geturl(),
        )


def validate_source_url(
    url: str,
    *,
    allowed_schemes: tuple[str, ...] = ("https", "http"),
    allow_local_urls: bool = False,
) -> URLValidationResult:
    """Validate and canonicalize a source URL, blocking SSRF and unsafe schemes."""
    raw = url.strip()
    if not raw or any(ch.isspace() for ch in raw):
        return URLValidationResult(
            url=url,
            valid=False,
            error_code="invalid_url_format",
            error_message="URL must be non-empty and contain no whitespace.",
        )

    parsed = urlsplit(raw)
    scheme = parsed.scheme.lower()
    if scheme not in allowed_schemes:
        return URLValidationResult(
            url=url,
            valid=False,
            scheme=scheme or None,
            error_code="unsupported_scheme",
            error_message=f"Scheme '{scheme}' is not permitted; allowed={list(allowed_schemes)}.",
        )

    if parsed.username or parsed.password:
        return URLValidationResult(
            url=url,
            valid=False,
            scheme=scheme,
            error_code="embedded_credentials_forbidden",
            error_message="Embedded URL credentials are not permitted.",
        )

    host = (parsed.hostname or "").strip().lower()
    if not host:
        return URLValidationResult(
            url=url,
            valid=False,
            scheme=scheme,
            error_code="missing_host",
            error_message="URL must include a valid host.",
        )

    if not allow_local_urls:
        if host in _BLOCKED_HOSTS or host.endswith(".local") or host.endswith(".internal"):
            return URLValidationResult(
                url=url,
                valid=False,
                scheme=scheme,
                host=host,
                error_code="ssrf_blocked_host",
                error_message=f"Host '{host}' is blocked by SSRF policy.",
            )
        try:
            ip = ipaddress.ip_address(host)
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_reserved
                or ip.is_multicast
            ):
                return URLValidationResult(
                    url=url,
                    valid=False,
                    scheme=scheme,
                    host=host,
                    error_code="ssrf_blocked_ip",
                    error_message=f"Non-public IP address '{host}' is blocked by SSRF policy.",
                )
        except ValueError:
            # Hostname is not an IP literal.
            if scheme in {"http", "https"} and "." not in host:
                return URLValidationResult(
                    url=url,
                    valid=False,
                    scheme=scheme,
                    host=host,
                    error_code="invalid_public_host",
                    error_message=f"Host '{host}' must be a fully qualified public domain.",
                )

    port_part = f":{parsed.port}" if parsed.port else ""
    normalized_netloc = f"{host}{port_part}"
    normalized_path = parsed.path or "/"
    canonical = urlunsplit((scheme, normalized_netloc, normalized_path, parsed.query, ""))
    return URLValidationResult(
        url=url,
        valid=True,
        canonical_url=canonical,
        host=host,
        scheme=scheme,
    )


def parse_timestamp(value: Any) -> datetime | None:
    """Parse ISO-8601 or RFC-2822 timestamp strings into timezone-aware UTC datetimes."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None

    iso_candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        dt = datetime.fromisoformat(iso_candidate)
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except ValueError:
        pass

    try:
        dt = parsedate_to_datetime(text)
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except (TypeError, ValueError):
        return None


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    raw = header_value.strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        dt = parse_timestamp(raw)
        if dt is None:
            return None
        delta = (dt - datetime.now(UTC)).total_seconds()
        return max(0.0, delta)


def _extract_html_metadata(body: str) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    title_match = _TITLE_RE.search(body)
    if title_match:
        cleaned = html.unescape(_TAG_STRIP_RE.sub("", title_match.group(1))).strip()
        if cleaned:
            meta["title"] = cleaned[:500]

    for tag_match in _META_TAG_RE.finditer(body):
        attrs = {
            k.lower(): html.unescape(v.strip()) for k, v in _ATTR_RE.findall(tag_match.group(1))
        }
        key = (attrs.get("name") or attrs.get("property") or "").lower()
        content = attrs.get("content", "")
        if not key or not content:
            continue
        if key in {
            "article:published_time",
            "pubdate",
            "date",
            "dc.date.issued",
            "citation_publication_date",
        }:
            meta.setdefault("published_at", parse_timestamp(content))
        elif key in {
            "article:modified_time",
            "last-modified",
            "og:updated_time",
            "dc.date.modified",
        }:
            meta.setdefault("updated_at", parse_timestamp(content))
        elif key in {"author", "dc.creator", "citation_author"}:
            meta.setdefault("author", content)
        elif key in {"og:site_name", "publisher", "dc.publisher"}:
            meta.setdefault("publisher", content)
        elif key in {"license", "dc.rights"}:
            meta.setdefault("license", content)

    text_excerpt = html.unescape(_TAG_STRIP_RE.sub(" ", body))
    text_excerpt = " ".join(text_excerpt.split())
    meta["excerpt"] = text_excerpt[:400]
    return meta


def _extract_json_metadata(body: str) -> dict[str, Any]:
    try:
        data = json.loads(body)
    except ValueError:
        return {}
    if isinstance(data, list) and data and isinstance(data[0], dict):
        data = data[0]
    if not isinstance(data, dict):
        return {}

    meta: dict[str, Any] = {}
    for key in ("title", "name", "full_name", "tag_name", "id"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            meta["title"] = val.strip()[:500]
            break

    for key in ("published_at", "published", "created_at", "publication_date", "date"):
        ts = parse_timestamp(data.get(key))
        if ts is not None:
            meta["published_at"] = ts
            break

    for key in ("updated_at", "updated", "modified_at", "last_modified", "pushed_at"):
        ts = parse_timestamp(data.get(key))
        if ts is not None:
            meta["updated_at"] = ts
            break

    author_val = data.get("author") or data.get("owner")
    if isinstance(author_val, dict):
        author_val = author_val.get("name") or author_val.get("login")
    if isinstance(author_val, str) and author_val.strip():
        meta["author"] = author_val.strip()

    publisher_val = data.get("publisher") or data.get("organization")
    if isinstance(publisher_val, dict):
        publisher_val = publisher_val.get("name") or publisher_val.get("login")
    if isinstance(publisher_val, str) and publisher_val.strip():
        meta["publisher"] = publisher_val.strip()

    license_val = data.get("license")
    if isinstance(license_val, dict):
        license_val = license_val.get("spdx_id") or license_val.get("name")
    if isinstance(license_val, str) and license_val.strip():
        meta["license"] = license_val.strip()

    version_val = data.get("version") or data.get("tag_name") or data.get("default_branch")
    if isinstance(version_val, str) and version_val.strip():
        meta["source_version"] = version_val.strip()

    excerpt_val = (
        data.get("description") or data.get("summary") or data.get("abstract") or data.get("body")
    )
    if isinstance(excerpt_val, str) and excerpt_val.strip():
        meta["excerpt"] = " ".join(excerpt_val.split())[:400]
    else:
        meta["excerpt"] = body[:400]

    meta["parsed_json_keys"] = sorted(data.keys())[:25]
    return meta


def _extract_xml_feed_metadata(body: str) -> dict[str, Any]:
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return {}

    def _find_text(element: ET.Element, names: tuple[str, ...]) -> str | None:
        for child in element.iter():
            local = child.tag.rsplit("}", 1)[-1].lower()
            if local in names and child.text and child.text.strip():
                return child.text.strip()
        return None

    meta: dict[str, Any] = {}
    title = _find_text(root, ("title",))
    if title:
        meta["title"] = title[:500]
    published = _find_text(root, ("published", "pubdate", "date"))
    if published:
        meta["published_at"] = parse_timestamp(published)
    updated = _find_text(root, ("updated", "lastbuilddate", "modified"))
    if updated:
        meta["updated_at"] = parse_timestamp(updated)
    author = _find_text(root, ("author", "name", "creator"))
    if author:
        meta["author"] = author
    summary = _find_text(root, ("summary", "description"))
    if summary:
        meta["excerpt"] = " ".join(summary.split())[:400]
    return meta


class SlidingWindowRateLimiter:
    """In-process per-adapter sliding-window rate limiter with Retry-After cooldown."""

    def __init__(
        self,
        policy: RateLimitPolicy,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.policy = policy
        self._clock = clock or time.monotonic
        self._timestamps: deque[float] = deque()
        self._cooldown_until: float = 0.0

    def check_and_consume(self) -> tuple[bool, float | None]:
        """Return (allowed, retry_after_seconds). Consumes a slot when allowed."""
        now = self._clock()
        if now < self._cooldown_until:
            return False, round(self._cooldown_until - now, 3)

        cutoff = now - self.policy.window_seconds
        while self._timestamps and self._timestamps[0] <= cutoff:
            self._timestamps.popleft()

        if len(self._timestamps) >= self.policy.requests_per_window:
            retry_after = max(0.001, (self._timestamps[0] + self.policy.window_seconds) - now)
            return False, round(retry_after, 3)

        self._timestamps.append(now)
        return True, None

    def register_retry_after(self, seconds: float) -> None:
        """Apply server-directed Retry-After cooldown."""
        if self.policy.respect_retry_after and seconds > 0:
            self._cooldown_until = max(self._cooldown_until, self._clock() + seconds)


class BaseLiveSourceAdapter:
    """Base adapter for all P5-01 permitted source classes."""

    source_class: SourceClass
    adapter_name: str
    default_allowed_schemes: tuple[str, ...] = ("https", "http")

    def __init__(
        self,
        *,
        config: LiveSourceAdapterConfig | None = None,
        transport: TransportCallable | None = None,
        execution_mode: SourceExecutionMode | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.config = config or LiveSourceAdapterConfig(
            adapter_name=self.adapter_name,
            source_class=self.source_class,
            allowed_schemes=self.default_allowed_schemes,
            quota=ConnectorQuota(),
            rate_limit=RateLimitPolicy(),
        )
        self._custom_transport = transport is not None
        self._transport = transport or default_live_http_transport
        # Injected transports default to SYNTHETIC_FIXTURE unless explicitly marked LIVE.
        if execution_mode is not None:
            self.execution_mode = execution_mode
        else:
            self.execution_mode = (
                SourceExecutionMode.SYNTHETIC_FIXTURE
                if self._custom_transport
                else SourceExecutionMode.LIVE
            )
        self.rate_limiter = SlidingWindowRateLimiter(self.config.rate_limit, clock=clock)

    def validate_url(self, url: str) -> URLValidationResult:
        """Validate and canonicalize a URL against this adapter's rules."""
        return validate_source_url(
            url,
            allowed_schemes=self.config.allowed_schemes,
            allow_local_urls=self.config.allow_local_urls,
        )

    def extract_class_metadata(
        self,
        url: str,
        canonical_url: str,
        response: HttpTransportResponse,
        extracted: dict[str, Any],
    ) -> dict[str, Any]:
        """Hook for source-class-specific metadata enrichment."""
        return {}

    def fetch(self, request: LiveSourceFetchRequest) -> SourceFetchOutcome:
        """Execute a validated, rate-limited, quota-checked fetch and return a structured outcome."""
        if request.execution_mode != self.execution_mode:
            raise MixedExecutionModeError(
                f"Cannot mix execution modes: request={request.execution_mode.value}, "
                f"adapter '{self.config.adapter_name}'={self.execution_mode.value}."
            )

        started = time.perf_counter()
        validation = self.validate_url(request.url)
        if not validation.valid or not validation.canonical_url:
            status_val = (
                SourceFetchStatus.POLICY_BLOCKED
                if validation.error_code and validation.error_code.startswith("ssrf_")
                else SourceFetchStatus.VALIDATION_ERROR
            )
            return SourceFetchOutcome(
                adapter_name=self.config.adapter_name,
                source_class=self.config.source_class,
                url=request.url,
                canonical_url=validation.canonical_url,
                status=status_val,
                execution_mode=self.execution_mode,
                attempts=0,
                duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
                error_code=validation.error_code,
                error_message=validation.error_message,
            )

        allowed, retry_after = self.rate_limiter.check_and_consume()
        if not allowed:
            return SourceFetchOutcome(
                adapter_name=self.config.adapter_name,
                source_class=self.config.source_class,
                url=request.url,
                canonical_url=validation.canonical_url,
                status=SourceFetchStatus.RATE_LIMITED,
                execution_mode=self.execution_mode,
                http_status=429,
                retry_after_seconds=retry_after,
                attempts=0,
                duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
                error_code="adapter_rate_limited",
                error_message=f"Adapter '{self.config.adapter_name}' rate limit exceeded.",
            )

        max_attempts = self.config.quota.max_retries + 1
        attempts = 0
        last_error_code = "fetch_error"
        last_error_message = "Unknown fetch error"
        last_status = SourceFetchStatus.ERROR
        last_http_status: int | None = None
        last_retry_after: float | None = None

        for attempt in range(1, max_attempts + 1):
            attempts = attempt
            try:
                response = self._transport(
                    validation.canonical_url, self.config.quota.timeout_seconds
                )
            except TimeoutError as exc:
                last_status = SourceFetchStatus.TIMEOUT
                last_error_code = "timeout"
                last_error_message = str(exc) or "Request timed out."
                continue
            except urllib.error.URLError as exc:
                last_status = SourceFetchStatus.UNAVAILABLE
                last_error_code = "source_unavailable"
                last_error_message = str(exc.reason or exc)
                continue
            except Exception as exc:
                last_status = SourceFetchStatus.ERROR
                last_error_code = type(exc).__name__
                last_error_message = str(exc)
                continue

            last_http_status = response.status_code
            if response.status_code == 429:
                ra = _parse_retry_after(response.header("Retry-After"))
                if ra is not None:
                    self.rate_limiter.register_retry_after(ra)
                return SourceFetchOutcome(
                    adapter_name=self.config.adapter_name,
                    source_class=self.config.source_class,
                    url=request.url,
                    canonical_url=validation.canonical_url,
                    status=SourceFetchStatus.RATE_LIMITED,
                    execution_mode=self.execution_mode,
                    http_status=429,
                    retry_after_seconds=ra,
                    attempts=attempts,
                    duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
                    error_code="http_429_rate_limited",
                    error_message="Upstream source returned HTTP 429 Too Many Requests.",
                )

            if response.status_code in {404, 410, 500, 502, 503, 504}:
                last_status = SourceFetchStatus.UNAVAILABLE
                last_error_code = f"http_{response.status_code}"
                last_error_message = f"Upstream source unavailable (HTTP {response.status_code})."
                if response.status_code in {404, 410}:
                    break
                continue

            if response.status_code >= 400:
                return SourceFetchOutcome(
                    adapter_name=self.config.adapter_name,
                    source_class=self.config.source_class,
                    url=request.url,
                    canonical_url=validation.canonical_url,
                    status=SourceFetchStatus.ERROR,
                    execution_mode=self.execution_mode,
                    http_status=response.status_code,
                    attempts=attempts,
                    duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
                    error_code=f"http_{response.status_code}",
                    error_message=f"Upstream source returned HTTP {response.status_code}.",
                )

            raw_bytes = response.body.encode("utf-8")
            size_bytes = len(raw_bytes)
            if size_bytes > self.config.quota.max_bytes:
                return SourceFetchOutcome(
                    adapter_name=self.config.adapter_name,
                    source_class=self.config.source_class,
                    url=request.url,
                    canonical_url=validation.canonical_url,
                    status=SourceFetchStatus.QUOTA_EXCEEDED,
                    execution_mode=self.execution_mode,
                    http_status=response.status_code,
                    attempts=attempts,
                    duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
                    error_code="quota_exceeded",
                    error_message=(
                        f"Payload size {size_bytes} bytes exceeds quota "
                        f"{self.config.quota.max_bytes} bytes."
                    ),
                )

            record = self._normalize_response(
                request=request,
                canonical_url=validation.canonical_url,
                host=validation.host or "unknown",
                response=response,
                size_bytes=size_bytes,
                checksum=hashlib.sha256(raw_bytes).hexdigest(),
            )
            return SourceFetchOutcome(
                adapter_name=self.config.adapter_name,
                source_class=self.config.source_class,
                url=request.url,
                canonical_url=record.canonical_url,
                status=SourceFetchStatus.OK,
                execution_mode=self.execution_mode,
                http_status=response.status_code,
                attempts=attempts,
                duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
                record=record,
            )

        return SourceFetchOutcome(
            adapter_name=self.config.adapter_name,
            source_class=self.config.source_class,
            url=request.url,
            canonical_url=validation.canonical_url,
            status=last_status,
            execution_mode=self.execution_mode,
            http_status=last_http_status,
            retry_after_seconds=last_retry_after,
            attempts=attempts,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
            error_code=last_error_code,
            error_message=last_error_message,
        )

    def _normalize_response(
        self,
        *,
        request: LiveSourceFetchRequest,
        canonical_url: str,
        host: str,
        response: HttpTransportResponse,
        size_bytes: int,
        checksum: str,
    ) -> LiveSourceRecord:
        retrieved_at = datetime.now(UTC)
        content_type = (
            (response.header("Content-Type") or "text/plain").split(";")[0].strip().lower()
        )
        body = response.body

        extracted: dict[str, Any] = {}
        if "json" in content_type or body.lstrip().startswith(("{", "[")):
            extracted = _extract_json_metadata(body)
        elif "xml" in content_type or "rss" in content_type or "atom" in content_type:
            extracted = _extract_xml_feed_metadata(body)
        elif "html" in content_type or "<html" in body.lower() or "<title" in body.lower():
            extracted = _extract_html_metadata(body)

        published_at = extracted.get("published_at") or parse_timestamp(
            response.header("X-Published-At")
        )
        updated_at = (
            extracted.get("updated_at")
            or parse_timestamp(response.header("Last-Modified"))
            or parse_timestamp(response.header("X-Updated-At"))
        )

        title = (
            request.title_hint
            or extracted.get("title")
            or f"{self.config.source_class.value}:{host}"
        )
        publisher = request.publisher_hint or extracted.get("publisher") or host
        license_id = request.license_hint or extracted.get("license") or self.config.default_license
        source_version = extracted.get("source_version") or request.source_version
        excerpt = extracted.get("excerpt") or " ".join(body.split())[:400]

        class_meta = self.extract_class_metadata(request.url, canonical_url, response, extracted)
        merged_meta = dict(request.metadata)
        merged_meta.update(class_meta)
        merged_meta["adapter_version"] = self.config.adapter_version
        merged_meta["execution_mode"] = self.execution_mode.value

        provenance = ProvenanceMetadata(
            license=license_id,
            access_level=request.access_level or self.config.default_access_level,
            source_owner=publisher,
            retrieved_at=retrieved_at,
            source_version=source_version,
            checksum_sha256=checksum,
            extra={
                "adapter_name": self.config.adapter_name,
                "source_class": self.config.source_class.value,
                "execution_mode": self.execution_mode.value,
                "canonical_url": canonical_url,
            },
        )

        return LiveSourceRecord(
            adapter_name=self.config.adapter_name,
            source_class=self.config.source_class,
            title=title[:500],
            url=request.url,
            canonical_url=canonical_url,
            publisher=publisher,
            author=extracted.get("author"),
            license=license_id,
            content_type=content_type or "text/plain",
            content_excerpt=excerpt,
            content_hash=checksum,
            size_bytes=size_bytes,
            retrieved_at=retrieved_at,
            published_at=published_at,
            updated_at=updated_at,
            source_version=source_version,
            execution_mode=self.execution_mode,
            provenance=provenance,
            http_status=response.status_code,
            etag=response.header("ETag"),
            metadata=merged_meta,
        )


# ---------------------------------------------------------------------------
# 7 Permitted Source-Class Adapters (P5-01)
# ---------------------------------------------------------------------------


class OfficialDocsAdapter(BaseLiveSourceAdapter):
    """Adapter for official product and technical documentation."""

    source_class = SourceClass.OFFICIAL_DOCS
    adapter_name = "official_docs_adapter"

    def extract_class_metadata(
        self,
        url: str,
        canonical_url: str,
        response: HttpTransportResponse,
        extracted: dict[str, Any],
    ) -> dict[str, Any]:
        parsed = urlsplit(canonical_url)
        return {
            "source_family": "official_documentation",
            "docs_domain": parsed.hostname or "",
            "docs_path": parsed.path,
        }


class CodeRepositoryAdapter(BaseLiveSourceAdapter):
    """Adapter for source-code repositories and release notes."""

    source_class = SourceClass.CODE_REPOSITORY
    adapter_name = "code_repository_adapter"

    def extract_class_metadata(
        self,
        url: str,
        canonical_url: str,
        response: HttpTransportResponse,
        extracted: dict[str, Any],
    ) -> dict[str, Any]:
        parsed = urlsplit(canonical_url)
        segments = [seg for seg in parsed.path.split("/") if seg]
        meta: dict[str, Any] = {
            "source_family": "code_repository",
            "forge_host": parsed.hostname or "",
            "is_release_notes": "releases" in segments or "changelog" in parsed.path.lower(),
        }
        if len(segments) >= 2:
            meta["repo_owner"] = segments[0]
            meta["repo_name"] = segments[1]
        return meta


class StandardsSpecAdapter(BaseLiveSourceAdapter):
    """Adapter for standards and technical specifications (RFC, W3C, ISO, OpenAPI)."""

    source_class = SourceClass.STANDARD_SPEC
    adapter_name = "standards_spec_adapter"

    def extract_class_metadata(
        self,
        url: str,
        canonical_url: str,
        response: HttpTransportResponse,
        extracted: dict[str, Any],
    ) -> dict[str, Any]:
        rfc_match = re.search(r"rfc[-_ ]?(\d+)", canonical_url, re.IGNORECASE)
        return {
            "source_family": "standard_specification",
            "spec_identifier": f"RFC-{rfc_match.group(1)}" if rfc_match else None,
        }


class ResearchPublicationAdapter(BaseLiveSourceAdapter):
    """Adapter for research publications (arXiv, DOI, Crossref, PubMed, papers)."""

    source_class = SourceClass.RESEARCH_PUBLICATION
    adapter_name = "research_publication_adapter"

    def extract_class_metadata(
        self,
        url: str,
        canonical_url: str,
        response: HttpTransportResponse,
        extracted: dict[str, Any],
    ) -> dict[str, Any]:
        arxiv_match = re.search(r"(\d{4}\.\d{4,5}(?:v\d+)?)", canonical_url)
        doi_match = re.search(r"(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", canonical_url)
        return {
            "source_family": "research_publication",
            "arxiv_id": arxiv_match.group(1) if arxiv_match else None,
            "doi": doi_match.group(1) if doi_match else None,
        }


class PublicDatasetAdapter(BaseLiveSourceAdapter):
    """Adapter for public datasets (HTTP/HTTPS/S3/HF/Dataset URIs)."""

    source_class = SourceClass.PUBLIC_DATASET
    adapter_name = "public_dataset_adapter"
    default_allowed_schemes = ("https", "http", "s3", "hf", "dataset")

    def extract_class_metadata(
        self,
        url: str,
        canonical_url: str,
        response: HttpTransportResponse,
        extracted: dict[str, Any],
    ) -> dict[str, Any]:
        parsed = urlsplit(canonical_url)
        return {
            "source_family": "public_dataset",
            "dataset_scheme": parsed.scheme,
            "dataset_host": parsed.hostname or "",
        }


class NewsIndustryAdapter(BaseLiveSourceAdapter):
    """Adapter for news and industry sources (articles, RSS/Atom feeds, reports)."""

    source_class = SourceClass.NEWS_INDUSTRY
    adapter_name = "news_industry_adapter"

    def extract_class_metadata(
        self,
        url: str,
        canonical_url: str,
        response: HttpTransportResponse,
        extracted: dict[str, Any],
    ) -> dict[str, Any]:
        content_type = (response.header("Content-Type") or "").lower()
        return {
            "source_family": "news_industry",
            "is_syndication_feed": any(tok in content_type for tok in ("rss", "atom", "xml")),
        }


class CommunityDiscussionAdapter(BaseLiveSourceAdapter):
    """Adapter for community discussions (forums, issues, Q&A, discussion threads)."""

    source_class = SourceClass.COMMUNITY_DISCUSSION
    adapter_name = "community_discussion_adapter"

    def extract_class_metadata(
        self,
        url: str,
        canonical_url: str,
        response: HttpTransportResponse,
        extracted: dict[str, Any],
    ) -> dict[str, Any]:
        parsed = urlsplit(canonical_url)
        return {
            "source_family": "community_discussion",
            "community_host": parsed.hostname or "",
            "requires_corroboration": True,
        }


# ---------------------------------------------------------------------------
# Bridges to existing ENVIOR Discovery registries & contracts
# ---------------------------------------------------------------------------


def to_dscvrysrch_record(record: LiveSourceRecord) -> DscvrySourceRecord:
    """Convert a normalized LiveSourceRecord into a `dscvrysrch.sources.SourceRecord`."""
    return DscvrySourceRecord(
        source_id=record.source_id,
        name=record.title,
        connector_type=record.source_class.value,
        uri=record.canonical_url,
        provenance=record.provenance,
        publisher=record.publisher,
        published_at=record.published_at,
        content_hash=record.content_hash,
        access_conditions=record.provenance.access_level,
        content_type=record.content_type,
        size_bytes=record.size_bytes,
        metadata={
            **record.metadata,
            "original_url": record.url,
            "updated_at": record.updated_at.isoformat() if record.updated_at else None,
            "execution_mode": record.execution_mode.value,
        },
    )


def to_contract_source_record(record: LiveSourceRecord) -> ContractSourceRecord:
    """Convert a normalized LiveSourceRecord into a `discovery_contracts.models.SourceRecord`."""
    return ContractSourceRecord(
        id=record.source_id,
        source_uri=record.canonical_url,
        source_type=record.source_class.value,
        publisher=record.publisher,
        retrieved_at=record.retrieved_at,
        content_hash=record.content_hash,
        license_terms=record.license,
        connector_version=record.metadata.get("adapter_version", "1.0.0"),
    )


# ---------------------------------------------------------------------------
# Registry & Orchestrator
# ---------------------------------------------------------------------------


class LiveSourceAdapterRegistry:
    """Manages all 7 permitted live-source adapters with strict live/synthetic partitioning."""

    def __init__(
        self,
        adapters: list[BaseLiveSourceAdapter] | None = None,
        *,
        source_registry: SourceRegistry | None = None,
    ) -> None:
        self._adapters: dict[SourceClass, BaseLiveSourceAdapter] = {}
        self._live_records: dict[str, LiveSourceRecord] = {}
        self._synthetic_records: dict[str, LiveSourceRecord] = {}
        self._outcomes: list[SourceFetchOutcome] = []
        self.source_registry = source_registry or SourceRegistry()

        defaults = adapters or [
            OfficialDocsAdapter(),
            CodeRepositoryAdapter(),
            StandardsSpecAdapter(),
            ResearchPublicationAdapter(),
            PublicDatasetAdapter(),
            NewsIndustryAdapter(),
            CommunityDiscussionAdapter(),
        ]
        for adapter in defaults:
            self.register(adapter)

    def register(self, adapter: BaseLiveSourceAdapter) -> None:
        self._adapters[adapter.config.source_class] = adapter

    def get_adapter(self, source_class: SourceClass) -> BaseLiveSourceAdapter:
        adapter = self._adapters.get(source_class)
        if adapter is None:
            raise KeyError(
                f"No live-source adapter registered for source_class='{source_class.value}'."
            )
        return adapter

    def list_adapters(self) -> list[dict[str, Any]]:
        return [
            {
                "adapter_name": adapter.config.adapter_name,
                "source_class": adapter.config.source_class.value,
                "execution_mode": adapter.execution_mode.value,
                "allowed_schemes": list(adapter.config.allowed_schemes),
                "allow_local_urls": adapter.config.allow_local_urls,
                "rate_limit": adapter.config.rate_limit.model_dump(mode="json"),
                "quota": adapter.config.quota.model_dump(mode="json"),
                "adapter_version": adapter.config.adapter_version,
            }
            for adapter in self._adapters.values()
        ]

    def validate_url(self, source_class: SourceClass, url: str) -> URLValidationResult:
        return self.get_adapter(source_class).validate_url(url)

    def fetch(self, request: LiveSourceFetchRequest) -> SourceFetchOutcome:
        adapter = self.get_adapter(request.source_class)
        outcome = adapter.fetch(request)
        self._outcomes.append(outcome)

        if outcome.status == SourceFetchStatus.OK and outcome.record is not None:
            record = outcome.record
            if record.execution_mode == SourceExecutionMode.LIVE:
                self._live_records[record.source_id] = record
                self.source_registry.register_source(
                    source_id=record.source_id,
                    name=record.title,
                    connector_type=record.source_class.value,
                    uri=record.canonical_url,
                    provenance=record.provenance,
                    publisher=record.publisher,
                    published_at=record.published_at,
                    content_hash=record.content_hash,
                    content_type=record.content_type,
                    size_bytes=record.size_bytes,
                    metadata=record.metadata,
                )
            else:
                # Synthetic fixture records are stored strictly separately and never pushed
                # into the canonical live SourceRegistry.
                self._synthetic_records[record.source_id] = record

        return outcome

    def fetch_batch(self, batch: LiveSourceBatchRequest) -> LiveSourceBatchResult:
        """Execute a batch fetch while rejecting any mixed live + synthetic items."""
        for item in batch.items:
            if item.execution_mode != batch.execution_mode:
                raise MixedExecutionModeError(
                    f"Batch execution_mode={batch.execution_mode.value} cannot include "
                    f"item with execution_mode={item.execution_mode.value}."
                )

        outcomes: list[SourceFetchOutcome] = []
        records: list[LiveSourceRecord] = []
        rate_limited = 0
        unavailable = 0
        failed = 0

        for item in batch.items:
            outcome = self.fetch(item)
            outcomes.append(outcome)
            if outcome.status == SourceFetchStatus.OK and outcome.record is not None:
                records.append(outcome.record)
            else:
                failed += 1
                if outcome.status == SourceFetchStatus.RATE_LIMITED:
                    rate_limited += 1
                elif outcome.status == SourceFetchStatus.UNAVAILABLE:
                    unavailable += 1

        return LiveSourceBatchResult(
            execution_mode=batch.execution_mode,
            total_requested=len(batch.items),
            succeeded=len(records),
            failed=failed,
            rate_limited=rate_limited,
            unavailable=unavailable,
            records=records,
            outcomes=outcomes,
        )

    def list_records(
        self,
        *,
        execution_mode: SourceExecutionMode = SourceExecutionMode.LIVE,
        source_class: SourceClass | None = None,
    ) -> list[LiveSourceRecord]:
        """Return records strictly partitioned by execution_mode (defaults to LIVE)."""
        bucket = (
            self._live_records
            if execution_mode == SourceExecutionMode.LIVE
            else self._synthetic_records
        )
        records = list(bucket.values())
        if source_class is not None:
            records = [r for r in records if r.source_class == source_class]
        return records

    def list_outcomes(
        self,
        *,
        execution_mode: SourceExecutionMode | None = None,
        status: SourceFetchStatus | None = None,
        source_class: SourceClass | None = None,
    ) -> list[SourceFetchOutcome]:
        """Return recorded fetch outcomes including rate limits, errors, and unavailable sources."""
        items = list(self._outcomes)
        if execution_mode is not None:
            items = [o for o in items if o.execution_mode == execution_mode]
        if status is not None:
            items = [o for o in items if o.status == status]
        if source_class is not None:
            items = [o for o in items if o.source_class == source_class]
        return items

    def diagnostics(self) -> AdapterDiagnosticsSummary:
        """Compute aggregate operational diagnostics across all recorded outcomes."""
        summary = AdapterDiagnosticsSummary(total_events=len(self._outcomes))
        by_class: dict[str, int] = {}
        for o in self._outcomes:
            if o.execution_mode == SourceExecutionMode.LIVE:
                summary.live_events += 1
            else:
                summary.synthetic_events += 1

            cls_key = o.source_class.value
            by_class[cls_key] = by_class.get(cls_key, 0) + 1

            if o.status == SourceFetchStatus.OK:
                summary.ok_count += 1
            elif o.status == SourceFetchStatus.RATE_LIMITED:
                summary.rate_limited_count += 1
            elif o.status == SourceFetchStatus.UNAVAILABLE:
                summary.unavailable_count += 1
            elif o.status == SourceFetchStatus.TIMEOUT:
                summary.timeout_count += 1
            elif o.status == SourceFetchStatus.VALIDATION_ERROR:
                summary.validation_error_count += 1
            elif o.status == SourceFetchStatus.QUOTA_EXCEEDED:
                summary.quota_exceeded_count += 1
            elif o.status == SourceFetchStatus.POLICY_BLOCKED:
                summary.policy_blocked_count += 1
            else:
                summary.error_count += 1

        summary.by_source_class = by_class
        return summary
