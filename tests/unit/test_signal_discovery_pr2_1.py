"""Unit tests for PR 2.1 — Signal discovery from approved public sources and configured feeds."""

from __future__ import annotations

from datetime import datetime

from packages.frontier.signal_discovery import (
    ConfiguredFeed,
    RetrievalContext,
    SignalDiscoveryCollector,
    compute_deduplication_key,
)
from packages.frontier.signals import ApprovedSourceRecord


def test_collect_from_approved_public_sources_has_required_fields() -> None:
    collector = SignalDiscoveryCollector()
    sources = [
        ApprovedSourceRecord(
            source_id="pub-1",
            title="Transit Delay Report",
            content="Commuters face recurring complaints and severe bottleneck delays.",
            citation_locator="https://example.org/transit#L1",
            approved=True,
            metadata={"url": "https://example.org/transit"},
        )
    ]

    result = collector.collect(sources=sources)

    assert len(result.signals) >= 1
    assert result.rejected_sources == []
    for item in result.signals:
        assert item.source == "pub-1"
        assert isinstance(item.timestamp, datetime)
        assert isinstance(item.retrieval_context, RetrievalContext)
        assert item.retrieval_context.feed_id == "direct"
        assert item.retrieval_context.source_url == "https://example.org/transit"
        assert len(item.deduplication_key) == 64


def test_collect_from_configured_feeds_and_fetcher() -> None:
    collector = SignalDiscoveryCollector()
    feed_inline = ConfiguredFeed(
        feed_id="feed-rss-1",
        name="Public Health Feed",
        feed_type="rss",
        url="https://health.example.org/rss",
        approved=True,
        records=[
            ApprovedSourceRecord(
                source_id="clinic-1",
                content="Clinics report a shortage of staff and long waiting list.",
                approved=True,
            )
        ],
    )
    feed_dynamic = ConfiguredFeed(
        feed_id="feed-api-2",
        name="Civic Issues API",
        feed_type="api",
        url="https://civic.example.org/api",
        approved=True,
    )

    def fetch_civic(feed: ConfiguredFeed) -> list[ApprovedSourceRecord]:
        return [
            ApprovedSourceRecord(
                source_id="civic-42",
                content="Users report broken portal and repeated timeout failures.",
                approved=True,
            )
        ]

    result = collector.collect(
        feeds=[feed_inline, feed_dynamic],
        feed_fetchers={"feed-api-2": fetch_civic},
    )

    sources_found = {s.source for s in result.signals}
    assert "clinic-1" in sources_found
    assert "civic-42" in sources_found
    feed_ids = {s.retrieval_context.feed_id for s in result.signals}
    assert "feed-rss-1" in feed_ids
    assert "feed-api-2" in feed_ids


def test_rejects_unapproved_sources_and_feeds() -> None:
    collector = SignalDiscoveryCollector()
    sources = [
        ApprovedSourceRecord(
            source_id="unapproved-src",
            content="Broken system with recurring complaint.",
            approved=False,
        )
    ]
    feeds = [
        ConfiguredFeed(
            feed_id="unapproved-feed",
            name="Private Feed",
            approved=False,
            records=[
                ApprovedSourceRecord(
                    source_id="hidden-1",
                    content="Severe outage and failure.",
                    approved=True,
                )
            ],
        )
    ]

    result = collector.collect(sources=sources, feeds=feeds)

    assert result.signals == []
    assert result.rejected_sources == ["unapproved-src"]
    assert result.rejected_feeds == ["unapproved-feed"]


def test_deduplication_key_is_deterministic_and_deduplicates() -> None:
    key1 = compute_deduplication_key("pub-1", "process_failure", "Severe bottleneck delays")
    key2 = compute_deduplication_key(" PUB-1 ", "process_failure", "severe bottleneck delays ")
    assert key1 == key2

    collector = SignalDiscoveryCollector()
    dup_record = ApprovedSourceRecord(
        source_id="pub-dup",
        content="Users report recurring complaint about broken checkout.",
        approved=True,
    )
    feed = ConfiguredFeed(
        feed_id="feed-dup",
        name="Dup Feed",
        approved=True,
        records=[dup_record],
    )

    result = collector.collect(sources=[dup_record], feeds=[feed])

    assert len(result.signals) >= 1
    assert result.deduplicated_count >= 1
    keys = [s.deduplication_key for s in result.signals]
    assert len(keys) == len(set(keys))
