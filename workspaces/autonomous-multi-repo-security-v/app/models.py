"""Canonical Pydantic v2 domain models for security vulnerability triage & compliance."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


class SeverityLevel(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class TriageStatus(str, Enum):
    OPEN = "open"
    TRIAGED = "triaged"
    IN_PROGRESS = "in_progress"
    REMEDIATED = "remediated"
    DISMISSED = "dismissed"


class Signal(BaseModel):
    """Normalized CI/CD security or compliance signal ingested from a repository."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("sig"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    repo: str = Field(..., min_length=1, max_length=256)
    pipeline_id: str = Field(..., min_length=1, max_length=128)
    source: str = Field(..., min_length=1, max_length=64)
    severity: SeverityLevel = Field(default=SeverityLevel.MEDIUM)
    title: str = Field(..., min_length=1, max_length=256)
    description: str = Field(default="", max_length=4096)
    payload: Dict[str, Any] = Field(default_factory=dict)
    observed_at: datetime = Field(default_factory=_utc_now)
    content_hash: Optional[str] = Field(default=None, max_length=128)


class Discrepancy(BaseModel):
    """Detected vulnerability or compliance discrepancy derived from one or more signals."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("disc"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    signal_id: str = Field(..., min_length=1, max_length=128)
    category: str = Field(..., min_length=1, max_length=64)
    severity: SeverityLevel = Field(default=SeverityLevel.HIGH)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    summary: str = Field(..., min_length=1, max_length=512)
    root_cause: str = Field(default="", max_length=2048)
    recommended_action: str = Field(default="", max_length=1024)
    status: TriageStatus = Field(default=TriageStatus.OPEN)
    detected_at: datetime = Field(default_factory=_utc_now)


class TriageAction(BaseModel):
    """Operator or automated remediation action applied to a discrepancy."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("act"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    discrepancy_id: str = Field(..., min_length=1, max_length=128)
    action_type: str = Field(..., min_length=1, max_length=64)
    actor: str = Field(..., min_length=1, max_length=128)
    rationale: str = Field(default="", max_length=2048)
    status: TriageStatus = Field(default=TriageStatus.TRIAGED)
    created_at: datetime = Field(default_factory=_utc_now)


class AuditRecord(BaseModel):
    """Immutable append-only audit ledger entry with tamper-evident hash chaining."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("aud"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    entity_type: str = Field(..., min_length=1, max_length=64)
    entity_id: str = Field(..., min_length=1, max_length=128)
    event: str = Field(..., min_length=1, max_length=64)
    actor: str = Field(..., min_length=1, max_length=128)
    payload_hash: str = Field(..., min_length=16, max_length=128)
    prev_hash: Optional[str] = Field(default=None, max_length=128)
    recorded_at: datetime = Field(default_factory=_utc_now)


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


class WiredCapabilitiesResponse(BaseModel):
    service: str
    maturity: str = "L3"
    count: int
    capabilities: List[str]
