"""Canonical Pydantic v2 domain models for supply chain disruption recovery."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:12]}"


class SeverityLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SignalSource(str, Enum):
    ERP = "erp"
    LOGISTICS = "logistics"
    SUPPLIER_PORTAL = "supplier_portal"
    NEWS_FEED = "news_feed"
    IOT_TELEMETRY = "iot_telemetry"
    SYNTHETIC = "synthetic"


class DiscrepancyStatus(str, Enum):
    OPEN = "open"
    TRIAGED = "triaged"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class TriageActionType(str, Enum):
    REROUTE_SHIPMENT = "reroute_shipment"
    ACTIVATE_BACKUP_VENDOR = "activate_backup_vendor"
    EXPEDITE_ORDER = "expedite_order"
    ESCALATE_PROCUREMENT = "escalate_procurement"
    ACKNOWLEDGE = "acknowledge"
    DISMISS = "dismiss"


class Signal(BaseModel):
    """Normalized supply chain event or telemetry signal."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("sig"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    vendor_id: str = Field(..., min_length=1, max_length=128)
    tier: int = Field(default=1, ge=1, le=5)
    source: SignalSource = Field(default=SignalSource.ERP)
    signal_type: str = Field(..., min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    observed_at: datetime = Field(default_factory=_utc_now)
    content_hash: str | None = Field(default=None, max_length=128)


class Discrepancy(BaseModel):
    """Detected supply chain disruption, drift, or multi-tier vendor anomaly."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("disc"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    signal_ids: list[str] = Field(default_factory=list)
    vendor_id: str = Field(..., min_length=1, max_length=128)
    tier: int = Field(default=1, ge=1, le=5)
    category: str = Field(..., min_length=1, max_length=128)
    severity: SeverityLevel = Field(default=SeverityLevel.MEDIUM)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    root_cause_summary: str = Field(..., min_length=1, max_length=2000)
    recommended_action: TriageActionType = Field(default=TriageActionType.ESCALATE_PROCUREMENT)
    status: DiscrepancyStatus = Field(default=DiscrepancyStatus.OPEN)
    detected_at: datetime = Field(default_factory=_utc_now)


class TriageAction(BaseModel):
    """Operator or automated remediation action taken on a discrepancy."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("tri"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    discrepancy_id: str = Field(..., min_length=1, max_length=128)
    action_type: TriageActionType
    actor: str = Field(..., min_length=1, max_length=128)
    rationale: str = Field(..., min_length=1, max_length=2000)
    parameters: dict[str, Any] = Field(default_factory=dict)
    status: str = Field(default="executed", min_length=1, max_length=64)
    executed_at: datetime = Field(default_factory=_utc_now)


class AuditRecord(BaseModel):
    """Append-only tamper-evident audit ledger entry."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: _new_id("aud"))
    tenant_id: str = Field(..., min_length=1, max_length=128)
    entity_type: str = Field(..., min_length=1, max_length=64)
    entity_id: str = Field(..., min_length=1, max_length=128)
    action: str = Field(..., min_length=1, max_length=128)
    actor: str = Field(..., min_length=1, max_length=128)
    payload_hash: str = Field(..., min_length=1, max_length=128)
    previous_hash: str | None = Field(default=None, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)
    recorded_at: datetime = Field(default_factory=_utc_now)


class HealthResponse(BaseModel):
    status: str
    service: str
    timestamp: datetime


class ReadyResponse(BaseModel):
    status: str
    service: str
    checks: dict[str, str]


class VersionResponse(BaseModel):
    service: str
    title: str
    version: str
    environment: str


class WiredCapabilityItem(BaseModel):
    id: str
    maturity: str = "L3"
    reuse_cost_usd: float = 0.0


class WiredCapabilitiesResponse(BaseModel):
    service: str
    count: int
    capabilities: list[WiredCapabilityItem]


class SignalIngestRequest(BaseModel):
    """Request payload for live or synthetic signal ingestion."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(..., min_length=1, max_length=128)
    source: SignalSource = Field(default=SignalSource.ERP)
    records: list[dict[str, Any]] = Field(default_factory=list)
    use_synthetic_fallback: bool = Field(default=False)
    fallback_limit: int = Field(default=5, ge=1, le=50)
    actor: str = Field(default="api", min_length=1, max_length=128)


class SignalIngestResponse(BaseModel):
    """Response payload for signal ingestion."""

    tenant_id: str
    source: SignalSource
    ingested_count: int
    used_fallback: bool
    signals: list[Signal]


class SignalListResponse(BaseModel):
    """Tenant-scoped list of persisted signals."""

    tenant_id: str
    count: int
    signals: list[dict[str, Any]]


class ConnectorInfo(BaseModel):
    name: str
    source: str
    description: str
    supports_synthetic_fallback: bool = True


class ConnectorListResponse(BaseModel):
    count: int
    connectors: list[ConnectorInfo]
