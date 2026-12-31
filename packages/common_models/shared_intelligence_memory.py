"""Shared Intelligence Memory data models (PR IA-12).

Defines the 7 strictly separated memory domains shared across ENVIOR and
DscvrySrch, along with provenance, epistemic knowledge classes, verification
status, versioning, supersession, and access control contracts.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _new_record_id() -> str:
    return f"mem_{uuid.uuid4().hex[:16]}"


class MemoryDomain(StrEnum):
    """Seven required shared intelligence memory domains."""

    RESEARCH = "research"
    SOFTWARE = "software"
    PROJECT = "project"
    AGENT = "agent"
    MODEL = "model"
    EXECUTION = "execution"
    EVALUATION = "evaluation"


class ProductScope(StrEnum):
    """Logical product boundary for memory ownership and authorization."""

    ENVIOR = "envior"
    DSCVRYSRCH = "dscvrysrch"
    SHARED = "shared"


class KnowledgeClass(StrEnum):
    """Epistemic classification distinguishing trust levels of memory records."""

    MODEL_SUGGESTION = "model_suggestion"
    RETRIEVED_EXTERNAL = "retrieved_external"
    HUMAN_APPROVED = "human_approved"
    INDEPENDENTLY_VERIFIED = "independently_verified"
    VERIFIED_CAPABILITY = "verified_capability"


class VerificationStatus(StrEnum):
    """Verification lifecycle state of a memory record."""

    UNVERIFIED = "unverified"
    PENDING_REVIEW = "pending_review"
    VERIFIED = "verified"
    DISPUTED = "disputed"
    SUPERSEDED = "superseded"
    REMOVED = "removed"


class RetentionPolicy(StrEnum):
    """Data-retention policy governing correction and removal."""

    STANDARD = "standard"
    AUDIT_LOCKED = "audit_locked"
    EPHEMERAL = "ephemeral"


class SourceReference(BaseModel):
    """Immutable provenance reference for a memory record."""

    source_id: str = Field(..., min_length=1)
    source_type: str = Field(
        ..., min_length=1
    )  # e.g. repo_commit, url, test_run, benchmark, human_review
    uri: str = ""
    commit_sha: str | None = None
    excerpt: str = ""
    captured_at: datetime = Field(default_factory=_utc_now)


class AccessControlPolicy(BaseModel):
    """Access control policy enforcing product separation and shared authorization."""

    owner_product: ProductScope = ProductScope.SHARED
    read_products: list[ProductScope] = Field(
        default_factory=lambda: [ProductScope.ENVIOR, ProductScope.DSCVRYSRCH]
    )
    write_products: list[ProductScope] = Field(
        default_factory=lambda: [ProductScope.ENVIOR, ProductScope.DSCVRYSRCH]
    )
    allowed_roles: list[str] = Field(
        default_factory=list
    )  # empty means any role within authorized product


class MemoryRecord(BaseModel):
    """Canonical shared intelligence memory record."""

    record_id: str = Field(default_factory=_new_record_id)
    domain: MemoryDomain
    record_type: str = Field(..., min_length=1)
    title: str = ""
    content: str = Field(..., min_length=1)
    content_hash: str = ""
    source_refs: list[SourceReference] = Field(default_factory=list)
    project_id: str | None = None
    agent_id: str | None = None
    knowledge_class: KnowledgeClass = KnowledgeClass.MODEL_SUGGESTION
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    version: int = Field(default=1, ge=1)
    supersedes_record_id: str | None = None
    superseded_by_record_id: str | None = None
    access_control: AccessControlPolicy = Field(default_factory=AccessControlPolicy)
    retention_policy: RetentionPolicy = RetentionPolicy.STANDARD
    verified_by: str | None = None
    verified_at: datetime | None = None
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)
    deleted_at: datetime | None = None
    deletion_reason: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def is_verified(self) -> bool:
        return self.verification_status == VerificationStatus.VERIFIED

    @property
    def is_trusted(self) -> bool:
        return self.is_verified and self.knowledge_class in {
            KnowledgeClass.HUMAN_APPROVED,
            KnowledgeClass.INDEPENDENTLY_VERIFIED,
            KnowledgeClass.VERIFIED_CAPABILITY,
        }


class MemoryQuery(BaseModel):
    """Structured query against the shared intelligence memory store."""

    requester_product: ProductScope
    requester_role: str | None = None
    domain: MemoryDomain | None = None
    record_type: str | None = None
    project_id: str | None = None
    agent_id: str | None = None
    knowledge_class: KnowledgeClass | None = None
    verification_status: VerificationStatus | None = None
    verified_only: bool = False
    include_superseded: bool = False
    include_removed: bool = False
    min_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    query_text: str | None = None
    limit: int = Field(default=50, ge=1, le=500)


class DuplicateCheckResult(BaseModel):
    """Result of duplicate detection for a candidate memory record."""

    is_duplicate: bool
    content_hash: str
    matching_record_ids: list[str] = Field(default_factory=list)


class MemoryStoreResult(BaseModel):
    """Result of storing a memory record."""

    record: MemoryRecord
    duplicate_detected: bool = False
    duplicate_record_ids: list[str] = Field(default_factory=list)


class ProvenanceChain(BaseModel):
    """Full version and supersession lineage for a memory record."""

    record_id: str
    domain: MemoryDomain
    lineage: list[MemoryRecord] = Field(default_factory=list)
    all_source_refs: list[SourceReference] = Field(default_factory=list)
