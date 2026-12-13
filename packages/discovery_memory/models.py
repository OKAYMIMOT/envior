"""Canonical data models for PR 1.6 — Research memory."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MemoryEntryKind(str, Enum):
    """Supported categories of research memory entries."""

    ACCEPTED_FINDING = "accepted_finding"
    UNRESOLVED_QUESTION = "unresolved_question"
    REJECTED_CLAIM = "rejected_claim"
    NEGATIVE_RESULT = "negative_result"
    APPLICABILITY_LIMIT = "applicability_limit"


class PromotionStatus(str, Enum):
    """Explicit lifecycle state preventing silent promotion to facts."""

    MEMORY_ONLY = "memory_only"
    CANDIDATE_FOR_REVIEW = "candidate_for_review"
    PROMOTED_TO_FACT = "promoted_to_fact"


class MemoryProvenance(BaseModel):
    """Traceability metadata linking a memory entry to sources, claims, and evidence."""

    source_ids: list[str] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    investigation_id: Optional[str] = None
    author: str = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=_utc_now)


class MemoryEntry(BaseModel):
    """Versioned, traceable research memory record."""

    entry_id: str = Field(..., min_length=1)
    kind: MemoryEntryKind
    title: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    applicability_scope: str = Field(default="general")
    version: int = Field(default=1, ge=1)
    previous_version_id: Optional[str] = None
    promotion_status: PromotionStatus = Field(default=PromotionStatus.MEMORY_ONLY)
    promoted_by: Optional[str] = None
    promotion_justification: Optional[str] = None
    provenance: MemoryProvenance
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)
