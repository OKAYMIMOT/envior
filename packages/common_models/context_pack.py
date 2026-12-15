"""P7-03 — Context engineering and retrieval pack data models.

Defines typed contracts for task-specific context packs, exact source/symbol
retrieval, memory and evidence selection, priority-based token budgeting,
prior-attempt summaries, provenance inspection, and baseline quality/token
benchmarking.

Reuses ENVIOR L3-verified capability patterns (instructor-data-models,
openai-swarm-data-models, qdrant-client-data-models, instructor-api-subsystem,
stripe-python-api-subsystem, unleash-client-python-container-blueprint,
resend-python-container-blueprint, instructor-container-blueprint).
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic schemas for context packs, contracts, and inspection reports",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane endpoints for building, inspecting, and benchmarking packs",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized worker contract compatibility for deterministic context assembly",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Ranked retrieval payloads, score metadata, and provenance point structures",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent handoff context payloads and prior-attempt continuity summaries",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Token budget accounting, utilization metering, and spend-cap tracking",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Policy-driven retrieval thresholds and priority gating semantics",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Structured failure-evidence summaries for prior attempt diagnostics",
    },
}


class ContextPriority(StrEnum):
    """Priority tiers governing budget allocation during context pack assembly."""

    REQUIRED_CONTRACT = "required_contract"
    CRITICAL = "critical"
    HIGH = "high"
    NORMAL = "normal"
    LOW = "low"


PRIORITY_RANK: dict[ContextPriority, int] = {
    ContextPriority.REQUIRED_CONTRACT: 0,
    ContextPriority.CRITICAL: 1,
    ContextPriority.HIGH: 2,
    ContextPriority.NORMAL: 3,
    ContextPriority.LOW: 4,
}


class ContextSectionType(StrEnum):
    """Semantic section of a task-specific context pack (Roadmap 5.3)."""

    OBJECTIVE_DOD = "objective_dod"
    REQUIREMENTS = "requirements"
    OUTPUT_SCHEMA = "output_schema"
    CONSTRAINTS_BUDGET = "constraints_budget"
    SOURCE_SYMBOL = "source_symbol"
    CATALOG_CANDIDATE = "catalog_candidate"
    ARCHITECTURE_DECISION = "architecture_decision"
    ENGINEERING_MEMORY = "engineering_memory"
    PRIOR_ATTEMPT = "prior_attempt"
    EVIDENCE = "evidence"


class ContextProvenance(BaseModel):
    """Immutable provenance metadata for any included or excluded context item."""

    source_id: str = Field(min_length=1)
    source_type: str = Field(min_length=1)
    location: str = Field(min_length=1)
    symbol_name: str | None = None
    line_start: int | None = Field(default=None, ge=1)
    line_end: int | None = Field(default=None, ge=1)
    commit_sha: str | None = None
    verified: bool = False
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class SourceSymbolMatch(BaseModel):
    """Exact source symbol extracted deterministically from a file."""

    file_path: str = Field(min_length=1)
    symbol_name: str = Field(min_length=1)
    symbol_kind: str = Field(default="function")
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    signature: str = ""
    content: str = ""
    token_count: int = Field(default=0, ge=0)
    relevance_score: float = Field(default=0.5, ge=0.0, le=1.0)
    provenance: ContextProvenance


class PriorAttemptInput(BaseModel):
    """Raw prior attempt record submitted to the context pack builder."""

    attempt_number: int = Field(ge=1)
    status: str = Field(default="failed", min_length=1)
    approach: str = Field(default="")
    raw_log: str = Field(default="")
    failure_reasons: list[str] = Field(default_factory=list)
    fixes_attempted: list[str] = Field(default_factory=list)
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class PriorAttemptSummary(BaseModel):
    """Compacted summary of a prior attempt with failure evidence."""

    attempt_number: int = Field(ge=1)
    status: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    failure_evidence: list[str] = Field(default_factory=list)
    avoid_repeating: list[str] = Field(default_factory=list)
    raw_tokens: int = Field(default=0, ge=0)
    summary_tokens: int = Field(default=0, ge=0)
    tokens_saved: int = Field(default=0, ge=0)
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class CandidateEvidenceInput(BaseModel):
    """Input record for catalog candidates, architecture decisions, memory, or evidence."""

    item_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    content: str = Field(min_length=1)
    source_type: str = Field(default="documentation")
    location: str = Field(default="inline")
    commit_sha: str | None = None
    verified: bool = False
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    priority: ContextPriority = ContextPriority.NORMAL
    tags: list[str] = Field(default_factory=list)


class TaskContractSpec(BaseModel):
    """Mandatory task contract that must accompany every agent context pack."""

    objective: str = Field(min_length=1)
    definition_of_done: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    constraints: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    budget_usd: float | None = Field(default=None, ge=0.0)
    deadline_iso: str | None = None


class ContextPackItem(BaseModel):
    """An item selected into the final context pack with provenance and rationale."""

    item_id: str = Field(min_length=1)
    section: ContextSectionType
    priority: ContextPriority
    title: str = Field(min_length=1)
    content: str = Field(min_length=1)
    token_count: int = Field(ge=0)
    relevance_score: float = Field(ge=0.0, le=1.0)
    provenance: ContextProvenance
    inclusion_reason: str = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)


class ExcludedContextItem(BaseModel):
    """A candidate item excluded from the pack with explicit exclusion rationale."""

    item_id: str = Field(min_length=1)
    section: ContextSectionType
    priority: ContextPriority
    title: str = Field(min_length=1)
    token_count: int = Field(ge=0)
    relevance_score: float = Field(ge=0.0, le=1.0)
    provenance: ContextProvenance
    exclusion_reason: str = Field(min_length=1)


class ContextPackInspection(BaseModel):
    """Inspectable audit view explaining what was included, excluded, and why."""

    pack_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    included_count: int = Field(ge=0)
    excluded_count: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    budget_tokens: int = Field(ge=0)
    utilization_ratio: float = Field(ge=0.0)
    tokens_by_section: dict[str, int] = Field(default_factory=dict)
    tokens_by_priority: dict[str, int] = Field(default_factory=dict)
    required_contracts_preserved: bool = True
    provenance_entries: list[ContextProvenance] = Field(default_factory=list)
    inclusion_report: list[dict[str, Any]] = Field(default_factory=list)
    exclusion_report: list[dict[str, Any]] = Field(default_factory=list)


class ContextPack(BaseModel):
    """Complete task-specific context pack delivered to an agent."""

    pack_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    task_type: str = Field(default="general")
    query: str = Field(min_length=1)
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    contract: TaskContractSpec
    items: list[ContextPackItem] = Field(default_factory=list)
    excluded_items: list[ExcludedContextItem] = Field(default_factory=list)
    prior_attempts: list[PriorAttemptSummary] = Field(default_factory=list)
    total_tokens: int = Field(ge=0)
    budget_tokens: int = Field(ge=0)
    inspection: ContextPackInspection
    l3_capabilities_used: list[str] = Field(
        default_factory=lambda: list(L3_VERIFIED_CAPABILITIES.keys())
    )


class ContextPackRequest(BaseModel):
    """Input payload for building a task-specific context pack."""

    task_id: str = Field(min_length=1)
    task_type: str = Field(default="implementation", min_length=1)
    query: str = Field(min_length=1)
    contract: TaskContractSpec
    max_tokens: int = Field(default=4000, ge=64)
    reserved_tokens: int = Field(default=256, ge=0)
    min_relevance: float = Field(default=0.2, ge=0.0, le=1.0)
    workspace_files: dict[str, str] = Field(default_factory=dict)
    file_paths: list[str] = Field(default_factory=list)
    target_symbols: list[str] = Field(default_factory=list)
    catalog_candidates: list[CandidateEvidenceInput] = Field(default_factory=list)
    architecture_decisions: list[CandidateEvidenceInput] = Field(default_factory=list)
    memory_entries: list[CandidateEvidenceInput] = Field(default_factory=list)
    evidence_items: list[CandidateEvidenceInput] = Field(default_factory=list)
    prior_attempts: list[PriorAttemptInput] = Field(default_factory=list)
    max_symbols: int = Field(default=12, ge=1, le=100)


class RetrievalQualityMetrics(BaseModel):
    """Precision, recall, F1, and contract coverage metrics for context retrieval."""

    precision: float = Field(ge=0.0, le=1.0)
    recall: float = Field(ge=0.0, le=1.0)
    f1: float = Field(ge=0.0, le=1.0)
    required_contract_coverage: float = Field(ge=0.0, le=1.0)
    signal_density_per_1k_tokens: float = Field(ge=0.0)


class ContextBenchmarkRequest(BaseModel):
    """Request to benchmark a P7-03 retrieval pack against a full-context baseline."""

    pack_request: ContextPackRequest
    expected_signals: list[str] = Field(min_length=1)
    distractor_signals: list[str] = Field(default_factory=list)


class ContextBenchmarkComparison(BaseModel):
    """Comparison of quality and token efficiency between baseline and retrieval pack."""

    task_id: str = Field(min_length=1)
    pack_id: str = Field(min_length=1)
    baseline_tokens: int = Field(ge=0)
    pack_tokens: int = Field(ge=0)
    tokens_saved: int
    token_reduction_pct: float
    baseline_metrics: RetrievalQualityMetrics
    pack_metrics: RetrievalQualityMetrics
    quality_delta: float
    quality_retained: bool
    verdict: str = Field(min_length=1)
