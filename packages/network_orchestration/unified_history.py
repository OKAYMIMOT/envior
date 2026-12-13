"""Unified project history connecting domain histories without merging ownership."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class HistoryDomain(str, Enum):
    """Supported domain boundaries in the unified project history."""

    INVESTIGATION = "investigation"
    OPPORTUNITY = "opportunity"
    ENGINEERING_REQUEST = "engineering_request"
    REPOSITORY = "repository"
    BUILD = "build"
    RELEASE = "release"
    OUTCOME = "outcome"


class HistoryRecord(BaseModel):
    """A single domain-owned history record."""

    record_id: str
    domain: HistoryDomain
    owner: str
    title: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("record_id", "owner", "title")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Field must be a non-empty string")
        return value


class HistoryLink(BaseModel):
    """Directed traceability link between two history records."""

    source_id: str
    target_id: str
    relation: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = Field(default_factory=dict)


class UnifiedProjectHistory:
    """Connects investigation, opportunity, engineering request, repository, build, release, and outcome histories.

    Traceability is maintained via explicit links across domain boundaries without merging or mutating ownership.
    """

    def __init__(self) -> None:
        self._records: dict[str, HistoryRecord] = {}
        self._links: list[HistoryLink] = []
        self._outgoing: dict[str, list[str]] = {}
        self._incoming: dict[str, list[str]] = {}

    def add_record(self, record: HistoryRecord) -> HistoryRecord:
        """Register a domain-owned history record."""
        if record.record_id in self._records:
            raise ValueError(f"Record '{record.record_id}' already exists")
        self._records[record.record_id] = record
        self._outgoing[record.record_id] = []
        self._incoming[record.record_id] = []
        return record

    def get_record(self, record_id: str) -> HistoryRecord:
        """Return a history record by ID."""
        if record_id not in self._records:
            raise KeyError(f"Record '{record_id}' not found")
        return self._records[record_id]

    def link_records(
        self,
        source_id: str,
        target_id: str,
        relation: str,
        metadata: dict[str, Any] | None = None,
    ) -> HistoryLink:
        """Connect two records with a directed traceability link without altering ownership."""
        if source_id not in self._records:
            raise KeyError(f"Source record '{source_id}' not found")
        if target_id not in self._records:
            raise KeyError(f"Target record '{target_id}' not found")
        if source_id == target_id:
            raise ValueError("Cannot link a record to itself")
        if not relation or not relation.strip():
            raise ValueError("Relation must be a non-empty string")

        link = HistoryLink(
            source_id=source_id,
            target_id=target_id,
            relation=relation,
            metadata=metadata or {},
        )
        self._links.append(link)
        self._outgoing[source_id].append(target_id)
        self._incoming[target_id].append(source_id)
        return link

    def trace_lineage(
        self,
        record_id: str,
        direction: Literal["upstream", "downstream", "both"] = "both",
    ) -> list[HistoryRecord]:
        """Trace connected records across domain boundaries (cycle-safe, excluding the starting record)."""
        if record_id not in self._records:
            raise KeyError(f"Record '{record_id}' not found")

        visited: set[str] = {record_id}
        queue: deque[str] = deque([record_id])
        result: list[HistoryRecord] = []

        while queue:
            current = queue.popleft()
            neighbors: list[str] = []
            if direction in ("downstream", "both"):
                neighbors.extend(self._outgoing.get(current, []))
            if direction in ("upstream", "both"):
                neighbors.extend(self._incoming.get(current, []))

            for neighbor_id in neighbors:
                if neighbor_id not in visited:
                    visited.add(neighbor_id)
                    queue.append(neighbor_id)
                    result.append(self._records[neighbor_id])

        return result

    def trace_by_domain(
        self,
        record_id: str,
        target_domain: HistoryDomain,
        direction: Literal["upstream", "downstream", "both"] = "both",
    ) -> list[HistoryRecord]:
        """Return all connected records belonging to a specific domain."""
        return [
            rec
            for rec in self.trace_lineage(record_id, direction=direction)
            if rec.domain == target_domain
        ]

    def get_ownership_summary(self, record_id: str) -> dict[str, str]:
        """Return a mapping of record_id -> owner for the record and all its connected lineage."""
        start = self.get_record(record_id)
        summary = {start.record_id: start.owner}
        for rec in self.trace_lineage(record_id, direction="both"):
            summary[rec.record_id] = rec.owner
        return summary
