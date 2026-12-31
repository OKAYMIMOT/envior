"""Unit and API tests for P5-01 Live-Source Adapter Framework."""

from __future__ import annotations

import json
import sys
import urllib.error
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.live_source_routes import (  # noqa: E402
    reset_live_source_registry,
)
from app.live_source_routes import (  # noqa: E402
    router as live_source_router,
)

from packages.common_models.live_source_adapters import (  # noqa: E402
    LiveSourceAdapterConfig,
    LiveSourceBatchRequest,
    LiveSourceFetchRequest,
    RateLimitPolicy,
    SourceClass,
    SourceExecutionMode,
    SourceFetchStatus,
)
from packages.dscvrysrch.sources import ConnectorQuota  # noqa: E402
from workers.intelligence.live_source_adapters import (  # noqa: E402
    L3_VERIFIED_CAPABILITIES,
    CodeRepositoryAdapter,
    CommunityDiscussionAdapter,
    HttpTransportResponse,
    LiveSourceAdapterRegistry,
    MixedExecutionModeError,
    NewsIndustryAdapter,
    OfficialDocsAdapter,
    PublicDatasetAdapter,
    ResearchPublicationAdapter,
    StandardsSpecAdapter,
    to_contract_source_record,
    to_dscvrysrch_record,
    validate_source_url,
)

# ---------------------------------------------------------------------------
# Synthetic fixtures (strictly tagged SYNTHETIC_FIXTURE — never mixed with LIVE)
# ---------------------------------------------------------------------------


def _fixture_transport(url: str, timeout: float) -> HttpTransportResponse:
    if "docs.python.org" in url:
        return HttpTransportResponse(
            status_code=200,
            headers={
                "Content-Type": "text/html; charset=utf-8",
                "Last-Modified": "Wed, 15 Jan 2025 12:30:00 GMT",
                "ETag": '"py-docs-v313"',
            },
            body=(
                "<html><head>"
                "<title>Python 3.13 asyncio Documentation</title>"
                '<meta name="article:published_time" content="2024-10-07T08:00:00Z">'
                '<meta name="publisher" content="Python Software Foundation">'
                '<meta name="license" content="PSF-2.0">'
                "</head><body><p>Asynchronous I/O framework documentation.</p></body></html>"
            ),
        )
    if "github.com" in url:
        return HttpTransportResponse(
            status_code=200,
            headers={"Content-Type": "application/json"},
            body=json.dumps(
                {
                    "full_name": "fastapi/fastapi",
                    "tag_name": "0.115.0",
                    "published_at": "2024-09-18T10:00:00Z",
                    "updated_at": "2025-01-10T14:20:00Z",
                    "owner": {"login": "fastapi"},
                    "license": {"spdx_id": "MIT"},
                    "description": "FastAPI framework, high performance, easy to learn.",
                }
            ),
        )
    if "rfc-editor.org" in url:
        return HttpTransportResponse(
            status_code=200,
            headers={
                "Content-Type": "text/html",
                "Last-Modified": "Mon, 06 Jun 2022 00:00:00 GMT",
            },
            body=(
                "<html><head><title>RFC 9110: HTTP Semantics</title>"
                '<meta name="dc.date.issued" content="2022-06-06T00:00:00Z">'
                '<meta name="dc.publisher" content="IETF">'
                "</head><body>HTTP Semantics specification.</body></html>"
            ),
        )
    if "arxiv.org" in url:
        return HttpTransportResponse(
            status_code=200,
            headers={"Content-Type": "application/atom+xml"},
            body=(
                '<?xml version="1.0" encoding="UTF-8"?>'
                "<feed><entry>"
                "<title>Attention Is All You Need</title>"
                "<published>2017-06-12T17:57:34Z</published>"
                "<updated>2023-08-02T00:41:18Z</updated>"
                "<author><name>Ashish Vaswani</name></author>"
                "<summary>The dominant sequence transduction models...</summary>"
                "</entry></feed>"
            ),
        )
    if url.startswith("hf://") or "huggingface.co" in url:
        return HttpTransportResponse(
            status_code=200,
            headers={"Content-Type": "application/json"},
            body=json.dumps(
                {
                    "id": "squad",
                    "created_at": "2020-05-01T00:00:00Z",
                    "last_modified": "2024-11-01T09:00:00Z",
                    "license": "CC-BY-SA-4.0",
                    "description": "Stanford Question Answering Dataset.",
                }
            ),
        )
    if "news.example.com" in url:
        return HttpTransportResponse(
            status_code=200,
            headers={"Content-Type": "application/rss+xml"},
            body=(
                "<rss><channel><item>"
                "<title>AI Infrastructure Industry Report 2025</title>"
                "<pubDate>Tue, 14 Jan 2025 09:00:00 GMT</pubDate>"
                "<lastBuildDate>Wed, 15 Jan 2025 11:00:00 GMT</lastBuildDate>"
                "<description>Key trends in AI software foundries.</description>"
                "</item></channel></rss>"
            ),
        )
    if "community.example.org" in url:
        return HttpTransportResponse(
            status_code=200,
            headers={"Content-Type": "application/json"},
            body=json.dumps(
                {
                    "title": "Best practices for deterministic verification gates",
                    "created_at": "2025-01-05T16:00:00Z",
                    "updated_at": "2025-01-12T18:30:00Z",
                    "author": "eng-community-user",
                    "body": "Always isolate synthetic fixtures from live verification runs.",
                }
            ),
        )
    return HttpTransportResponse(status_code=404, body="Not found")


