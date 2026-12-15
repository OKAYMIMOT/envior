"""PR IA-11 — Context Retrieval and Assembly Engine data models.

Defines typed contracts for multi-domain context retrieval, relevance ranking,
deduplication, freshness checking, loss-aware compression, token budgeting,
source attribution, package persistence, and independent retrieval evaluation.

Reuses ENVIOR L3-verified capabilities via `packages.common_models.context_pack`:
- instructor-data-models
- instructor-api-subsystem
- instructor-container-blueprint
- qdrant-client-data-models
- openai-swarm-data-models
- stripe-python-api-subsystem
- unleash-client-python-container-blueprint
- resend-python-container-blueprint
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.context_pack import (
    L3_VERIFIED_CAPABILITIES,
    ContextPriority,
    ContextProvenance,
)


class ContextDomain(StrEnum):
    """Supported context domains for the Shared Intelligence Runtime."""

    TASK = "task"
    PROJECT = "project"
    REPOSITORY = "repository"
    RESEARCH_EVIDENCE = "research_evidence"
    ENGINEERING_MEMORY = "engineering_memory"
    CAPABILITY_CATALOG = "capability_catalog"
    TASK_HISTORY = "task_history"


class FreshnessStatus(StrEnum):
    """Freshness classification of a retrieved context record."""

    FRESH = "fresh"
    AGING = "aging"
    STALE = "stale"
    UNKNOWN = "unknown"


class ContextSourceRecord(BaseModel):
    """Original authoritative record registered for context retrieval."""

    record_id: str = Field(min_length=1)
    domain: ContextDomain
    title: str = Field(min_length=1)
    content: str = Field(min_length=1)
    project_id: str | None = None
    task_id: str | None = None
    source_ref: str = Field(min_length=1)
    commit_sha: str | None = None
    author: str | None = None
    tags: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    unresolved_issues: list[str] = Field(default_factory=list)
    priority: ContextPriority = ContextPriority.NORMAL
    verified: bool = False
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    ttl_seconds: int | None = Field(default=None, ge=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class RetrievedContextRecord(BaseModel):
    """A ranked, attributed, budget-fit context item included in a package."""

    record_id: str = Field(min_length=1)
    original_record_id: str = Field(min_length=1)
    domain: ContextDomain
    title: str = Field(min_length=1)
    content: str = Field(min_length=1)
    is_compressed: bool = False
    original_tokens: int = Field(ge=0)
    assembled_tokens: int = Field(ge=0)
    relevance_score: float = Field(ge=0.0, le=1.0)
    freshness_status: FreshnessStatus = FreshnessStatus.FRESH
    age_seconds: float | None = Field(default=None, ge=0.0)
    source_reference: ContextProvenance
    preserved_requirements: list[str] = Field(default_factory=list)
    preserved_constraints: list[str] = Field(default_factory=list)
    preserved_decisions: list[str] = Field(default_factory=list)
    preserved_unresolved_issues: list[str] = Field(default_factory=list)
    retrieved_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class ExcludedContextRecord(BaseModel):
    """Record excluded during assembly with explicit reason for auditability."""

    record_id: str = Field(min_length=1)
    domain: ContextDomain
    title: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    relevance_score: float = Field(default=0.0, ge=0.0, le=1.0)
    estimated_tokens: int = Field(default=0, ge=0)
    source_ref: str = Field(default="")


class ContextAssemblyRequest(BaseModel):
    """Request to retrieve and assemble a task-specific context package."""

    task_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    query: str = Field(min_length=1)
    agent_role: str = Field(default="engineer", min_length=1)
    max_tokens: int = Field(default=2048, ge=1)
    reserved_tokens: int = Field(default=256, ge=0)
    min_relevance: float = Field(default=0.15, ge=0.0, le=1.0)
    allowed_domains: list[ContextDomain] | None = None
    max_age_seconds: int | None = Field(default=None, ge=1)
    exclude_stale: bool = True
    enable_compression: bool = True
    compression_threshold_tokens: int = Field(default=120, ge=20)
    deduplicate: bool = True
    persist: bool = True
    records: list[ContextSourceRecord] = Field(default_factory=list)
    repo_files: list[str] = Field(default_factory=list)
    top_k: int | None = Field(default=None, ge=1)


class ContextAssemblyPackage(BaseModel):
    """Assembled task-specific context package with full provenance and accounting."""

    package_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    agent_role: str = Field(min_length=1)
    query: str = Field(min_length=1)
    retrieved_records: list[RetrievedContextRecord] = Field(default_factory=list)
    source_references: list[ContextProvenance] = Field(default_factory=list)
    excluded_records: list[ExcludedContextRecord] = Field(default_factory=list)
    retrieval_timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    total_tokens: int = Field(default=0, ge=0)
    budget_tokens: int = Field(default=0, ge=0)
    reserved_tokens: int = Field(default=0, ge=0)
    tokens_saved_by_compression: int = Field(default=0, ge=0)
    duplicates_removed: int = Field(default=0, ge=0)
    stale_excluded: int = Field(default=0, ge=0)
    known_limitations: list[str] = Field(default_factory=list)
    persisted_path: str | None = None
    capabilities_reused: list[str] = Field(
        default_factory=lambda: list(L3_VERIFIED_CAPABILITIES.keys())
    )


class ContextEvaluationRequest(BaseModel):
    """Input for independent evaluation of an assembled context package."""

    expected_record_ids: list[str] = Field(default_factory=list)
    forbidden_record_ids: list[str] = Field(default_factory=list)


class ContextEvaluationReport(BaseModel):
    """Independent evaluation metrics for a context retrieval package."""

    package_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    retrieved_count: int = Field(ge=0)
    precision: float = Field(ge=0.0, le=1.0)
    recall: float = Field(ge=0.0, le=1.0)
    budget_utilization: float = Field(ge=0.0)
    budget_respected: bool
    all_sources_attributed: bool
    original_records_accessible: bool
    forbidden_leak_count: int = Field(default=0, ge=0)
    passed: bool
    notes: list[str] = Field(default_factory=list)
