"""Ordered, durable, replayable, and auditable investigation event system (PR 1.7)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .api_contracts import EventEnvelope


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_idempotency_key() -> str:
    return f"inv_{uuid4().hex}"


class InvestigationEventType(StrEnum):
    """Canonical lifecycle event types for an investigation."""

    INVESTIGATION_CREATED = "investigation.created"
    PLAN_RECORDED = "investigation.plan_recorded"
    TASK_RECORDED = "investigation.task_recorded"
    SPECIALIST_OUTPUT = "investigation.specialist_output"
    DECISION_RECORDED = "investigation.decision_recorded"
    APPROVAL_RECORDED = "investigation.approval_recorded"
    ERROR_RECORDED = "investigation.error_recorded"
    INVESTIGATION_COMPLETED = "investigation.completed"


class InvestigationEvent(BaseModel):
    """Ordered, hash-chained investigation event wrapping EventEnvelope."""

    model_config = ConfigDict(extra="forbid")

    sequence: int = Field(ge=1)
    investigation_id: str = Field(min_length=1)
    event_type: InvestigationEventType
    actor: str = Field(min_length=1)
    envelope: EventEnvelope
    previous_hash: str | None = None
    event_hash: str = Field(min_length=64, max_length=64)


def _compute_event_hash(
    *,
    sequence: int,
    investigation_id: str,
    event_type: InvestigationEventType,
    actor: str,
    envelope: EventEnvelope,
    previous_hash: str | None,
) -> str:
    canonical = json.dumps(
        {
            "sequence": sequence,
            "investigation_id": investigation_id,
            "event_type": str(event_type),
            "actor": actor,
            "event_id": envelope.event_id,
            "occurred_at": envelope.occurred_at.isoformat(),
            "correlation_id": envelope.correlation_id,
            "idempotency_key": envelope.idempotency_key,
            "payload": envelope.payload,
            "previous_hash": previous_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class InvestigationEventStore:
    """Append-only, durable, replayable, and auditable store for investigation events."""

    def __init__(self, storage_path: str | Path | None = None) -> None:
        self._storage_path = Path(storage_path) if storage_path is not None else None
        self._events_by_investigation: dict[str, list[InvestigationEvent]] = {}
        self._idempotency_index: dict[tuple[str, str], InvestigationEvent] = {}
        if self._storage_path is not None and self._storage_path.exists():
            self._load_from_disk()

    def _load_from_disk(self) -> None:
        assert self._storage_path is not None
        with self._storage_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                raw = line.strip()
                if not raw:
                    continue
                event = InvestigationEvent.model_validate_json(raw)
                self._events_by_investigation.setdefault(event.investigation_id, []).append(event)
                self._idempotency_index[
                    (event.investigation_id, event.envelope.idempotency_key)
                ] = event

    def _append_to_disk(self, event: InvestigationEvent) -> None:
        if self._storage_path is None:
            return
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        with self._storage_path.open("a", encoding="utf-8") as handle:
            handle.write(event.model_dump_json() + "\n")

    def record_event(
        self,
        *,
        investigation_id: str,
        event_type: InvestigationEventType,
        actor: str,
        payload: dict[str, Any] | None = None,
        correlation_id: str | None = None,
        idempotency_key: str | None = None,
        occurred_at: datetime | None = None,
    ) -> InvestigationEvent:
        """Record an investigation event, preserving order and idempotency."""
        key = idempotency_key or _new_idempotency_key()
        existing = self._idempotency_index.get((investigation_id, key))
        if existing is not None:
            return existing

        history = self._events_by_investigation.setdefault(investigation_id, [])
        sequence = len(history) + 1
        previous_hash = history[-1].event_hash if history else None

        envelope_kwargs: dict[str, Any] = {
            "event_type": str(event_type),
            "producer": actor,
            "idempotency_key": key,
            "payload": dict(payload or {}),
            "occurred_at": occurred_at or _utcnow(),
        }
        if correlation_id is not None:
            envelope_kwargs["correlation_id"] = correlation_id

        envelope = EventEnvelope(**envelope_kwargs)
        event_hash = _compute_event_hash(
            sequence=sequence,
            investigation_id=investigation_id,
            event_type=event_type,
            actor=actor,
            envelope=envelope,
            previous_hash=previous_hash,
        )
        event = InvestigationEvent(
            sequence=sequence,
            investigation_id=investigation_id,
            event_type=event_type,
            actor=actor,
            envelope=envelope,
            previous_hash=previous_hash,
            event_hash=event_hash,
        )
        history.append(event)
        self._idempotency_index[(investigation_id, key)] = event
        self._append_to_disk(event)
        return event

    def get_history(self, investigation_id: str) -> list[InvestigationEvent]:
        """Return ordered events for an investigation."""
        return list(self._events_by_investigation.get(investigation_id, []))

    def verify_audit_trail(self, investigation_id: str) -> bool:
        """Verify sequence continuity and SHA-256 hash chain integrity."""
        history = self._events_by_investigation.get(investigation_id, [])
        expected_prev_hash: str | None = None
        for idx, event in enumerate(history, start=1):
            if event.sequence != idx:
                return False
            if event.previous_hash != expected_prev_hash:
                return False
            expected_hash = _compute_event_hash(
                sequence=event.sequence,
                investigation_id=event.investigation_id,
                event_type=event.event_type,
                actor=event.actor,
                envelope=event.envelope,
                previous_hash=event.previous_hash,
            )
            if event.event_hash != expected_hash:
                return False
            expected_prev_hash = event.event_hash
        return True

    def replay(
        self,
        investigation_id: str,
        *,
        up_to_sequence: int | None = None,
    ) -> dict[str, Any]:
        """Replay ordered events to reconstruct investigation state."""
        history = self.get_history(investigation_id)
        if up_to_sequence is not None:
            history = [e for e in history if e.sequence <= up_to_sequence]

        state: dict[str, Any] = {
            "investigation_id": investigation_id,
            "status": "unknown",
            "event_count": 0,
            "plans": [],
            "tasks": [],
            "specialist_outputs": [],
            "decisions": [],
            "approvals": [],
            "errors": [],
            "completed": False,
        }

        for event in history:
            state["event_count"] += 1
            payload = event.envelope.payload
            if event.event_type == InvestigationEventType.INVESTIGATION_CREATED:
                state["status"] = "created"
                state["created_by"] = event.actor
            elif event.event_type == InvestigationEventType.PLAN_RECORDED:
                state["status"] = "planned"
                state["plans"].append(payload)
            elif event.event_type == InvestigationEventType.TASK_RECORDED:
                state["status"] = "in_progress"
                state["tasks"].append(payload)
            elif event.event_type == InvestigationEventType.SPECIALIST_OUTPUT:
                state["specialist_outputs"].append(payload)
            elif event.event_type == InvestigationEventType.DECISION_RECORDED:
                state["decisions"].append(payload)
            elif event.event_type == InvestigationEventType.APPROVAL_RECORDED:
                state["approvals"].append(payload)
            elif event.event_type == InvestigationEventType.ERROR_RECORDED:
                state["errors"].append(payload)
            elif event.event_type == InvestigationEventType.INVESTIGATION_COMPLETED:
                state["status"] = "completed"
                state["completed"] = True
                state["completion_summary"] = payload

        return state
