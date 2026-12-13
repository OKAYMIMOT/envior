"""Unit tests for PR 1.6 — Research memory."""

import pytest

from packages.discovery_memory import (
    MemoryEntry,
    MemoryEntryKind,
    MemoryProvenance,
    PromotionStatus,
    ResearchMemoryStore,
)


def _prov(investigation_id: str = "inv-1") -> MemoryProvenance:
    return MemoryProvenance(
        source_ids=["src-1"],
        claim_ids=["clm-1"],
        evidence_ids=["ev-1"],
        investigation_id=investigation_id,
        author="researcher-a",
    )


def test_persist_all_five_memory_kinds() -> None:
    store = ResearchMemoryStore()
    kinds = [
        (MemoryEntryKind.ACCEPTED_FINDING, "m-1", "Accepted finding"),
        (MemoryEntryKind.UNRESOLVED_QUESTION, "m-2", "Unresolved question"),
        (MemoryEntryKind.REJECTED_CLAIM, "m-3", "Rejected claim"),
        (MemoryEntryKind.NEGATIVE_RESULT, "m-4", "Negative result"),
        (MemoryEntryKind.APPLICABILITY_LIMIT, "m-5", "Applicability limit"),
    ]
    for kind, eid, title in kinds:
        stored = store.add(
            MemoryEntry(
                entry_id=eid,
                kind=kind,
                title=title,
                summary=f"Summary for {title}",
                provenance=_prov(),
            )
        )
        assert stored.kind == kind
        assert stored.version == 1
        assert stored.promotion_status == PromotionStatus.MEMORY_ONLY


def test_versioning_and_traceability() -> None:
    store = ResearchMemoryStore()
    store.add(
        MemoryEntry(
            entry_id="m-ver",
            kind=MemoryEntryKind.ACCEPTED_FINDING,
            title="Initial title",
            summary="Initial summary",
            provenance=_prov("inv-42"),
            tags=["alpha"],
        )
    )
    v2 = store.update("m-ver", summary="Refined summary", tags=["alpha", "beta"])
    assert v2.version == 2
    assert v2.previous_version_id == "m-ver@v1"
    assert store.get("m-ver", version=1).summary == "Initial summary"
    assert store.get("m-ver").summary == "Refined summary"
    assert [e.version for e in store.history("m-ver")] == [1, 2]


def test_search_by_query_kind_tag_and_investigation() -> None:
    store = ResearchMemoryStore()
    store.add(
        MemoryEntry(
            entry_id="m-a",
            kind=MemoryEntryKind.NEGATIVE_RESULT,
            title="Cache miss under burst",
            summary="Redis LRU degraded at 10k RPS",
            applicability_scope="high-throughput",
            provenance=_prov("inv-100"),
            tags=["perf", "redis"],
        )
    )
    store.add(
        MemoryEntry(
            entry_id="m-b",
            kind=MemoryEntryKind.UNRESOLVED_QUESTION,
            title="Cold start latency",
            summary="Needs benchmark on ARM64",
            provenance=_prov("inv-200"),
            tags=["arm64"],
        )
    )

    assert [e.entry_id for e in store.search("redis")] == ["m-a"]
    assert [e.entry_id for e in store.search(kind=MemoryEntryKind.UNRESOLVED_QUESTION)] == ["m-b"]
    assert [e.entry_id for e in store.search(tag="perf")] == ["m-a"]
    assert [e.entry_id for e in store.search(investigation_id="inv-200")] == ["m-b"]


def test_never_silently_promoted_to_facts() -> None:
    store = ResearchMemoryStore()
    # Even if caller passes PROMOTED_TO_FACT on add, store enforces MEMORY_ONLY.
    stored = store.add(
        MemoryEntry(
            entry_id="m-fact",
            kind=MemoryEntryKind.ACCEPTED_FINDING,
            title="Verified invariant",
            summary="Idempotent retry preserves state",
            promotion_status=PromotionStatus.PROMOTED_TO_FACT,
            provenance=_prov(),
        )
    )
    assert stored.promotion_status == PromotionStatus.MEMORY_ONLY

    # Explicit promotion requires reviewer + justification.
    with pytest.raises(ValueError):
        store.promote_to_fact("m-fact", reviewer="", justification="ok")
    with pytest.raises(ValueError):
        store.promote_to_fact("m-fact", reviewer="lead", justification="   ")

    promoted = store.promote_to_fact(
        "m-fact",
        reviewer="lead-reviewer",
        justification="Backed by 3 independent benchmarks",
    )
    assert promoted.promotion_status == PromotionStatus.PROMOTED_TO_FACT
    assert promoted.promoted_by == "lead-reviewer"

    # Updating a promoted entry resets promotion_status to MEMORY_ONLY.
    v2 = store.update("m-fact", summary="Updated invariant")
    assert v2.promotion_status == PromotionStatus.MEMORY_ONLY

    # Non-ACCEPTED_FINDING entries cannot be promoted.
    store.add(
        MemoryEntry(
            entry_id="m-neg",
            kind=MemoryEntryKind.NEGATIVE_RESULT,
            title="Failed approach",
            summary="Did not converge",
            provenance=_prov(),
        )
    )
    with pytest.raises(ValueError):
        store.promote_to_fact("m-neg", reviewer="lead", justification="reason")
