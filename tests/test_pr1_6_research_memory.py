"""Unit tests for PR 1.6 — Research memory."""

from __future__ import annotations

import pytest

from packages.discovery_memory import (
    MemoryEntry,
    MemoryEntryKind,
    MemoryProvenance,
    PromotionStatus,
    ResearchMemoryStore,
)


def _make_entry(
    entry_id: str,
    kind: MemoryEntryKind,
    *,
    title: str = "Sample title",
    summary: str = "Sample summary",
    tags: list[str] | None = None,
    investigation_id: str = "inv-1",
    promotion_status: PromotionStatus = PromotionStatus.MEMORY_ONLY,
) -> MemoryEntry:
    return MemoryEntry(
        entry_id=entry_id,
        kind=kind,
        title=title,
        summary=summary,
        tags=tags or [],
        promotion_status=promotion_status,
        provenance=MemoryProvenance(
            source_ids=["src-1"],
            claim_ids=["clm-1"],
            evidence_ids=["ev-1"],
            investigation_id=investigation_id,
            author="researcher-a",
        ),
    )


def test_persists_all_five_memory_entry_kinds() -> None:
    store = ResearchMemoryStore()
    kinds = [
        MemoryEntryKind.ACCEPTED_FINDING,
        MemoryEntryKind.UNRESOLVED_QUESTION,
        MemoryEntryKind.REJECTED_CLAIM,
        MemoryEntryKind.NEGATIVE_RESULT,
        MemoryEntryKind.APPLICABILITY_LIMIT,
    ]
    for idx, kind in enumerate(kinds):
        stored = store.add(_make_entry(f"mem-{idx}", kind, title=f"Title {kind.value}"))
        assert stored.kind == kind
        assert stored.version == 1
        assert stored.promotion_status == PromotionStatus.MEMORY_ONLY

    assert len(store.search()) == 5


def test_versioning_and_traceability() -> None:
    store = ResearchMemoryStore()
    store.add(
        _make_entry(
            "mem-v",
            MemoryEntryKind.ACCEPTED_FINDING,
            title="Initial finding",
            summary="Initial summary",
            tags=["alpha"],
        )
    )
    v2 = store.update(
        "mem-v",
        title="Refined finding",
        summary="Updated summary",
        tags=["alpha", "beta"],
    )
    assert v2.version == 2
    assert v2.previous_version_id == "mem-v@v1"
    assert v2.title == "Refined finding"
    assert store.get("mem-v", version=1).title == "Initial finding"
    assert store.get("mem-v").version == 2
    assert [e.version for e in store.history("mem-v")] == [1, 2]


def test_search_by_query_kind_tag_investigation_and_versions() -> None:
    store = ResearchMemoryStore()
    store.add(
        _make_entry(
            "m1",
            MemoryEntryKind.NEGATIVE_RESULT,
            title="Cache warm-up failed",
            summary="No latency gain under cold start",
            tags=["perf", "cache"],
            investigation_id="inv-10",
        )
    )
    store.update("m1", summary="No latency gain under cold start (confirmed)")
    store.add(
        _make_entry(
            "m2",
            MemoryEntryKind.APPLICABILITY_LIMIT,
            title="Batch limit",
            summary="Only applies to small payloads",
            tags=["limits"],
            investigation_id="inv-20",
        )
    )

    assert [e.entry_id for e in store.search("cold start")] == ["m1"]
    assert [e.entry_id for e in store.search(kind=MemoryEntryKind.APPLICABILITY_LIMIT)] == ["m2"]
    assert [e.entry_id for e in store.search(tag="cache")] == ["m1"]
    assert [e.entry_id for e in store.search(investigation_id="inv-20")] == ["m2"]
    assert len(store.search("cold start", include_all_versions=True)) == 2


def test_never_silently_promoted_to_facts() -> None:
    store = ResearchMemoryStore()
    stored = store.add(
        _make_entry(
            "m-promo",
            MemoryEntryKind.ACCEPTED_FINDING,
            promotion_status=PromotionStatus.PROMOTED_TO_FACT,
        )
    )
    assert stored.promotion_status == PromotionStatus.MEMORY_ONLY

    promoted = store.promote_to_fact(
        "m-promo",
        reviewer="lead-reviewer",
        justification="Replicated across 3 independent runs",
    )
    assert promoted.promotion_status == PromotionStatus.PROMOTED_TO_FACT
    assert promoted.promoted_by == "lead-reviewer"

    # Updating resets promotion_status back to MEMORY_ONLY
    updated = store.update("m-promo", summary="Edited after promotion")
    assert updated.promotion_status == PromotionStatus.MEMORY_ONLY
    assert updated.promoted_by is None
    assert updated.promotion_justification is None

    with pytest.raises(ValueError):
        store.add(_make_entry("m-promo", MemoryEntryKind.ACCEPTED_FINDING))
