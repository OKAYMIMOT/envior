"""Project Evolution Timeline models and service for PR 18.7.

Tracks real project evolution events—commits, decisions, capability reuse,
failures, repairs, and releases—from persisted records without fabricated
telemetry.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class TimelineEventKind(str, Enum):
    """Supported categories of project evolution events."""

    COMMIT = "commit"
    DECISION = "decision"
    REUSE = "reuse"
    FAILURE = "failure"
    REPAIR = "repair"
    RELEASE = "release"


class TimelineEvent(BaseModel):
    """A single persisted event in a project's evolution timeline."""

    event_id: str
    project_id: str
    kind: TimelineEventKind
    title: str
    summary: str
    actor: str
    occurred_at: datetime
    source_ref: Optional[str] = None
    related_event_id: Optional[str] = None
    metadata: Dict[str, str] = Field(default_factory=dict)


class EvolutionTimelineSummary(BaseModel):
    """Filtered timeline view and aggregate counts for a project."""

    project_id: str
    total_events: int
    counts_by_kind: Dict[TimelineEventKind, int]
    latest_event_at: Optional[datetime] = None
    events: List[TimelineEvent] = Field(default_factory=list)


class RepairChain(BaseModel):
    """A failure event paired with its recorded repair events."""

    failure: TimelineEvent
    repairs: List[TimelineEvent] = Field(default_factory=list)


class ProjectEvolutionTimelineService:
    """Service for recording and querying project evolution timelines."""

    def __init__(self) -> None:
        self._events_by_project: Dict[str, List[TimelineEvent]] = {}

    def record_event(self, event: TimelineEvent) -> TimelineEvent:
        """Persist a timeline event, rejecting duplicate event IDs per project."""
        project_events = self._events_by_project.setdefault(event.project_id, [])
        if any(existing.event_id == event.event_id for existing in project_events):
            raise ValueError(
                f"Duplicate event_id '{event.event_id}' for project '{event.project_id}'"
            )
        project_events.append(event)
        return event

    def get_timeline(
        self,
        project_id: str,
        kinds: Optional[List[TimelineEventKind]] = None,
        limit: Optional[int] = None,
    ) -> EvolutionTimelineSummary:
        """Return a chronologically sorted (newest first) timeline summary."""
        if limit is not None and limit < 1:
            raise ValueError("limit must be >= 1")

        events = list(self._events_by_project.get(project_id, []))
        if kinds:
            allowed = set(kinds)
            events = [e for e in events if e.kind in allowed]

        events.sort(key=lambda e: (e.occurred_at, e.event_id), reverse=True)

        counts: Dict[TimelineEventKind, int] = {}
        for event in events:
            counts[event.kind] = counts.get(event.kind, 0) + 1

        latest_event_at = events[0].occurred_at if events else None
        total_events = len(events)
        if limit is not None:
            events = events[:limit]

        return EvolutionTimelineSummary(
            project_id=project_id,
            total_events=total_events,
            counts_by_kind=counts,
            latest_event_at=latest_event_at,
            events=events,
        )

    def get_repair_chains(self, project_id: str) -> List[RepairChain]:
        """Return failure events paired with any linked repair events."""
        events = self._events_by_project.get(project_id, [])
        failures = [e for e in events if e.kind == TimelineEventKind.FAILURE]
        repairs_by_failure: Dict[str, List[TimelineEvent]] = {}
        for event in events:
            if event.kind == TimelineEventKind.REPAIR and event.related_event_id:
                repairs_by_failure.setdefault(event.related_event_id, []).append(event)

        chains: List[RepairChain] = []
        for failure in sorted(failures, key=lambda e: (e.occurred_at, e.event_id), reverse=True):
            linked_repairs = sorted(
                repairs_by_failure.get(failure.event_id, []),
                key=lambda e: (e.occurred_at, e.event_id),
            )
            chains.append(RepairChain(failure=failure, repairs=linked_repairs))
        return chains
