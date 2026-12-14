"""Canonical Pydantic v2 domain models for Autonomous Software Factory."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class DiscrepancyStatus(StrEnum):
    OPEN = "open"
    TRIAGED = "triaged"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class TriageActionStatus(StrEnum):
    PENDING = "pending"
    EXECUTED = "executed"
    FAILED = "failed"


class Signal(BaseModel):
    """Normalized external or synthetic signal ingested into the factory."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: new_id("sig"))
    tenant_id: str = Field(min_length=1)
    source: str = Field(min_length=1)
    signal_type: str = Field(min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    observed_at: datetime = Field(default_factory=utc_now)
    content_hash: str | None = Field(default=None)


class Discrepancy(BaseModel):
    """Detected workflow obstruction, data drift, or operational anomaly."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: new_id("disc"))
    tenant_id: str = Field(min_length=1)
    signal_ids: list[str] = Field(default_factory=list)
    category: str = Field(min_length=1)
    severity: Severity = Field(default=Severity.MEDIUM)
    summary: str = Field(min_length=1)
    root_cause: str = Field(default="")
    recommended_action: str = Field(default="")
    status: DiscrepancyStatus = Field(default=DiscrepancyStatus.OPEN)
    detected_at: datetime = Field(default_factory=utc_now)


class TriageAction(BaseModel):
    """Remediation or operator action applied to a discrepancy."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: new_id("act"))
    tenant_id: str = Field(min_length=1)
    discrepancy_id: str = Field(min_length=1)
    action_type: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    notes: str = Field(default="")
    status: TriageActionStatus = Field(default=TriageActionStatus.EXECUTED)
    executed_at: datetime = Field(default_factory=utc_now)


class AuditRecord(BaseModel):
    """Append-only tamper-evident audit entry."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: new_id("aud"))
    tenant_id: str = Field(min_length=1)
    event_type: str = Field(min_length=1)
    entity_type: str = Field(min_length=1)
    entity_id: str = Field(min_length=1)
    actor: str = Field(default="system", min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str | None = Field(default=None)
    content_hash: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=utc_now)


class WiredCapability(BaseModel):
    """Metadata describing a reused L3-verified ENVIOR capability."""

    model_config = ConfigDict(extra="forbid")

    name: str
    maturity: str = "L3"
    status: str = "wired"
