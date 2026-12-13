"""Tests for PR 16.5 — Memory retrieval."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from packages.discovery_memory import (
    MemoryEntry,
    MemoryEntryKind,
    MemoryProvenance,
    MemoryRetriever,
    ResearchMemoryStore,
    RetrievalPhase,
)


def _make_entry(
    entry_id: str,
    kind: MemoryEntryKind,
    title: str,
    summary: str,
    *,
    scope: str = "general",
    tags: list[str] | None = None,
    updated_at: datetime | None = None,
) -> MemoryEntry:
    now = updated_at or datetime.now(timezone.utc)
    return MemoryEntry(
        entry_id=entry_id,
        kind=kind,
        title=title,
        summary=summary,
        applicability_scope=scope,
        provenance=MemoryProvenance(
            source_ids=["src-1"],
            claim_ids=["clm-1"],
            evidence_ids=["ev-1"],
            investigation_id="inv-1",
            author="tester",
            created_at=now,
        ),
        tags=tags or [],
        created_at=now,
        updated_at=now,
    )


def test_retrieve_includes_applicability_and_provenance() -> None:
    store = ResearchMemoryStore()
    store.add(
        _make_entry(
            "mem-1",
            MemoryEntryKind.ACCEPTED_FINDING,
            "Qdrant vector indexing",
            "Use cosine distance for semantic memory retrieval.",
            scope="vector-search",
            tags=["qdrant", "retrieval"],
        )
    )
    retriever = MemoryRetriever(store)
    results = retriever.retrieve("qdrant retrieval", phase=RetrievalPhase.RESEARCH)

    assert len(results) == 1
    hit = results[0]
    assert hit.entry.entry_id == "mem-1"
    assert hit.applicability_scope == "vector-search"
    assert hit.provenance.author == "tester"
    assert hit.provenance.source_ids == ["src-1"]
    assert hit.is_stale is False
    assert hit.staleness_reason is None
    assert set(hit.matched_terms) == {"qdrant", "retrieval"}


def test_retrieve_flags_stale_lessons_by_age_and_tag() -> None:
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    old = now - timedelta(days=120)

    store = ResearchMemoryStore()
    store.add(
        _make_entry(
            "mem-old",
            MemoryEntryKind.NEGATIVE_RESULT,
            "Legacy retry backoff",
            "Fixed retry backoff caused thundering herd.",
            updated_at=old,
        )
    )
    store.add(
        _make_entry(
            "mem-tagged",
            MemoryEntryKind.APPLICABILITY_LIMIT,
            "Retry limit in sandbox",
            "Sandbox retry cap is 3 attempts.",
            tags=["stale"],
            updated_at=now,
        )
    )
    store.add(
        _make_entry(
            "mem-fresh",
            MemoryEntryKind.ACCEPTED_FINDING,
            "Jittered retry backoff",
            "Exponential retry with jitter prevents herd.",
            updated_at=now,
        )
    )

    retriever = MemoryRetriever(store, stale_after_days=90)
    all_hits = retriever.retrieve(
        "retry", phase=RetrievalPhase.ENGINEERING, now=now
    )
    assert len(all_hits) == 3

    by_id = {h.entry.entry_id: h for h in all_hits}
    assert by_id["mem-old"].is_stale is True
    assert "120 days ago" in (by_id["mem-old"].staleness_reason or "")
    assert by_id["mem-tagged"].is_stale is True
    assert by_id["mem-tagged"].staleness_reason == "explicitly tagged as stale"
    assert by_id["mem-fresh"].is_stale is False

    fresh_only = retriever.retrieve(
        "retry", phase=RetrievalPhase.ENGINEERING, include_stale=False, now=now
    )
    assert [h.entry.entry_id for h in fresh_only] == ["mem-fresh"]


def test_retrieve_filters_by_applicability_scope_and_phase_weights() -> None:
    store = ResearchMemoryStore()
    store.add(
        _make_entry(
            "mem-limit",
            MemoryEntryKind.APPLICABILITY_LIMIT,
            "Docker memory limit",
            "Container memory limit must be >= 512MB.",
            scope="docker",
        )
    )
    store.add(
        _make_entry(
            "mem-general",
            MemoryEntryKind.ACCEPTED_FINDING,
            "General memory hygiene",
            "Monitor memory usage during builds.",
            scope="general",
        )
    )
    store.add(
        _make_entry(
            "mem-other",
            MemoryEntryKind.ACCEPTED_FINDING,
            "Browser memory leak",
            "Close headless tabs to free memory.",
            scope="browser",
        )
    )

    retriever = MemoryRetriever(store)
    hits = retriever.retrieve(
        "memory",
        phase=RetrievalPhase.PLANNING,
        applicability_scope="docker",
    )
    ids = [h.entry.entry_id for h in hits]
    assert "mem-other" not in ids
    assert ids[0] == "mem-limit"
    assert "mem-general" in ids


def test_retriever_validation() -> None:
    store = ResearchMemoryStore()
    with pytest.raises(ValueError, match="stale_after_days"):
        MemoryRetriever(store, stale_after_days=0)

    retriever = MemoryRetriever(store)
    with pytest.raises(ValueError, match="limit"):
        retriever.retrieve("anything", limit=0)
