"""Domain models for Incident & On-Call Ops Portal."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["SEV1", "SEV2", "SEV3", "SEV4"]
IncidentStatus = Literal["triggered", "acknowledged", "escalated", "resolved"]

SLA_MINUTES: dict[str, int] = {
    "SEV1": 15,
    "SEV2": 30,
    "SEV3": 120,
    "SEV4": 480,
}


class IncidentCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    service: str = Field(min_length=2, max_length=80)
    severity: Severity = "SEV2"
    summary: str = Field(default="", max_length=1000)
    runbook_url: str = Field(default="https://runbooks.internal/triage", max_length=300)
    assignee: str = Field(default="oncall-primary", max_length=80)


class EscalationPolicy(BaseModel):
    id: str
    name: str
    primary_oncall: str
    secondary_oncall: str
    escalate_after_minutes: int


class IncidentRead(BaseModel):
    id: str
    title: str
    service: str
    severity: Severity
    status: IncidentStatus
    summary: str
    runbook_url: str
    assignee: str
    escalation_level: int
    sla_minutes: int
    sla_remaining_minutes: int
    sla_breached: bool
    created_at: str
    updated_at: str
    resolved_at: str | None = None
