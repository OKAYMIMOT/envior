"""Core Pydantic v2 domain models for discrepancy tracking and provenance."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

SeverityLevel = Literal["low", "medium", "high", "critical"]


class DiscrepancyRecord(BaseModel):
    """Represents a detected discrepancy scoped to a tenant with SHA-256 provenance."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str = ""
    severity: SeverityLevel
    status: str = "open"
    provenance_hash: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("title", "tenant_id")
    @classmethod
    def _reject_blank_strings(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty or whitespace-only")
        return stripped


class EvidenceItem(BaseModel):
    """Represents supporting evidence linked to a discrepancy record."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str = Field(..., min_length=1)
    discrepancy_id: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1)
    content: str = Field(..., min_length=1)
    provenance_hash: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AuditLedgerEntry(BaseModel):
    """Immutable audit log entry recording state transitions and provenance."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str = Field(..., min_length=1)
    entity_type: str = Field(..., min_length=1)
    entity_id: str = Field(..., min_length=1)
    action: str = Field(..., min_length=1)
    provenance_hash: str = Field(..., min_length=1)
    prev_hash: str = ""
    entry_hash: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class APIError(BaseModel):
    """Structured error response model."""

    detail: str
    code: str = "error"
    status_code: int = 400
