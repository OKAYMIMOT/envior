"""Tests for PR 16.4 — Negative knowledge registry."""

from __future__ import annotations

import pytest

from packages.discovery_memory import (
    FailureScope,
    NegativeKnowledgeEntry,
    NegativeKnowledgeKind,
    NegativeKnowledgeRegistry,
)


def test_record_all_negative_knowledge_kinds() -> None:
    registry = NegativeKnowledgeRegistry()
    entries = [
        NegativeKnowledgeEntry(
            entry_id="nk-1",
            project_id="proj-1",
            kind=NegativeKnowledgeKind.FAILED_APPROACH,
            title="Sync polling in webhook handler",
            summary="Blocked worker threads under burst traffic.",
            failure_reason="Exhausted worker pool at >50 req/s",
            scope=FailureScope.CONTEXT_SPECIFIC,
            context_conditions={"workload": "burst"},
            tags=["webhook", "concurrency"],
        ),
        NegativeKnowledgeEntry(
            entry_id="nk-2",
            project_id="proj-1",
            kind=NegativeKnowledgeKind.REJECTED_COMPONENT,
            title="Legacy XML parser",
            summary="Rejected due to XXE vulnerability.",
            failure_reason="Unsafe entity expansion",
            scope=FailureScope.UNIVERSAL,
            tags=["security", "xml"],
        ),
        NegativeKnowledgeEntry(
            entry_id="nk-3",
            project_id="proj-1",
            kind=NegativeKnowledgeKind.FAILED_HYPOTHESIS,
            title="LRU cache alone fixes latency",
            summary="Cache hit rate was <10% on unique tenant keys.",
            failure_reason="High key cardinality",
            scope=FailureScope.CONTEXT_SPECIFIC,
            context_conditions={"tenant_cardinality": "high"},
        ),
        NegativeKnowledgeEntry(
            entry_id="nk-4",
            project_id="proj-1",
            kind=NegativeKnowledgeKind.KNOWN_LIMITATION,
            title="SQLite write lock contention",
            summary="Concurrent writers serialize on file lock.",
            failure_reason="Single-writer lock in SQLite",
            scope=FailureScope.CONDITIONAL,
            context_conditions={"db": "sqlite", "writers": "concurrent"},
        ),
    ]

    for entry in entries:
        registry.record(entry)

    assert len(registry.list_entries(project_id="proj-1")) == 4
    assert len(registry.list_entries(kind=NegativeKnowledgeKind.REJECTED_COMPONENT)) == 1
    assert registry.get("nk-2") is not None


def test_context_specific_failure_not_treated_as_universal() -> None:
    registry = NegativeKnowledgeRegistry()
    registry.record(
        NegativeKnowledgeEntry(
            entry_id="nk-ctx",
            project_id="proj-1",
            kind=NegativeKnowledgeKind.FAILED_APPROACH,
            title="In-memory queue for job dispatch",
            summary="Lost jobs on Windows worker restart.",
            failure_reason="Process crash drops in-memory queue",
            scope=FailureScope.CONTEXT_SPECIFIC,
            context_conditions={"os": "windows", "durability": "required"},
            tags=["queue"],
        )
    )

    # Different context: should NOT warn by default
    warnings_other = registry.check_warnings(
        project_id="proj-1",
        query="queue",
        context={"os": "linux", "durability": "ephemeral"},
    )
    assert warnings_other == []

    # Matching context: SHOULD warn with context_match=True, is_universal=False
    warnings_match = registry.check_warnings(
        project_id="proj-1",
        query="queue",
        context={"os": "windows", "durability": "required"},
    )
    assert len(warnings_match) == 1
    assert warnings_match[0].is_universal is False
    assert warnings_match[0].context_match is True
    assert "matched context" in warnings_match[0].warning_message

    # Explicit include_non_matching_context=True: marks context_match=False
    warnings_all = registry.check_warnings(
        project_id="proj-1",
        query="queue",
        context={"os": "linux"},
        include_non_matching_context=True,
    )
    assert len(warnings_all) == 1
    assert warnings_all[0].is_universal is False
    assert warnings_all[0].context_match is False
    assert "different context" in warnings_all[0].warning_message


def test_universal_failure_always_warns_and_filters_work() -> None:
    registry = NegativeKnowledgeRegistry()
    registry.record(
        NegativeKnowledgeEntry(
            entry_id="nk-univ",
            project_id="proj-2",
            kind=NegativeKnowledgeKind.REJECTED_COMPONENT,
            title="Eval on untrusted input",
            summary="Allows arbitrary code execution.",
            failure_reason="RCE vulnerability",
            scope=FailureScope.UNIVERSAL,
            applicable_domains=["api", "worker"],
            tags=["security"],
        )
    )

    warnings = registry.check_warnings(
        project_id="proj-2",
        domain="api",
        tags=["security"],
        context={"env": "staging"},
    )
    assert len(warnings) == 1
    assert warnings[0].is_universal is True
    assert warnings[0].context_match is True

    # Non-matching domain filters it out
    assert (
        registry.check_warnings(project_id="proj-2", domain="cli", tags=["security"])
        == []
    )


def test_validation_rejects_missing_fields_or_context_conditions() -> None:
    registry = NegativeKnowledgeRegistry()
    with pytest.raises(ValueError, match="context_conditions"):
        registry.record(
            NegativeKnowledgeEntry(
                entry_id="nk-bad",
                project_id="proj-1",
                kind=NegativeKnowledgeKind.FAILED_APPROACH,
                title="Bad entry",
                summary="Missing context_conditions",
                failure_reason="No conditions",
                scope=FailureScope.CONTEXT_SPECIFIC,
            )
        )
