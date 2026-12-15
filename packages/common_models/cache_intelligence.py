"""P7-07 — Cache and incremental intelligence Pydantic models.

Defines canonical cache key inputs, immutable artifact records, repository
commit/file hash state, symbol & embedding index cache records, safe model-result
cache contracts, dependency-aware invalidation reports, observability snapshots,
and cold-vs-warm run comparison reports.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized execution blueprint for cacheable analysis workers",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic data contracts for typed cache envelopes",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Typed FastAPI request/response patterns for cache control-plane routes",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Worker container blueprint for stale-cache & invalidation notifications",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Structured agent handoff & model-call envelope contracts",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Vector payload and point metadata contracts for embedding cache reuse",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flag / cache-policy rollout container blueprint",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent API & deterministic key handling patterns",
    },
}


class CacheNamespace(StrEnum):
    """Logical cache namespaces tracked for observability and invalidation."""

    ARTIFACT = "artifact"
    REPO_FILE = "repo_file"
    SYMBOL_INDEX = "symbol_index"
    EMBEDDING = "embedding"
    MODEL_RESULT = "model_result"


class CacheLookupStatus(StrEnum):
    """Outcome of a cache lookup."""

    HIT = "hit"
    MISS = "miss"
    STALE_REJECTED = "stale_rejected"
    VERIFICATION_BYPASSED = "verification_bypassed"
    UNSAFE_REJECTED = "unsafe_rejected"
    INTEGRITY_FAILED = "integrity_failed"


class CacheKeyInputs(BaseModel):
    """All version, identity, and configuration inputs required to derive a safe cache key."""

    model_config = ConfigDict(extra="forbid")

    namespace: CacheNamespace
    artifact_type: str = Field(..., min_length=1)
    subject_id: str = Field(..., min_length=1, description="Repo/file/chunk/task identifier")
    content_sha256: str = Field(..., min_length=8)
    commit_sha: str = Field(default="unknown")
    analyzer_version: str = Field(default="1.0.0")
    schema_version: str = Field(default="1.0.0")
    toolchain_version: str = Field(default="1.0.0")
    config_hash: str = Field(default="default")
    extra_dimensions: dict[str, str] = Field(default_factory=dict)


class ImmutableArtifactRecord(BaseModel):
    """Immutable, content-addressed analysis artifact stored in the artifact cache."""

    model_config = ConfigDict(extra="forbid")

    cache_key: str = Field(..., min_length=16)
    key_inputs: CacheKeyInputs
    payload: dict[str, Any]
    payload_sha256: str = Field(..., min_length=16)
    dependency_files: list[str] = Field(default_factory=list)
    verification_safe: bool = Field(default=True)
    invalidation_epoch: int = Field(default=0, ge=0)
    size_bytes: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SymbolRecord(BaseModel):
    """Cached symbol extracted from a repository source file."""

    model_config = ConfigDict(extra="forbid")

    name: str
    kind: str  # function | class | async_function | constant
    signature: str
    lineno: int = Field(ge=1)


class CachedSymbolIndexEntry(BaseModel):
    """Cached per-file symbol index tied to file SHA-256 and parser/config versions."""

    model_config = ConfigDict(extra="forbid")

    cache_key: str
    file_path: str
    file_sha256: str
    commit_sha: str
    parser_version: str
    config_hash: str
    interface_signature: str
    imports: list[str] = Field(default_factory=list)
    symbols: list[SymbolRecord] = Field(default_factory=list)
    invalidation_epoch: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CachedEmbeddingEntry(BaseModel):
    """Cached vector embedding record modeled on Qdrant point metadata contracts."""

    model_config = ConfigDict(extra="forbid")

    cache_key: str
    point_id: str
    file_path: str
    chunk_id: str
    text_sha256: str
    embedding_model: str
    embedding_model_version: str
    config_hash: str
    dimensions: int = Field(ge=1)
    vector: list[float]
    payload_metadata: dict[str, Any] = Field(default_factory=dict)
    invalidation_epoch: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ModelCachePolicy(BaseModel):
    """Safety policy controlling when model results may be cached and reused."""

    model_config = ConfigDict(extra="forbid")

    max_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    default_ttl_seconds: int = Field(default=3600, ge=1)
    allow_verification_reuse: bool = Field(
        default=False,
        description="Verification runs bypass cached model outputs unless explicitly enabled with strict version pin.",
    )
    allow_side_effect_tasks: bool = Field(default=False)
    reject_secret_bearing_prompts: bool = Field(default=True)


class ModelCacheKeyInputs(BaseModel):
    """Version-pinned inputs required to safely cache a model result."""

    model_config = ConfigDict(extra="forbid")

    task_type: str = Field(..., min_length=1)
    model_id: str = Field(..., min_length=1)
    model_version: str = Field(..., min_length=1)
    prompt_template_version: str = Field(..., min_length=1)
    prompt_sha256: str = Field(..., min_length=8)
    context_sha256: str = Field(..., min_length=8)
    schema_version: str = Field(default="1.0.0")
    tool_policy_version: str = Field(default="1.0.0")
    config_hash: str = Field(default="default")
    commit_sha: str = Field(default="unknown")
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    seed: int | None = Field(default=0)
    has_side_effects: bool = Field(default=False)
    is_verification: bool = Field(default=False)
    contains_secrets: bool = Field(default=False)
    dependency_files: list[str] = Field(default_factory=list)


class CachedModelResult(BaseModel):
    """Stored model result entry with full provenance and integrity hash."""

    model_config = ConfigDict(extra="forbid")

    cache_key: str
    key_inputs: ModelCacheKeyInputs
    output: dict[str, Any]
    output_sha256: str
    tokens_saved_estimate: int = Field(default=0, ge=0)
    cost_saved_usd_estimate: float = Field(default=0.0, ge=0.0)
    latency_saved_ms_estimate: float = Field(default=0.0, ge=0.0)
    invalidation_epoch: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime


class CacheLookupResult(BaseModel):
    """Structured result for any cache lookup, making hits, misses, and stale rejections explicit."""

    model_config = ConfigDict(extra="forbid")

    status: CacheLookupStatus
    cache_key: str
    namespace: CacheNamespace
    hit: bool
    reason: str = ""
    payload: dict[str, Any] | None = None
    invalidation_epoch: int = Field(default=0, ge=0)


class InvalidationRequest(BaseModel):
    """Request to invalidate cache entries affected by changed files or version/config bumps."""

    model_config = ConfigDict(extra="forbid")

    changed_files: list[str] = Field(default_factory=list)
    interface_changed_files: list[str] = Field(default_factory=list)
    bump_global_epoch: bool = Field(default=False)
    reason: str = Field(default="dependency_change")


class InvalidationReport(BaseModel):
    """Detailed report of dependency-aware cache invalidation."""

    model_config = ConfigDict(extra="forbid")

    reason: str
    previous_epoch: int
    new_epoch: int
    directly_changed_files: list[str] = Field(default_factory=list)
    transitively_affected_files: list[str] = Field(default_factory=list)
    invalidated_artifact_keys: list[str] = Field(default_factory=list)
    invalidated_symbol_keys: list[str] = Field(default_factory=list)
    invalidated_embedding_keys: list[str] = Field(default_factory=list)
    invalidated_model_keys: list[str] = Field(default_factory=list)
    preserved_entry_count: int = Field(default=0, ge=0)


class NamespaceCacheMetrics(BaseModel):
    """Observability metrics for a single cache namespace."""

    model_config = ConfigDict(extra="forbid")

    namespace: CacheNamespace
    hits: int = 0
    misses: int = 0
    writes: int = 0
    invalidations: int = 0
    stale_rejections: int = 0
    verification_bypasses: int = 0
    unsafe_rejections: int = 0
    entry_count: int = 0
    total_bytes: int = 0
    estimated_time_saved_ms: float = 0.0
    estimated_tokens_saved: int = 0
    estimated_cost_saved_usd: float = 0.0

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return round(self.hits / total, 4) if total > 0 else 0.0


class CacheObservabilitySnapshot(BaseModel):
    """Aggregated cache observability snapshot across all namespaces."""

    model_config = ConfigDict(extra="forbid")

    current_epoch: int
    total_hits: int
    total_misses: int
    overall_hit_rate: float
    total_invalidations: int
    total_stale_rejections: int
    total_verification_bypasses: int
    total_estimated_time_saved_ms: float
    total_estimated_tokens_saved: int
    total_estimated_cost_saved_usd: float
    namespaces: dict[str, dict[str, Any]]
    captured_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class IncrementalRunMetrics(BaseModel):
    """Metrics captured for a single repository intelligence run (cold or warm)."""

    model_config = ConfigDict(extra="forbid")

    run_label: str
    commit_sha: str
    total_files: int
    files_reanalyzed: int
    files_reused_from_cache: int
    symbols_recomputed: int
    symbols_reused: int
    embeddings_recomputed: int
    embeddings_reused: int
    model_calls_executed: int
    model_calls_reused: int
    duration_ms: float
    output_digest: str
    verification_cache_bypassed: bool = False


class ColdVsWarmComparisonReport(BaseModel):
    """Side-by-side comparison of cold vs warm incremental intelligence runs."""

    model_config = ConfigDict(extra="forbid")

    cold_run: IncrementalRunMetrics
    warm_run: IncrementalRunMetrics
    incremental_edit_run: IncrementalRunMetrics | None = None
    outputs_identical_cold_vs_warm: bool
    speedup_ratio: float
    files_reuse_rate_warm: float
    symbols_reuse_rate_warm: float
    embeddings_reuse_rate_warm: float
    model_reuse_rate_warm: float
    observability: CacheObservabilitySnapshot


class ArtifactPutRequest(BaseModel):
    """API request payload to store an immutable artifact."""

    model_config = ConfigDict(extra="forbid")

    key_inputs: CacheKeyInputs
    payload: dict[str, Any]
    dependency_files: list[str] = Field(default_factory=list)
    verification_safe: bool = True


class ModelResultPutRequest(BaseModel):
    """API request payload to store a safe model result."""

    model_config = ConfigDict(extra="forbid")

    key_inputs: ModelCacheKeyInputs
    output: dict[str, Any]
    ttl_seconds: int | None = Field(default=None, ge=1)
    tokens_saved_estimate: int = Field(default=500, ge=0)
    cost_saved_usd_estimate: float = Field(default=0.002, ge=0.0)
    latency_saved_ms_estimate: float = Field(default=250.0, ge=0.0)


class ModelResultGetRequest(BaseModel):
    """API request payload to look up a cached model result."""

    model_config = ConfigDict(extra="forbid")

    key_inputs: ModelCacheKeyInputs
    is_verification: bool = False
    require_epoch: int | None = Field(default=None, ge=0)
