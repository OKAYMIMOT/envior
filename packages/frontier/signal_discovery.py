"""PR 2.1 — Signal discovery from approved public sources and configured feeds."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.frontier.signals import (
    ApprovedSourceRecord,
    ProblemSignal,
    ProblemSignalDiscoverer,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def compute_deduplication_key(source: str, category: str, summary: str) -> str:
    """Compute a deterministic SHA-256 deduplication key for a candidate signal."""
    normalized = f"{source.strip().lower()}|{category.strip().lower()}|{summary.strip().lower()}"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class RetrievalContext(BaseModel):
    """Metadata describing how and where a signal was retrieved."""

    feed_id: str = "direct"
    feed_name: str = "direct_source"
    feed_type: str = "public_source"
    source_url: str = ""
    retrieved_at: datetime = Field(default_factory=_utc_now)
    metadata: dict[str, str] = Field(default_factory=dict)


class ConfiguredFeed(BaseModel):
    """A configured public feed from which candidate signals are collected."""

    feed_id: str = Field(default_factory=lambda: f"feed-{uuid4().hex[:8]}")
    name: str
    feed_type: str = "rss"
    url: str = ""
    approved: bool = True
    records: list[ApprovedSourceRecord] = Field(default_factory=list)


class DiscoveredSignal(BaseModel):
    """A candidate signal with source, timestamp, retrieval context, and deduplication key."""

    signal: ProblemSignal
    source: str
    timestamp: datetime = Field(default_factory=_utc_now)
    retrieval_context: RetrievalContext
    deduplication_key: str


class SignalCollectionResult(BaseModel):
    """Result of collecting candidate signals from approved sources and feeds."""

    signals: list[DiscoveredSignal] = Field(default_factory=list)
    rejected_sources: list[str] = Field(default_factory=list)
    rejected_feeds: list[str] = Field(default_factory=list)
    deduplicated_count: int = 0


class SignalDiscoveryCollector:
    """Collects candidate signals from approved public sources and configured feeds."""

    def __init__(self, discoverer: ProblemSignalDiscoverer | None = None) -> None:
        self._discoverer = discoverer or ProblemSignalDiscoverer()

    def collect(
        self,
        sources: list[ApprovedSourceRecord] | None = None,
        feeds: list[ConfiguredFeed] | None = None,
        feed_fetchers: dict[str, Callable[[ConfiguredFeed], list[ApprovedSourceRecord]]]
        | None = None,
    ) -> SignalCollectionResult:
        """Collect, enrich, and deduplicate candidate signals from approved sources and feeds."""
        collected: list[DiscoveredSignal] = []
        rejected_sources: list[str] = []
        rejected_feeds: list[str] = []
        seen_keys: set[str] = set()
        deduplicated_count = 0

        def _process_records(
            records: list[ApprovedSourceRecord],
            context_factory: Callable[[ApprovedSourceRecord], RetrievalContext],
        ) -> None:
            nonlocal deduplicated_count
            result = self._discoverer.discover(records)
            rejected_sources.extend(result.rejected_unapproved_sources)
            record_map = {r.source_id: r for r in records}

            for sig in result.signals:
                src_id = sig.evidence.source_id
                rec = record_map.get(src_id)
                ctx = context_factory(rec) if rec else RetrievalContext(source_url=src_id)
                dedup_key = compute_deduplication_key(src_id, sig.category.value, sig.summary)
                if dedup_key in seen_keys:
                    deduplicated_count += 1
                    continue
                seen_keys.add(dedup_key)
                collected.append(
                    DiscoveredSignal(
                        signal=sig,
                        source=src_id,
                        timestamp=ctx.retrieved_at,
                        retrieval_context=ctx,
                        deduplication_key=dedup_key,
                    )
                )

        if sources:
            _process_records(
                sources,
                lambda rec: RetrievalContext(
                    feed_id="direct",
                    feed_name="direct_source",
                    feed_type="public_source",
                    source_url=rec.metadata.get("url", rec.citation_locator),
                    metadata=dict(rec.metadata),
                ),
            )

        for feed in feeds or []:
            if not feed.approved:
                rejected_feeds.append(feed.feed_id)
                continue
            records = list(feed.records)
            if feed_fetchers and feed.feed_id in feed_fetchers:
                records.extend(feed_fetchers[feed.feed_id](feed))
            if not records:
                continue

            def _make_ctx(rec: ApprovedSourceRecord, f: Any = feed) -> RetrievalContext:
                return RetrievalContext(
                    feed_id=f.feed_id,
                    feed_name=f.name,
                    feed_type=f.feed_type,
                    source_url=rec.metadata.get("url", f.url or rec.citation_locator),
                    metadata=dict(rec.metadata),
                )

            _process_records(records, _make_ctx)

        return SignalCollectionResult(
            signals=collected,
            rejected_sources=rejected_sources,
            rejected_feeds=rejected_feeds,
            deduplicated_count=deduplicated_count,
        )
