"""Canonical Pydantic v2 domain models for clinical trial protocol deviation detection."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:12]}"


class SeverityLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class DiscrepancyStatus(str, Enum):
    OPEN = "open"
    TRIAGED = "triaged"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class TriageActionStatus(str, Enum):
    PENDING = "pending"
    EXECUTED = "executed"
    FAILED = "failed"


class Signal(BaseModel):
    """Normalized clinical trial signal ingested from EDC, eTMF, or lab feeds."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("sig"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    source: str = Field(..., min_length=1, max_length=128)
    trial_id: str = Field(..., min_length=1, max_length=128)
    site_id: str = Field(default="site-001", min_length=1, max_length=128)
    protocol_version: str = Field(default="v1.0", min_length=1, max_length=64)
    signal_type: str = Field(default="protocol_event", min_length=1, max_length=128)
    payload: Dict[str, Any] = Field(default_factory=dict)
    observed_at: datetime = Field(default_factory=_utc_now)
    content_hash: Optional[str] = Field(default=None, max_length=64)

    @field_validator("tenant_id", "source", "trial_id")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank")
        return cleaned


class Discrepancy(BaseModel):
    """Detected protocol deviation or regulatory compliance discrepancy."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("disc"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    signal_id: str = Field(..., min_length=1, max_length=128)
    category: str = Field(..., min_length=1, max_length=128)
    severity: SeverityLevel = Field(default=SeverityLevel.MEDIUM)
    title: str = Field(..., min_length=1, max_length=256)
    description: str = Field(default="", max_length=4000)
    root_cause_score: float = Field(default=0.5, ge=0.0, le=1.0)
    recommended_remediation: str = Field(default="Review protocol deviation and log CAPA.")
    status: DiscrepancyStatus = Field(default=DiscrepancyStatus.OPEN)
    detected_at: datetime = Field(default_factory=_utc_now)


class TriageAction(BaseModel):
    """Remediation or escalation action taken on a discrepancy."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("act"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    discrepancy_id: str = Field(..., min_length=1, max_length=128)
    action_type: str = Field(..., min_length=1, max_length=128)
    actor: str = Field(default="system", min_length=1, max_length=128)
    rationale: str = Field(default="", max_length=2000)
    status: TriageActionStatus = Field(default=TriageActionStatus.PENDING)
    created_at: datetime = Field(default_factory=_utc_now)


class AuditRecord(BaseModel):
    """Tamper-evident audit ledger entry for regulatory compliance (21 CFR Part 11 style)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("aud"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    entity_type: str = Field(..., min_length=1, max_length=64)
    entity_id: str = Field(..., min_length=1, max_length=128)
    event: str = Field(..., min_length=1, max_length=128)
    actor: str = Field(default="system", min_length=1, max_length=128)
    content_hash: str = Field(..., min_length=16, max_length=128)
    previous_hash: Optional[str] = Field(default=None, max_length=128)
    timestamp: datetime = Field(default_factory=_utc_now)


class HealthResponse(BaseModel):
    status: str
    service: str
    timestamp: datetime


class ReadyResponse(BaseModel):
    ready: bool
    service: str
    checks: Dict[str, str]


class VersionResponse(BaseModel):
    service: str
    version: str
    environment: str


class CapabilitiesWiredResponse(BaseModel):
    service: str
    count: int
    capabilities: List[Dict[str, str]]
