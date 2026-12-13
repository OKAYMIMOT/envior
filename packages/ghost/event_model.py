"""Workflow event model for GHOST (Project 8 — PR 8.1).

Defines process instances, workflow events, actor-roles, timestamps, states,
resources, and privacy constraints for synthetic and anonymized records.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


class RecordOrigin(StrEnum):
    """Origin classification for workflow records."""

    SYNTHETIC = "synthetic"
    ANONYMIZED = "anonymized"
    AUTHORIZED_LIVE = "authorized_live"


class ProcessInstance(BaseModel):
    """A single bounded execution of a workflow."""

    instance_id: str = Field(..., min_length=1)
    workflow_name: str = Field(..., min_length=1)
    record_origin: RecordOrigin = RecordOrigin.SYNTHETIC
    started_at: datetime | None = None
    ended_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_time_bounds(self) -> ProcessInstance:
        if self.started_at and self.ended_at and self.ended_at < self.started_at:
            raise ValueError("ended_at must not be earlier than started_at")
        return self


class WorkflowEvent(BaseModel):
    """An observed or inferred workflow event with role-based privacy constraints."""

    event_id: str = Field(..., min_length=1)
    process_instance_id: str = Field(..., min_length=1)
    event_type: str = Field(..., min_length=1)
    actor_role: str = Field(..., min_length=1)
    actor_pseudonym: str | None = None
    timestamp: datetime
    state_from: str | None = None
    state_to: str = Field(..., min_length=1)
    resource_id: str | None = None
    resource_type: str | None = None
    record_origin: RecordOrigin = RecordOrigin.SYNTHETIC
    observed: bool = True
    personal_identity_justified: bool = False
    personal_identity_reason: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)

    @field_validator("timestamp")
    @classmethod
    def _ensure_utc_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def _enforce_privacy_constraints(self) -> WorkflowEvent:
        if (
            self.record_origin in (RecordOrigin.SYNTHETIC, RecordOrigin.ANONYMIZED)
            and self.personal_identity_justified
        ):
            raise ValueError(
                "personal_identity_justified cannot be True for synthetic or anonymized records"
            )
        if self.personal_identity_justified and not (
            self.personal_identity_reason and self.personal_identity_reason.strip()
        ):
            raise ValueError(
                "personal_identity_reason is required when personal_identity_justified is True"
            )
        if not self.personal_identity_justified:
            for field_val in (self.actor_role, self.actor_pseudonym):
                if field_val and _EMAIL_RE.search(field_val):
                    raise ValueError(
                        "Personal identity (email) is not permitted in actor_role or "
                        "actor_pseudonym without explicit justification"
                    )
        return self


class WorkflowEventLog(BaseModel):
    """Collection of process instances and workflow events for reconstruction."""

    log_id: str = Field(..., min_length=1)
    process_instances: list[ProcessInstance] = Field(default_factory=list)
    events: list[WorkflowEvent] = Field(default_factory=list)

    def events_for_instance(self, instance_id: str) -> list[WorkflowEvent]:
        """Return events for a process instance ordered chronologically."""
        matching = [e for e in self.events if e.process_instance_id == instance_id]
        return sorted(matching, key=lambda e: e.timestamp)

    def reconstruct_states(self, instance_id: str) -> list[str]:
        """Reconstruct the ordered state sequence for a process instance."""
        ordered = self.events_for_instance(instance_id)
        if not ordered:
            return []
        states: list[str] = []
        if ordered[0].state_from is not None:
            states.append(ordered[0].state_from)
        for event in ordered:
            states.append(event.state_to)
        return states
