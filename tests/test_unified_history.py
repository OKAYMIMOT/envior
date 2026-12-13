"""Unit tests for PR 16.1 — Unified project history."""

from __future__ import annotations

import pytest

from packages.network_orchestration.unified_history import (
    HistoryDomain,
    HistoryRecord,
    UnifiedProjectHistory,
)


def _build_full_chain() -> UnifiedProjectHistory:
    history = UnifiedProjectHistory()
    records = [
        HistoryRecord(
            record_id="inv-1",
            domain=HistoryDomain.INVESTIGATION,
            owner="research-team",
            title="Investigate latency spike",
        ),
        HistoryRecord(
            record_id="opp-1",
            domain=HistoryDomain.OPPORTUNITY,
            owner="product-team",
            title="Cache hot queries",
        ),
        HistoryRecord(
            record_id="eng-1",
            domain=HistoryDomain.ENGINEERING_REQUEST,
            owner="platform-eng",
            title="Implement query cache",
        ),
        HistoryRecord(
            record_id="repo-1",
            domain=HistoryDomain.REPOSITORY,
            owner="vcs-bot",
            title="commit abc123",
        ),
        HistoryRecord(
            record_id="bld-1",
            domain=HistoryDomain.BUILD,
            owner="ci-runner",
            title="Build #42",
        ),
        HistoryRecord(
            record_id="rel-1",
            domain=HistoryDomain.RELEASE,
            owner="release-eng",
            title="v1.4.0",
        ),
        HistoryRecord(
            record_id="out-1",
            domain=HistoryDomain.OUTCOME,
            owner="sre-team",
            title="p95 latency reduced 40%",
        ),
    ]
    for rec in records:
        history.add_record(rec)

    history.link_records("inv-1", "opp-1", "identified")
    history.link_records("opp-1", "eng-1", "requested")
    history.link_records("eng-1", "repo-1", "implemented_in")
    history.link_records("repo-1", "bld-1", "built_as")
    history.link_records("bld-1", "rel-1", "released_as")
    history.link_records("rel-1", "out-1", "measured_by")
    return history


def test_cross_domain_traceability_preserves_ownership() -> None:
    history = _build_full_chain()

    downstream = history.trace_lineage("inv-1", direction="downstream")
    assert [r.record_id for r in downstream] == [
        "opp-1",
        "eng-1",
        "repo-1",
        "bld-1",
        "rel-1",
        "out-1",
    ]

    upstream = history.trace_lineage("out-1", direction="upstream")
    assert [r.record_id for r in upstream] == [
        "rel-1",
        "bld-1",
        "repo-1",
        "eng-1",
        "opp-1",
        "inv-1",
    ]

    ownership = history.get_ownership_summary("eng-1")
    assert ownership == {
        "inv-1": "research-team",
        "opp-1": "product-team",
        "eng-1": "platform-eng",
        "repo-1": "vcs-bot",
        "bld-1": "ci-runner",
        "rel-1": "release-eng",
        "out-1": "sre-team",
    }


def test_trace_by_domain_filters_correctly() -> None:
    history = _build_full_chain()
    outcomes = history.trace_by_domain("inv-1", HistoryDomain.OUTCOME, direction="downstream")
    assert len(outcomes) == 1
    assert outcomes[0].record_id == "out-1"
    assert outcomes[0].owner == "sre-team"


def test_cycle_safe_traversal() -> None:
    history = UnifiedProjectHistory()
    history.add_record(
        HistoryRecord(
            record_id="a",
            domain=HistoryDomain.INVESTIGATION,
            owner="team-a",
            title="A",
        )
    )
    history.add_record(
        HistoryRecord(
            record_id="b",
            domain=HistoryDomain.OPPORTUNITY,
            owner="team-b",
            title="B",
        )
    )
    history.link_records("a", "b", "forward")
    history.link_records("b", "a", "feedback")

    traced = history.trace_lineage("a", direction="both")
    assert [r.record_id for r in traced] == ["b"]


def test_validation_and_error_cases() -> None:
    history = UnifiedProjectHistory()
    rec = HistoryRecord(
        record_id="inv-1",
        domain=HistoryDomain.INVESTIGATION,
        owner="research",
        title="Test",
    )
    history.add_record(rec)

    with pytest.raises(ValueError, match="already exists"):
        history.add_record(rec)

    with pytest.raises(KeyError, match="not found"):
        history.get_record("missing")

    with pytest.raises(KeyError, match="Source record"):
        history.link_records("missing", "inv-1", "rel")

    with pytest.raises(KeyError, match="Target record"):
        history.link_records("inv-1", "missing", "rel")

    with pytest.raises(ValueError, match="itself"):
        history.link_records("inv-1", "inv-1", "self")

    with pytest.raises(ValueError, match="non-empty"):
        HistoryRecord(
            record_id="x",
            domain=HistoryDomain.BUILD,
            owner="   ",
            title="Invalid",
        )
