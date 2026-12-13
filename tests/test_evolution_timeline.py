"""Unit tests for PR 18.7 — Project Evolution Timeline."""

from datetime import datetime, timezone

import pytest

from packages.foundry_ui.evolution_timeline import (
    ProjectEvolutionTimelineService,
    TimelineEvent,
    TimelineEventKind,
)


def _ts(hour: int) -> datetime:
    return datetime(2026, 12, 13, hour, 0, 0, tzinfo=timezone.utc)


def test_record_and_get_timeline_sorted_newest_first() -> None:
    service = ProjectEvolutionTimelineService()
    events = [
        TimelineEvent(
            event_id="evt-1",
            project_id="proj-1",
            kind=TimelineEventKind.COMMIT,
            title="Initial commit",
            summary="Scaffolded API",
            actor="alice",
            occurred_at=_ts(9),
            source_ref="abc1234",
        ),
        TimelineEvent(
            event_id="evt-2",
            project_id="proj-1",
            kind=TimelineEventKind.DECISION,
            title="Use Pydantic v2",
            summary="Selected Pydantic v2 for schema validation",
            actor="bob",
            occurred_at=_ts(10),
        ),
        TimelineEvent(
            event_id="evt-3",
            project_id="proj-1",
            kind=TimelineEventKind.REUSE,
            title="Reused instructor-data-models",
            summary="Adopted L3-verified capability",
            actor="alice",
            occurred_at=_ts(11),
            source_ref="instructor-data-models",
        ),
        TimelineEvent(
            event_id="evt-4",
            project_id="proj-1",
            kind=TimelineEventKind.RELEASE,
            title="Release v0.1.0",
            summary="Tagged initial release",
            actor="release-bot",
            occurred_at=_ts(12),
            source_ref="v0.1.0",
        ),
    ]
    for event in events:
        service.record_event(event)

    summary = service.get_timeline("proj-1")
    assert summary.project_id == "proj-1"
    assert summary.total_events == 4
    assert summary.latest_event_at == _ts(12)
    assert [e.event_id for e in summary.events] == ["evt-4", "evt-3", "evt-2", "evt-1"]
    assert summary.counts_by_kind == {
        TimelineEventKind.RELEASE: 1,
        TimelineEventKind.REUSE: 1,
        TimelineEventKind.DECISION: 1,
        TimelineEventKind.COMMIT: 1,
    }


def test_filter_by_kind_and_limit() -> None:
    service = ProjectEvolutionTimelineService()
    for idx, kind in enumerate(
        [
            TimelineEventKind.COMMIT,
            TimelineEventKind.FAILURE,
            TimelineEventKind.REPAIR,
            TimelineEventKind.COMMIT,
        ],
        start=1,
    ):
        service.record_event(
            TimelineEvent(
                event_id=f"evt-{idx}",
                project_id="proj-2",
                kind=kind,
                title=f"Event {idx}",
                summary="Details",
                actor="ci",
                occurred_at=_ts(idx),
            )
        )

    filtered = service.get_timeline(
        "proj-2", kinds=[TimelineEventKind.COMMIT], limit=1
    )
    assert filtered.total_events == 2
    assert len(filtered.events) == 1
    assert filtered.events[0].event_id == "evt-4"
    assert filtered.counts_by_kind == {TimelineEventKind.COMMIT: 2}


def test_duplicate_event_id_and_invalid_limit_rejected() -> None:
    service = ProjectEvolutionTimelineService()
    event = TimelineEvent(
        event_id="evt-dup",
        project_id="proj-3",
        kind=TimelineEventKind.COMMIT,
        title="Commit",
        summary="Summary",
        actor="dev",
        occurred_at=_ts(8),
    )
    service.record_event(event)

    with pytest.raises(ValueError, match="Duplicate event_id"):
        service.record_event(event)

    with pytest.raises(ValueError, match="limit must be >= 1"):
        service.get_timeline("proj-3", limit=0)


def test_repair_chains_link_failures_and_repairs() -> None:
    service = ProjectEvolutionTimelineService()
    service.record_event(
        TimelineEvent(
            event_id="fail-1",
            project_id="proj-4",
            kind=TimelineEventKind.FAILURE,
            title="Test suite failed",
            summary="Timeout in worker",
            actor="ci",
            occurred_at=_ts(10),
        )
    )
    service.record_event(
        TimelineEvent(
            event_id="rep-1",
            project_id="proj-4",
            kind=TimelineEventKind.REPAIR,
            title="Increased timeout",
            summary="Adjusted worker timeout",
            actor="dev",
            occurred_at=_ts(11),
            related_event_id="fail-1",
        )
    )

    chains = service.get_repair_chains("proj-4")
    assert len(chains) == 1
    assert chains[0].failure.event_id == "fail-1"
    assert [r.event_id for r in chains[0].repairs] == ["rep-1"]


def test_empty_project_timeline() -> None:
    service = ProjectEvolutionTimelineService()
    summary = service.get_timeline("missing-proj")
    assert summary.total_events == 0
    assert summary.latest_event_at is None
    assert summary.counts_by_kind == {}
    assert summary.events == []