def _build_synthetic_registry(
    *,
    rate_limit: RateLimitPolicy | None = None,
    quota: ConnectorQuota | None = None,
    clock=None,
) -> LiveSourceAdapterRegistry:
    rl = rate_limit or RateLimitPolicy(requests_per_window=60, window_seconds=60.0)
    q = quota or ConnectorQuota(max_bytes=1024 * 1024, max_retries=1)
    adapter_classes = [
        OfficialDocsAdapter,
        CodeRepositoryAdapter,
        StandardsSpecAdapter,
        ResearchPublicationAdapter,
        PublicDatasetAdapter,
        NewsIndustryAdapter,
        CommunityDiscussionAdapter,
    ]
    adapters = []
    for cls in adapter_classes:
        cfg = LiveSourceAdapterConfig(
            adapter_name=cls.adapter_name,
            source_class=cls.source_class,
            allowed_schemes=cls.default_allowed_schemes,
            quota=q,
            rate_limit=rl,
        )
        adapters.append(
            cls(
                config=cfg,
                transport=_fixture_transport,
                execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
                clock=clock,
            )
        )
    return LiveSourceAdapterRegistry(adapters=adapters)


# ---------------------------------------------------------------------------
# 1. All 7 Permitted Source-Class Adapters Return Normalized Records
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source_class", "url", "expected_meta_key"),
    [
        (
            SourceClass.OFFICIAL_DOCS,
            "https://docs.python.org/3/library/asyncio.html#tasks",
            "docs_domain",
        ),
        (
            SourceClass.CODE_REPOSITORY,
            "https://github.com/fastapi/fastapi/releases/tag/0.115.0",
            "repo_name",
        ),
        (
            SourceClass.STANDARD_SPEC,
            "https://www.rfc-editor.org/rfc/rfc9110.html",
            "spec_identifier",
        ),
        (SourceClass.RESEARCH_PUBLICATION, "https://arxiv.org/abs/1706.03762", "arxiv_id"),
        (SourceClass.PUBLIC_DATASET, "hf://datasets/rajpurkar/squad", "dataset_scheme"),
        (
            SourceClass.NEWS_INDUSTRY,
            "https://news.example.com/feeds/ai-report.xml",
            "is_syndication_feed",
        ),
        (
            SourceClass.COMMUNITY_DISCUSSION,
            "https://community.example.org/t/deterministic-gates/42",
            "requires_corroboration",
        ),
    ],
)
def test_all_seven_source_classes_return_normalized_records(
    source_class: SourceClass,
    url: str,
    expected_meta_key: str,
) -> None:
    registry = _build_synthetic_registry()
    outcome = registry.fetch(
        LiveSourceFetchRequest(
            source_class=source_class,
            url=url,
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert outcome.status == SourceFetchStatus.OK
    assert outcome.record is not None

    record = outcome.record
    assert record.source_class == source_class
    assert record.url == url
    assert "#" not in record.canonical_url
    assert len(record.content_hash) == 64
    assert record.size_bytes > 0
    assert expected_meta_key in record.metadata
    assert record.provenance.checksum_sha256 == record.content_hash
    assert record.execution_mode == SourceExecutionMode.SYNTHETIC_FIXTURE


# ---------------------------------------------------------------------------
# 2. Separate Retrieval Time vs Publication Time vs Update Time
# ---------------------------------------------------------------------------


def test_retrieval_time_and_publication_update_times_are_separate_fields() -> None:
    registry = _build_synthetic_registry()
    outcome = registry.fetch(
        LiveSourceFetchRequest(
            source_class=SourceClass.OFFICIAL_DOCS,
            url="https://docs.python.org/3/library/asyncio.html",
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert outcome.status == SourceFetchStatus.OK
    assert outcome.record is not None
    rec = outcome.record

    assert rec.published_at == datetime(2024, 10, 7, 8, 0, 0, tzinfo=UTC)
    assert rec.updated_at == datetime(2025, 1, 15, 12, 30, 0, tzinfo=UTC)
    assert rec.retrieved_at.tzinfo == UTC
    assert rec.retrieved_at != rec.published_at
    assert rec.retrieved_at != rec.updated_at
    assert rec.published_at != rec.updated_at
    assert rec.provenance.retrieved_at == rec.retrieved_at


# ---------------------------------------------------------------------------
# 3. Source URL Validation & Retention (including SSRF protection)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bad_url", "expected_code"),
    [
        ("file:///etc/passwd", "unsupported_scheme"),
        ("javascript:alert(1)", "unsupported_scheme"),
        ("https://user:pass@docs.python.org/3/", "embedded_credentials_forbidden"),
        ("http://localhost:8000/admin", "ssrf_blocked_host"),
        ("http://127.0.0.1:8080/internal", "ssrf_blocked_ip"),
        ("http://169.254.169.254/latest/meta-data/", "ssrf_blocked_ip"),
        ("http://10.0.0.5/secret", "ssrf_blocked_ip"),
        ("https://service.internal/api", "ssrf_blocked_host"),
        ("https://docs.python.org/has space", "invalid_url_format"),
    ],
)
def test_invalid_and_ssrf_urls_are_rejected(bad_url: str, expected_code: str) -> None:
    res = validate_source_url(bad_url)
    assert not res.valid
    assert res.error_code == expected_code

    registry = _build_synthetic_registry()
    outcome = registry.fetch(
        LiveSourceFetchRequest(
            source_class=SourceClass.OFFICIAL_DOCS,
            url=bad_url,
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert outcome.record is None
    assert outcome.url == bad_url
    assert outcome.status in {SourceFetchStatus.VALIDATION_ERROR, SourceFetchStatus.POLICY_BLOCKED}
    assert outcome.error_code == expected_code


def test_valid_url_is_canonicalized_and_original_url_retained() -> None:
    raw = "HTTPS://Docs.Python.Org/3/library/asyncio.html?highlight=task#section-1"
    res = validate_source_url(raw)
    assert res.valid
    assert res.canonical_url == "https://docs.python.org/3/library/asyncio.html?highlight=task"
    assert res.url == raw


# ---------------------------------------------------------------------------
# 4. Rate Limits, Errors, Timeouts, Quota, and Unavailable Sources Recorded
# ---------------------------------------------------------------------------


def test_local_rate_limit_is_enforced_and_recorded() -> None:
    now = [100.0]
    registry = _build_synthetic_registry(
        rate_limit=RateLimitPolicy(requests_per_window=2, window_seconds=60.0),
        clock=lambda: now[0],
    )
    req = LiveSourceFetchRequest(
        source_class=SourceClass.OFFICIAL_DOCS,
        url="https://docs.python.org/3/library/asyncio.html",
        execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
    )
    assert registry.fetch(req).status == SourceFetchStatus.OK
    assert registry.fetch(req).status == SourceFetchStatus.OK
    third = registry.fetch(req)
    assert third.status == SourceFetchStatus.RATE_LIMITED
    assert third.http_status == 429
    assert third.retry_after_seconds is not None and third.retry_after_seconds > 0

    diag = registry.diagnostics()
    assert diag.ok_count == 2
    assert diag.rate_limited_count == 1


def test_http_429_retry_after_and_unavailable_and_timeout_and_quota_recorded() -> None:
    now = [200.0]

    def _faulty_transport(url: str, timeout: float) -> HttpTransportResponse:
        if "rate-limited" in url:
            return HttpTransportResponse(
                status_code=429,
                headers={"Retry-After": "15"},
                body="Too many requests",
            )
        if "unavailable" in url:
            return HttpTransportResponse(status_code=503, body="Service Unavailable")
        if "timeout" in url:
            raise TimeoutError("Socket read timed out")
        if "dns-down" in url:
            raise urllib.error.URLError("Name or service not known")
        if "huge" in url:
            return HttpTransportResponse(status_code=200, body="x" * 2048)
        return HttpTransportResponse(status_code=403, body="Forbidden")

    adapter = NewsIndustryAdapter(
        config=LiveSourceAdapterConfig(
            adapter_name="news_industry_adapter",
            source_class=SourceClass.NEWS_INDUSTRY,
            quota=ConnectorQuota(max_bytes=512, max_retries=0),
            rate_limit=RateLimitPolicy(requests_per_window=20, window_seconds=60.0),
        ),
        transport=_faulty_transport,
        execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        clock=lambda: now[0],
    )
    registry = LiveSourceAdapterRegistry(adapters=[adapter])

    # 1) Unavailable (503)
    o_unavail = registry.fetch(
        LiveSourceFetchRequest(
            source_class=SourceClass.NEWS_INDUSTRY,
            url="https://news.example.com/unavailable",
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert o_unavail.status == SourceFetchStatus.UNAVAILABLE
    assert o_unavail.http_status == 503

    # 2) DNS / network unreachable (URLError)
    o_dns = registry.fetch(
        LiveSourceFetchRequest(
            source_class=SourceClass.NEWS_INDUSTRY,
            url="https://news.example.com/dns-down",
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert o_dns.status == SourceFetchStatus.UNAVAILABLE

    # 3) Timeout
    o_timeout = registry.fetch(
        LiveSourceFetchRequest(
            source_class=SourceClass.NEWS_INDUSTRY,
            url="https://news.example.com/timeout",
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert o_timeout.status == SourceFetchStatus.TIMEOUT

    # 4) Quota exceeded
    o_quota = registry.fetch(
        LiveSourceFetchRequest(
            source_class=SourceClass.NEWS_INDUSTRY,
            url="https://news.example.com/huge",
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert o_quota.status == SourceFetchStatus.QUOTA_EXCEEDED

    # 5) Generic HTTP 403 error
    o_err = registry.fetch(
        LiveSourceFetchRequest(
            source_class=SourceClass.NEWS_INDUSTRY,
            url="https://news.example.com/forbidden",
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert o_err.status == SourceFetchStatus.ERROR
    assert o_err.http_status == 403

    # 6) Upstream HTTP 429 triggers Retry-After cooldown for subsequent request
    o_429 = registry.fetch(
        LiveSourceFetchRequest(
            source_class=SourceClass.NEWS_INDUSTRY,
            url="https://news.example.com/rate-limited",
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert o_429.status == SourceFetchStatus.RATE_LIMITED
    assert o_429.retry_after_seconds == 15.0

    o_cooldown = registry.fetch(
        LiveSourceFetchRequest(
            source_class=SourceClass.NEWS_INDUSTRY,
            url="https://news.example.com/unavailable",
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert o_cooldown.status == SourceFetchStatus.RATE_LIMITED
    assert o_cooldown.attempts == 0

    diag = registry.diagnostics()
    assert diag.unavailable_count == 2
    assert diag.timeout_count == 1
    assert diag.quota_exceeded_count == 1
    assert diag.error_count == 1
    assert diag.rate_limited_count == 2


# ---------------------------------------------------------------------------
# 5. Strict Separation of Synthetic Fixtures vs Live-Source Results
# ---------------------------------------------------------------------------


def test_synthetic_fixtures_cannot_mix_with_live_results() -> None:
    registry = _build_synthetic_registry()

    # Requesting LIVE mode on a synthetic adapter raises MixedExecutionModeError.
    with pytest.raises(MixedExecutionModeError):
        registry.fetch(
            LiveSourceFetchRequest(
                source_class=SourceClass.OFFICIAL_DOCS,
                url="https://docs.python.org/3/library/asyncio.html",
                execution_mode=SourceExecutionMode.LIVE,
            )
        )

    # Running a valid synthetic fetch stores it ONLY in the synthetic bucket.
    outcome = registry.fetch(
        LiveSourceFetchRequest(
            source_class=SourceClass.OFFICIAL_DOCS,
            url="https://docs.python.org/3/library/asyncio.html",
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert outcome.status == SourceFetchStatus.OK
    assert registry.list_records(execution_mode=SourceExecutionMode.LIVE) == []
    assert len(registry.list_records(execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE)) == 1
    # Canonical live SourceRegistry must remain untouched by synthetic fixtures.
    assert registry.source_registry.list_sources() == []

    # Mixed batch request is rejected before execution.
    with pytest.raises(MixedExecutionModeError):
        registry.fetch_batch(
            LiveSourceBatchRequest(
                execution_mode=SourceExecutionMode.LIVE,
                items=[
                    LiveSourceFetchRequest(
                        source_class=SourceClass.OFFICIAL_DOCS,
                        url="https://docs.python.org/3/library/asyncio.html",
                        execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
                    )
                ],
            )
        )


def test_default_registry_uses_live_mode_for_all_seven_adapters() -> None:
    live_registry = LiveSourceAdapterRegistry()
    adapters = live_registry.list_adapters()
    assert len(adapters) == 7
    assert {a["source_class"] for a in adapters} == {c.value for c in SourceClass}
    assert all(a["execution_mode"] == SourceExecutionMode.LIVE.value for a in adapters)


# ---------------------------------------------------------------------------
# 6. Bridges to Existing ENVIOR Discovery Contracts & Registries
# ---------------------------------------------------------------------------


def test_bridge_conversions_to_dscvrysrch_and_discovery_contracts() -> None:
    registry = _build_synthetic_registry()
    outcome = registry.fetch(
        LiveSourceFetchRequest(
            source_class=SourceClass.CODE_REPOSITORY,
            url="https://github.com/fastapi/fastapi/releases/tag/0.115.0",
            execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE,
        )
    )
    assert outcome.record is not None

    dscvry_rec = to_dscvrysrch_record(outcome.record)
    assert dscvry_rec.source_id == outcome.record.source_id
    assert dscvry_rec.connector_type == "code_repository"
    assert dscvry_rec.content_hash == outcome.record.content_hash
    assert dscvry_rec.published_at == outcome.record.published_at

    contract_rec = to_contract_source_record(outcome.record)
    assert contract_rec.id == outcome.record.source_id
    assert contract_rec.source_uri == outcome.record.canonical_url
    assert contract_rec.retrieved_at == outcome.record.retrieved_at
    assert contract_rec.license_terms == "MIT"


# ---------------------------------------------------------------------------
# 7. FastAPI Control Plane Routes & L3 Capability Verification
# ---------------------------------------------------------------------------


def test_control_plane_live_source_routes() -> None:
    reset_live_source_registry(_build_synthetic_registry())
    app = FastAPI()
    app.include_router(live_source_router)
    client = TestClient(app)

    caps_resp = client.get("/api/v1/discovery/live-sources/capabilities/l3")
    assert caps_resp.status_code == 200
    assert set(caps_resp.json().keys()) == set(L3_VERIFIED_CAPABILITIES.keys())

    adapters_resp = client.get("/api/v1/discovery/live-sources/adapters")
    assert adapters_resp.status_code == 200
    assert len(adapters_resp.json()) == 7

    val_resp = client.post(
        "/api/v1/discovery/live-sources/validate-url",
        json={"source_class": "public_dataset", "url": "hf://datasets/rajpurkar/squad"},
    )
    assert val_resp.status_code == 200
    assert val_resp.json()["valid"] is True

    # Mixed mode via API returns 409 Conflict
    conflict_resp = client.post(
        "/api/v1/discovery/live-sources/fetch",
        json={
            "source_class": "official_docs",
            "url": "https://docs.python.org/3/library/asyncio.html",
            "execution_mode": "live",
        },
    )
    assert conflict_resp.status_code == 409

    # Batch synthetic fetch succeeds and stays isolated from live records
    batch_resp = client.post(
        "/api/v1/discovery/live-sources/fetch/batch",
        json={
            "execution_mode": "synthetic_fixture",
            "items": [
                {
                    "source_class": "official_docs",
                    "url": "https://docs.python.org/3/library/asyncio.html",
                    "execution_mode": "synthetic_fixture",
                },
                {
                    "source_class": "research_publication",
                    "url": "https://arxiv.org/abs/1706.03762",
                    "execution_mode": "synthetic_fixture",
                },
            ],
        },
    )
    assert batch_resp.status_code == 200
    batch_data = batch_resp.json()
    assert batch_data["succeeded"] == 2
    assert batch_data["failed"] == 0

    # Default GET /records (execution_mode=live) must NOT return synthetic records
    live_recs_resp = client.get("/api/v1/discovery/live-sources/records")
    assert live_recs_resp.status_code == 200
    assert live_recs_resp.json() == []

    # Explicitly querying synthetic_fixture returns the 2 synthetic records
    syn_recs_resp = client.get(
        "/api/v1/discovery/live-sources/records?execution_mode=synthetic_fixture"
    )
    assert syn_recs_resp.status_code == 200
    assert len(syn_recs_resp.json()) == 2

    diag_resp = client.get("/api/v1/discovery/live-sources/diagnostics")
    assert diag_resp.status_code == 200
    assert diag_resp.json()["ok_count"] == 2
    assert diag_resp.json()["synthetic_events"] == 2
    assert diag_resp.json()["live_events"] == 0
