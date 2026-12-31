"""P7-07 — Cache and incremental intelligence engine.

Provides:
- Canonical version/config-aware cache keys
- Immutable content-addressed artifact cache with integrity verification
- Repository commit/file hash cache (reusing workers.intelligence.incremental_ingestion)
- Deterministic symbol-index and vector embedding reuse caches
- Safe model-result caching with ENVIOR model policy, temperature, secret, and verification guards
- Dependency-aware invalidation across artifacts, symbols, embeddings, and model results
- Cache observability metrics and cold-vs-warm run comparator
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from packages.common_models.cache_intelligence import (
    CachedEmbeddingEntry,
    CachedModelResult,
    CachedSymbolIndexEntry,
    CacheKeyInputs,
    CacheLookupResult,
    CacheLookupStatus,
    CacheNamespace,
    CacheObservabilitySnapshot,
    ColdVsWarmComparisonReport,
    ImmutableArtifactRecord,
    IncrementalRunMetrics,
    InvalidationReport,
    InvalidationRequest,
    ModelCacheKeyInputs,
    ModelCachePolicy,
    NamespaceCacheMetrics,
    SymbolRecord,
)
from workers.intelligence.incremental_ingestion import (
    CachedFileEntry,
    CommitDiff,
    FileHashCache,
    compute_dependency_invalidation,
    extract_file_interface_and_imports,
)
from workers.intelligence.model_routing import (
    ALLOWED_REMOTE_MODELS,
    redact_secrets,
    validate_remote_model,
)

_LOCAL_MODEL_PREFIXES: tuple[str, ...] = (
    "local",
    "ollama",
    "qwen",
    "llama",
    "mistral",
    "codellama",
    "deepseek",
    "phi",
    "gemma",
)

_IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "__pycache__",
        ".pytest_cache",
        ".venv",
        "venv",
        "node_modules",
        ".mypy_cache",
        ".ruff_cache",
    }
)


class ImmutableCacheConflictError(ValueError):
    """Raised when attempting to overwrite an immutable cache key with a different payload."""


class UnsafeModelCacheError(ValueError):
    """Raised when attempting to cache an unsafe or policy-violating model result."""


def canonical_json_bytes(data: Any) -> bytes:
    """Serialize any JSON-compatible value into deterministic canonical UTF-8 bytes."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def sha256_canonical(data: Any) -> str:
    """Compute a deterministic SHA-256 hex digest of a JSON-compatible payload."""
    return hashlib.sha256(canonical_json_bytes(data)).hexdigest()


def sha256_text(text: str) -> str:
    """Compute a deterministic SHA-256 hex digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_canonical_cache_key(inputs: CacheKeyInputs) -> str:
    """Derive a collision-resistant cache key incorporating all version and config inputs."""
    canonical = {
        "namespace": inputs.namespace.value,
        "artifact_type": inputs.artifact_type,
        "subject_id": inputs.subject_id,
        "content_sha256": inputs.content_sha256,
        "commit_sha": inputs.commit_sha,
        "analyzer_version": inputs.analyzer_version,
        "schema_version": inputs.schema_version,
        "toolchain_version": inputs.toolchain_version,
        "config_hash": inputs.config_hash,
        "extra_dimensions": dict(sorted(inputs.extra_dimensions.items())),
    }
    digest = sha256_canonical(canonical)
    return f"{inputs.namespace.value}:{inputs.artifact_type}:{digest}"


def build_model_cache_key(inputs: ModelCacheKeyInputs) -> str:
    """Derive a strict version-pinned cache key for safe model-result caching."""
    canonical = {
        "task_type": inputs.task_type,
        "model_id": inputs.model_id,
        "model_version": inputs.model_version,
        "prompt_template_version": inputs.prompt_template_version,
        "prompt_sha256": inputs.prompt_sha256,
        "context_sha256": inputs.context_sha256,
        "schema_version": inputs.schema_version,
        "tool_policy_version": inputs.tool_policy_version,
        "config_hash": inputs.config_hash,
        "commit_sha": inputs.commit_sha,
        "temperature": round(inputs.temperature, 6),
        "seed": inputs.seed,
        "is_verification": inputs.is_verification,
    }
    digest = sha256_canonical(canonical)
    return f"{CacheNamespace.MODEL_RESULT.value}:{inputs.task_type}:{digest}"


def _is_model_allowed_by_policy(model_id: str) -> bool:
    """Check ENVIOR model policy: Neon Low, Hydrogen Low, or local Ollama models only."""
    normalized = model_id.strip().lower()
    if normalized in ALLOWED_REMOTE_MODELS:
        return True
    if any(normalized.startswith(prefix) for prefix in _LOCAL_MODEL_PREFIXES):
        return True
    try:
        validate_remote_model(model_id)
        return True
    except ValueError:
        return False


class CacheObservabilityTracker:
    """Tracks per-namespace hits, misses, invalidations, stale rejections, and savings."""

    def __init__(self) -> None:
        self._metrics: dict[CacheNamespace, NamespaceCacheMetrics] = {
            ns: NamespaceCacheMetrics(namespace=ns) for ns in CacheNamespace
        }

    def record_hit(
        self,
        namespace: CacheNamespace,
        *,
        time_saved_ms: float = 0.0,
        tokens_saved: int = 0,
        cost_saved_usd: float = 0.0,
    ) -> None:
        m = self._metrics[namespace]
        m.hits += 1
        m.estimated_time_saved_ms = round(m.estimated_time_saved_ms + time_saved_ms, 3)
        m.estimated_tokens_saved += tokens_saved
        m.estimated_cost_saved_usd = round(m.estimated_cost_saved_usd + cost_saved_usd, 6)

    def record_miss(self, namespace: CacheNamespace) -> None:
        self._metrics[namespace].misses += 1

    def record_write(self, namespace: CacheNamespace) -> None:
        self._metrics[namespace].writes += 1

    def record_invalidation(self, namespace: CacheNamespace, count: int = 1) -> None:
        self._metrics[namespace].invalidations += count

    def record_stale_rejection(self, namespace: CacheNamespace) -> None:
        self._metrics[namespace].stale_rejections += 1

    def record_verification_bypass(self, namespace: CacheNamespace) -> None:
        self._metrics[namespace].verification_bypasses += 1

    def record_unsafe_rejection(self, namespace: CacheNamespace) -> None:
        self._metrics[namespace].unsafe_rejections += 1

    def update_inventory(
        self, namespace: CacheNamespace, entry_count: int, total_bytes: int
    ) -> None:
        m = self._metrics[namespace]
        m.entry_count = entry_count
        m.total_bytes = total_bytes

    def snapshot(self, *, current_epoch: int) -> CacheObservabilitySnapshot:
        total_hits = sum(m.hits for m in self._metrics.values())
        total_misses = sum(m.misses for m in self._metrics.values())
        total_lookups = total_hits + total_misses
        overall_hit_rate = round(total_hits / total_lookups, 4) if total_lookups > 0 else 0.0

        ns_dump: dict[str, dict[str, Any]] = {}
        for ns, m in self._metrics.items():
            d = m.model_dump(mode="json")
            d["hit_rate"] = m.hit_rate
            ns_dump[ns.value] = d

        return CacheObservabilitySnapshot(
            current_epoch=current_epoch,
            total_hits=total_hits,
            total_misses=total_misses,
            overall_hit_rate=overall_hit_rate,
            total_invalidations=sum(m.invalidations for m in self._metrics.values()),
            total_stale_rejections=sum(m.stale_rejections for m in self._metrics.values()),
            total_verification_bypasses=sum(
                m.verification_bypasses for m in self._metrics.values()
            ),
            total_estimated_time_saved_ms=round(
                sum(m.estimated_time_saved_ms for m in self._metrics.values()), 3
            ),
            total_estimated_tokens_saved=sum(
                m.estimated_tokens_saved for m in self._metrics.values()
            ),
            total_estimated_cost_saved_usd=round(
                sum(m.estimated_cost_saved_usd for m in self._metrics.values()), 6
            ),
            namespaces=ns_dump,
        )


class ImmutableArtifactCache:
    """Content-addressed, write-once artifact cache with integrity and verification safety."""

    def __init__(self, observability: CacheObservabilityTracker | None = None) -> None:
        self._records: dict[str, ImmutableArtifactRecord] = {}
        self._obs = observability or CacheObservabilityTracker()

    def put(
        self,
        key_inputs: CacheKeyInputs,
        payload: dict[str, Any],
        *,
        dependency_files: list[str] | None = None,
        verification_safe: bool = True,
        invalidation_epoch: int = 0,
    ) -> ImmutableArtifactRecord:
        cache_key = build_canonical_cache_key(key_inputs)
        payload_bytes = canonical_json_bytes(payload)
        payload_sha = hashlib.sha256(payload_bytes).hexdigest()

        existing = self._records.get(cache_key)
        if existing is not None:
            if existing.payload_sha256 != payload_sha:
                raise ImmutableCacheConflictError(
                    f"Immutable artifact conflict for key '{cache_key}': "
                    f"existing digest {existing.payload_sha256[:12]} != new {payload_sha[:12]}"
                )
            return existing

        record = ImmutableArtifactRecord(
            cache_key=cache_key,
            key_inputs=key_inputs,
            payload=json.loads(payload_bytes.decode("utf-8")),
            payload_sha256=payload_sha,
            dependency_files=sorted(set(dependency_files or [])),
            verification_safe=verification_safe,
            invalidation_epoch=invalidation_epoch,
            size_bytes=len(payload_bytes),
        )
        self._records[cache_key] = record
        self._obs.record_write(CacheNamespace.ARTIFACT)
        self._sync_inventory()
        return record

    def get(
        self,
        cache_key: str,
        *,
        for_verification: bool = False,
        min_epoch: int | None = None,
        expected_inputs: CacheKeyInputs | None = None,
        estimated_time_saved_ms: float = 25.0,
    ) -> CacheLookupResult:
        if expected_inputs is not None:
            expected_key = build_canonical_cache_key(expected_inputs)
            if expected_key != cache_key:
                self._obs.record_stale_rejection(CacheNamespace.ARTIFACT)
                self._obs.record_miss(CacheNamespace.ARTIFACT)
                return CacheLookupResult(
                    status=CacheLookupStatus.STALE_REJECTED,
                    cache_key=cache_key,
                    namespace=CacheNamespace.ARTIFACT,
                    hit=False,
                    reason="version_or_config_key_mismatch",
                )

        record = self._records.get(cache_key)
        if record is None:
            self._obs.record_miss(CacheNamespace.ARTIFACT)
            return CacheLookupResult(
                status=CacheLookupStatus.MISS,
                cache_key=cache_key,
                namespace=CacheNamespace.ARTIFACT,
                hit=False,
                reason="not_found",
            )

        recomputed_sha = sha256_canonical(record.payload)
        if recomputed_sha != record.payload_sha256:
            self._records.pop(cache_key, None)
            self._sync_inventory()
            self._obs.record_stale_rejection(CacheNamespace.ARTIFACT)
            self._obs.record_miss(CacheNamespace.ARTIFACT)
            return CacheLookupResult(
                status=CacheLookupStatus.INTEGRITY_FAILED,
                cache_key=cache_key,
                namespace=CacheNamespace.ARTIFACT,
                hit=False,
                reason="payload_integrity_digest_mismatch",
                invalidation_epoch=record.invalidation_epoch,
            )

        if min_epoch is not None and record.invalidation_epoch < min_epoch:
            self._obs.record_stale_rejection(CacheNamespace.ARTIFACT)
            self._obs.record_miss(CacheNamespace.ARTIFACT)
            return CacheLookupResult(
                status=CacheLookupStatus.STALE_REJECTED,
                cache_key=cache_key,
                namespace=CacheNamespace.ARTIFACT,
                hit=False,
                reason=f"stale_epoch:{record.invalidation_epoch}<{min_epoch}",
                invalidation_epoch=record.invalidation_epoch,
            )

        if for_verification and not record.verification_safe:
            self._obs.record_verification_bypass(CacheNamespace.ARTIFACT)
            self._obs.record_miss(CacheNamespace.ARTIFACT)
            return CacheLookupResult(
                status=CacheLookupStatus.VERIFICATION_BYPASSED,
                cache_key=cache_key,
                namespace=CacheNamespace.ARTIFACT,
                hit=False,
                reason="artifact_not_marked_verification_safe",
                invalidation_epoch=record.invalidation_epoch,
            )

        self._obs.record_hit(CacheNamespace.ARTIFACT, time_saved_ms=estimated_time_saved_ms)
        return CacheLookupResult(
            status=CacheLookupStatus.HIT,
            cache_key=cache_key,
            namespace=CacheNamespace.ARTIFACT,
            hit=True,
            reason="cache_hit",
            payload=json.loads(canonical_json_bytes(record.payload).decode("utf-8")),
            invalidation_epoch=record.invalidation_epoch,
        )

    def invalidate_by_files(self, affected_files: set[str]) -> list[str]:
        removed: list[str] = []
        for key, rec in list(self._records.items()):
            if set(rec.dependency_files) & affected_files:
                self._records.pop(key, None)
                removed.append(key)
        if removed:
            self._obs.record_invalidation(CacheNamespace.ARTIFACT, len(removed))
            self._sync_inventory()
        return sorted(removed)

    def count(self) -> int:
        return len(self._records)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        serialized = {k: v.model_dump(mode="json") for k, v in sorted(self._records.items())}
        path.write_text(json.dumps(serialized, indent=2, sort_keys=True), encoding="utf-8")

    def load(self, path: Path) -> int:
        if not path.exists():
            return 0
        raw = json.loads(path.read_text(encoding="utf-8"))
        loaded = 0
        for key, data in raw.items():
            rec = ImmutableArtifactRecord.model_validate(data)
            self._records[key] = rec
            loaded += 1
        self._sync_inventory()
        return loaded

    def _sync_inventory(self) -> None:
        total_bytes = sum(r.size_bytes for r in self._records.values())
        self._obs.update_inventory(CacheNamespace.ARTIFACT, len(self._records), total_bytes)


def extract_symbols_from_source(file_path: Path) -> list[SymbolRecord]:
    """Deterministically extract top-level Python symbols (classes, functions, constants)."""
    if not file_path.exists() or not file_path.is_file() or file_path.suffix != ".py":
        return []
    text = file_path.read_text(encoding="utf-8", errors="ignore")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []

    symbols: list[SymbolRecord] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [a.arg for a in node.args.args]
            kind = "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function"
            symbols.append(
                SymbolRecord(
                    name=node.name,
                    kind=kind,
                    signature=f"{node.name}({','.join(args)})",
                    lineno=node.lineno,
                )
            )
        elif isinstance(node, ast.ClassDef):
            methods = [
                n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            symbols.append(
                SymbolRecord(
                    name=node.name,
                    kind="class",
                    signature=f"class {node.name}({','.join(sorted(methods))})",
                    lineno=node.lineno,
                )
            )
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.isupper():
                    symbols.append(
                        SymbolRecord(
                            name=target.id,
                            kind="constant",
                            signature=f"const {target.id}",
                            lineno=node.lineno,
                        )
                    )
    return symbols


class SymbolIndexCache:
    """Content-addressed symbol-index cache enabling incremental symbol reuse."""

    def __init__(self, observability: CacheObservabilityTracker | None = None) -> None:
        self._entries: dict[str, CachedSymbolIndexEntry] = {}
        self._by_file: dict[str, set[str]] = {}
        self._obs = observability or CacheObservabilityTracker()

    def get_or_extract(
        self,
        *,
        file_path: Path,
        rel_path: str,
        file_sha256: str,
        commit_sha: str,
        parser_version: str = "ast-1.0",
        config_hash: str = "default",
        invalidation_epoch: int = 0,
    ) -> tuple[CachedSymbolIndexEntry, bool]:
        key_inputs = CacheKeyInputs(
            namespace=CacheNamespace.SYMBOL_INDEX,
            artifact_type="python_symbols",
            subject_id=rel_path,
            content_sha256=file_sha256,
            commit_sha=commit_sha,
            analyzer_version=parser_version,
            config_hash=config_hash,
        )
        cache_key = build_canonical_cache_key(key_inputs)
        existing = self._entries.get(cache_key)
        if existing is not None:
            self._obs.record_hit(CacheNamespace.SYMBOL_INDEX, time_saved_ms=8.0)
            return existing, True

        self._obs.record_miss(CacheNamespace.SYMBOL_INDEX)
        interface_sig, imports = extract_file_interface_and_imports(file_path)
        symbols = extract_symbols_from_source(file_path)
        entry = CachedSymbolIndexEntry(
            cache_key=cache_key,
            file_path=rel_path,
            file_sha256=file_sha256,
            commit_sha=commit_sha,
            parser_version=parser_version,
            config_hash=config_hash,
            interface_signature=interface_sig,
            imports=list(imports),
            symbols=symbols,
            invalidation_epoch=invalidation_epoch,
        )
        self._entries[cache_key] = entry
        self._by_file.setdefault(rel_path, set()).add(cache_key)
        self._obs.record_write(CacheNamespace.SYMBOL_INDEX)
        self._sync_inventory()
        return entry, False

    def invalidate_by_files(self, affected_files: set[str]) -> list[str]:
        removed: list[str] = []
        for rel_path in affected_files:
            keys = self._by_file.pop(rel_path, set())
            for key in keys:
                if self._entries.pop(key, None) is not None:
                    removed.append(key)
        if removed:
            self._obs.record_invalidation(CacheNamespace.SYMBOL_INDEX, len(removed))
            self._sync_inventory()
        return sorted(removed)

    def count(self) -> int:
        return len(self._entries)

    def _sync_inventory(self) -> None:
        total_bytes = sum(
            len(canonical_json_bytes(e.model_dump(mode="json"))) for e in self._entries.values()
        )
        self._obs.update_inventory(CacheNamespace.SYMBOL_INDEX, len(self._entries), total_bytes)


def compute_deterministic_embedding(text: str, dimensions: int = 16) -> list[float]:
    """Compute a deterministic, normalized local feature vector for offline embedding reuse."""
    vec = [0.0] * dimensions
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]{1,}", text.lower())
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:2], "big") % dimensions
        sign = 1.0 if (digest[2] % 2 == 0) else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return vec
    return [round(v / norm, 6) for v in vec]


class EmbeddingCache:
    """Content-addressed embedding vector cache with Qdrant-compatible payload metadata."""

    def __init__(
        self,
        observability: CacheObservabilityTracker | None = None,
        embedder: Callable[[str, int], list[float]] | None = None,
    ) -> None:
        self._entries: dict[str, CachedEmbeddingEntry] = {}
        self._by_file: dict[str, set[str]] = {}
        self._obs = observability or CacheObservabilityTracker()
        self._embedder = embedder or compute_deterministic_embedding

    def get_or_compute(
        self,
        *,
        file_path: str,
        chunk_id: str,
        text: str,
        embedding_model: str = "local-hash-embed-v1",
        embedding_model_version: str = "1.0.0",
        dimensions: int = 16,
        config_hash: str = "default",
        commit_sha: str = "unknown",
        invalidation_epoch: int = 0,
    ) -> tuple[CachedEmbeddingEntry, bool]:
        text_sha = sha256_text(text)
        key_inputs = CacheKeyInputs(
            namespace=CacheNamespace.EMBEDDING,
            artifact_type="embedding_vector",
            subject_id=f"{file_path}::{chunk_id}",
            content_sha256=text_sha,
            commit_sha=commit_sha,
            analyzer_version=embedding_model_version,
            config_hash=config_hash,
            extra_dimensions={
                "embedding_model": embedding_model,
                "dimensions": str(dimensions),
            },
        )
        cache_key = build_canonical_cache_key(key_inputs)
        existing = self._entries.get(cache_key)
        if existing is not None:
            self._obs.record_hit(
                CacheNamespace.EMBEDDING,
                time_saved_ms=15.0,
                tokens_saved=max(1, len(text) // 4),
            )
            return existing, True

        self._obs.record_miss(CacheNamespace.EMBEDDING)
        vector = self._embedder(text, dimensions)
        point_id = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:32]
        entry = CachedEmbeddingEntry(
            cache_key=cache_key,
            point_id=point_id,
            file_path=file_path,
            chunk_id=chunk_id,
            text_sha256=text_sha,
            embedding_model=embedding_model,
            embedding_model_version=embedding_model_version,
            config_hash=config_hash,
            dimensions=dimensions,
            vector=vector,
            payload_metadata={
                "file_path": file_path,
                "chunk_id": chunk_id,
                "commit_sha": commit_sha,
                "embedding_model": embedding_model,
            },
            invalidation_epoch=invalidation_epoch,
        )
        self._entries[cache_key] = entry
        self._by_file.setdefault(file_path, set()).add(cache_key)
        self._obs.record_write(CacheNamespace.EMBEDDING)
        self._sync_inventory()
        return entry, False

    def invalidate_by_files(self, affected_files: set[str]) -> list[str]:
        removed: list[str] = []
        for rel_path in affected_files:
            keys = self._by_file.pop(rel_path, set())
            for key in keys:
                if self._entries.pop(key, None) is not None:
                    removed.append(key)
        if removed:
            self._obs.record_invalidation(CacheNamespace.EMBEDDING, len(removed))
            self._sync_inventory()
        return sorted(removed)

    def count(self) -> int:
        return len(self._entries)

    def _sync_inventory(self) -> None:
        total_bytes = sum(
            len(canonical_json_bytes(e.model_dump(mode="json"))) for e in self._entries.values()
        )
        self._obs.update_inventory(CacheNamespace.EMBEDDING, len(self._entries), total_bytes)


class SafeModelResultCache:
    """Safe, version-pinned model-result cache with verification and policy guards."""

    def __init__(
        self,
        policy: ModelCachePolicy | None = None,
        observability: CacheObservabilityTracker | None = None,
    ) -> None:
        self._policy = policy or ModelCachePolicy()
        self._entries: dict[str, CachedModelResult] = {}
        self._obs = observability or CacheObservabilityTracker()

    @property
    def policy(self) -> ModelCachePolicy:
        return self._policy

    def _check_safety(
        self,
        inputs: ModelCacheKeyInputs,
        *,
        raw_prompt: str | None = None,
    ) -> tuple[bool, str]:
        if not _is_model_allowed_by_policy(inputs.model_id):
            return False, f"disallowed_model:{inputs.model_id}"
        if inputs.temperature > self._policy.max_temperature:
            return (
                False,
                f"nondeterministic_temperature:{inputs.temperature}>{self._policy.max_temperature}",
            )
        if inputs.has_side_effects and not self._policy.allow_side_effect_tasks:
            return False, "side_effect_task_not_cacheable"
        if self._policy.reject_secret_bearing_prompts:
            if inputs.contains_secrets:
                return False, "secret_bearing_prompt_not_cacheable"
            if raw_prompt is not None:
                _, has_secret = redact_secrets(raw_prompt)
                if has_secret:
                    return False, "secret_detected_in_prompt"
        return True, "safe"

    def put(
        self,
        inputs: ModelCacheKeyInputs,
        output: dict[str, Any],
        *,
        raw_prompt: str | None = None,
        ttl_seconds: int | None = None,
        invalidation_epoch: int = 0,
        tokens_saved_estimate: int = 500,
        cost_saved_usd_estimate: float = 0.002,
        latency_saved_ms_estimate: float = 250.0,
    ) -> CachedModelResult:
        safe, reason = self._check_safety(inputs, raw_prompt=raw_prompt)
        if not safe:
            self._obs.record_unsafe_rejection(CacheNamespace.MODEL_RESULT)
            raise UnsafeModelCacheError(f"Refusing to cache unsafe model result: {reason}")
        if inputs.is_verification and not self._policy.allow_verification_reuse:
            self._obs.record_verification_bypass(CacheNamespace.MODEL_RESULT)
            raise UnsafeModelCacheError(
                "Refusing to cache verification model result while allow_verification_reuse is False"
            )

        cache_key = build_model_cache_key(inputs)
        now = datetime.now(UTC)
        ttl = ttl_seconds if ttl_seconds is not None else self._policy.default_ttl_seconds
        output_copy = json.loads(canonical_json_bytes(output).decode("utf-8"))
        entry = CachedModelResult(
            cache_key=cache_key,
            key_inputs=inputs,
            output=output_copy,
            output_sha256=sha256_canonical(output_copy),
            tokens_saved_estimate=tokens_saved_estimate,
            cost_saved_usd_estimate=cost_saved_usd_estimate,
            latency_saved_ms_estimate=latency_saved_ms_estimate,
            invalidation_epoch=invalidation_epoch,
            created_at=now,
            expires_at=now + timedelta(seconds=ttl),
        )
        self._entries[cache_key] = entry
        self._obs.record_write(CacheNamespace.MODEL_RESULT)
        self._sync_inventory()
        return entry

    def get(
        self,
        inputs: ModelCacheKeyInputs,
        *,
        for_verification: bool = False,
        min_epoch: int | None = None,
        now: datetime | None = None,
    ) -> CacheLookupResult:
        cache_key = build_model_cache_key(inputs)
        is_verif = for_verification or inputs.is_verification
        if is_verif and not self._policy.allow_verification_reuse:
            self._obs.record_verification_bypass(CacheNamespace.MODEL_RESULT)
            self._obs.record_miss(CacheNamespace.MODEL_RESULT)
            return CacheLookupResult(
                status=CacheLookupStatus.VERIFICATION_BYPASSED,
                cache_key=cache_key,
                namespace=CacheNamespace.MODEL_RESULT,
                hit=False,
                reason="verification_bypasses_model_cache",
            )

        safe, reason = self._check_safety(inputs)
        if not safe:
            self._obs.record_unsafe_rejection(CacheNamespace.MODEL_RESULT)
            self._obs.record_miss(CacheNamespace.MODEL_RESULT)
            return CacheLookupResult(
                status=CacheLookupStatus.UNSAFE_REJECTED,
                cache_key=cache_key,
                namespace=CacheNamespace.MODEL_RESULT,
                hit=False,
                reason=reason,
            )

        entry = self._entries.get(cache_key)
        if entry is None:
            self._obs.record_miss(CacheNamespace.MODEL_RESULT)
            return CacheLookupResult(
                status=CacheLookupStatus.MISS,
                cache_key=cache_key,
                namespace=CacheNamespace.MODEL_RESULT,
                hit=False,
                reason="not_found",
            )

        check_time = now or datetime.now(UTC)
        if check_time >= entry.expires_at:
            self._entries.pop(cache_key, None)
            self._sync_inventory()
            self._obs.record_stale_rejection(CacheNamespace.MODEL_RESULT)
            self._obs.record_miss(CacheNamespace.MODEL_RESULT)
            return CacheLookupResult(
                status=CacheLookupStatus.STALE_REJECTED,
                cache_key=cache_key,
                namespace=CacheNamespace.MODEL_RESULT,
                hit=False,
                reason="ttl_expired",
                invalidation_epoch=entry.invalidation_epoch,
            )

        if min_epoch is not None and entry.invalidation_epoch < min_epoch:
            self._obs.record_stale_rejection(CacheNamespace.MODEL_RESULT)
            self._obs.record_miss(CacheNamespace.MODEL_RESULT)
            return CacheLookupResult(
                status=CacheLookupStatus.STALE_REJECTED,
                cache_key=cache_key,
                namespace=CacheNamespace.MODEL_RESULT,
                hit=False,
                reason=f"stale_epoch:{entry.invalidation_epoch}<{min_epoch}",
                invalidation_epoch=entry.invalidation_epoch,
            )

        if sha256_canonical(entry.output) != entry.output_sha256:
            self._entries.pop(cache_key, None)
            self._sync_inventory()
            self._obs.record_stale_rejection(CacheNamespace.MODEL_RESULT)
            self._obs.record_miss(CacheNamespace.MODEL_RESULT)
            return CacheLookupResult(
                status=CacheLookupStatus.INTEGRITY_FAILED,
                cache_key=cache_key,
                namespace=CacheNamespace.MODEL_RESULT,
                hit=False,
                reason="output_integrity_digest_mismatch",
                invalidation_epoch=entry.invalidation_epoch,
            )

        self._obs.record_hit(
            CacheNamespace.MODEL_RESULT,
            time_saved_ms=entry.latency_saved_ms_estimate,
            tokens_saved=entry.tokens_saved_estimate,
            cost_saved_usd=entry.cost_saved_usd_estimate,
        )
        return CacheLookupResult(
            status=CacheLookupStatus.HIT,
            cache_key=cache_key,
            namespace=CacheNamespace.MODEL_RESULT,
            hit=True,
            reason="cache_hit",
            payload=json.loads(canonical_json_bytes(entry.output).decode("utf-8")),
            invalidation_epoch=entry.invalidation_epoch,
        )

    def invalidate_by_files(self, affected_files: set[str]) -> list[str]:
        removed: list[str] = []
        for key, entry in list(self._entries.items()):
            if set(entry.key_inputs.dependency_files) & affected_files:
                self._entries.pop(key, None)
                removed.append(key)
        if removed:
            self._obs.record_invalidation(CacheNamespace.MODEL_RESULT, len(removed))
            self._sync_inventory()
        return sorted(removed)

    def count(self) -> int:
        return len(self._entries)

    def _sync_inventory(self) -> None:
        total_bytes = sum(
            len(canonical_json_bytes(e.model_dump(mode="json"))) for e in self._entries.values()
        )
        self._obs.update_inventory(CacheNamespace.MODEL_RESULT, len(self._entries), total_bytes)


class IncrementalIntelligenceCacheManager:
    """Unified cache and incremental intelligence orchestrator for ENVIOR.

    Coordinates:
    1. Repository commit/file hash cache (reusing FileHashCache & compute_dependency_invalidation)
    2. Immutable artifact cache
    3. Symbol-index cache
    4. Embedding cache
    5. Safe model-result cache
    6. Dependency-aware invalidation with epoch tracking
    7. Observability and cold-vs-warm benchmarking
    """

    def __init__(
        self,
        *,
        model_cache_policy: ModelCachePolicy | None = None,
        embedder: Callable[[str, int], list[float]] | None = None,
    ) -> None:
        self.observability = CacheObservabilityTracker()
        self.file_hash_cache = FileHashCache()
        self.artifact_cache = ImmutableArtifactCache(self.observability)
        self.symbol_cache = SymbolIndexCache(self.observability)
        self.embedding_cache = EmbeddingCache(self.observability, embedder=embedder)
        self.model_cache = SafeModelResultCache(
            policy=model_cache_policy,
            observability=self.observability,
        )
        self._current_epoch: int = 0
        self._last_commit_sha: str = "initial"

    @property
    def current_epoch(self) -> int:
        return self._current_epoch

    def scan_repository_files(
        self,
        repo_root: Path,
        *,
        commit_sha: str,
        extensions: tuple[str, ...] = (".py", ".md", ".json", ".toml", ".yaml", ".yml"),
    ) -> tuple[CommitDiff, dict[str, CachedFileEntry], set[str]]:
        """Scan a repository against FileHashCache and return delta + interface-changed files."""
        current_files: dict[str, Path] = {}
        for path in sorted(repo_root.rglob("*")):
            if not path.is_file():
                continue
            if any(part in _IGNORED_DIRS for part in path.parts):
                continue
            if path.suffix not in extensions:
                continue
            rel = path.relative_to(repo_root).as_posix()
            current_files[rel] = path

        prev_paths = self.file_hash_cache.paths()
        curr_paths = set(current_files.keys())

        added: list[str] = []
        modified: list[str] = []
        deleted = sorted(prev_paths - curr_paths)
        unchanged: list[str] = []
        interface_changed: set[str] = set()
        entries: dict[str, CachedFileEntry] = {}
        now_iso = datetime.now(UTC).isoformat()

        for rel, file_path in sorted(current_files.items()):
            raw_bytes = file_path.read_bytes()
            file_sha = hashlib.sha256(raw_bytes).hexdigest()
            prev = self.file_hash_cache.get(rel)

            if prev is not None and prev.sha256 == file_sha:
                unchanged.append(rel)
                entries[rel] = prev
                self.observability.record_hit(CacheNamespace.REPO_FILE, time_saved_ms=4.0)
                continue

            self.observability.record_miss(CacheNamespace.REPO_FILE)
            iface_sig, imports = extract_file_interface_and_imports(file_path)
            entry = CachedFileEntry(
                path=rel,
                sha256=file_sha,
                size_bytes=len(raw_bytes),
                commit_sha=commit_sha,
                interface_signature=iface_sig,
                imports=imports,
                updated_at=now_iso,
            )
            self.file_hash_cache.set(entry)
            self.observability.record_write(CacheNamespace.REPO_FILE)
            entries[rel] = entry

            if prev is None:
                added.append(rel)
                interface_changed.add(rel)
            else:
                modified.append(rel)
                if prev.interface_signature != iface_sig:
                    interface_changed.add(rel)

        for rel in deleted:
            self.file_hash_cache.delete(rel)
            interface_changed.add(rel)

        total_bytes = sum(e.size_bytes for e in entries.values())
        self.observability.update_inventory(CacheNamespace.REPO_FILE, len(entries), total_bytes)

        diff = CommitDiff(
            base_commit=self._last_commit_sha,
            head_commit=commit_sha,
            added=tuple(sorted(added)),
            modified=tuple(sorted(modified)),
            deleted=tuple(deleted),
            unchanged=tuple(sorted(unchanged)),
        )
        self._last_commit_sha = commit_sha
        return diff, entries, interface_changed

    def invalidate(self, request: InvalidationRequest) -> InvalidationReport:
        """Invalidate only the dependency neighborhood affected by changed files or epoch bump."""
        prev_epoch = self._current_epoch
        changed_set = set(request.changed_files)
        iface_changed_set = set(request.interface_changed_files)

        # Reuse ENVIOR's P2-05 dependency invalidation graph over FileHashCache
        file_imports: dict[str, tuple[str, ...]] = {}
        for rel_path in self.file_hash_cache.paths():
            cached = self.file_hash_cache.get(rel_path)
            if cached is not None:
                file_imports[rel_path] = cached.imports

        dep_result = compute_dependency_invalidation(
            changed_files=tuple(sorted(changed_set)),
            interface_changed_files=tuple(sorted(iface_changed_set)),
            file_imports=file_imports,
            capabilities={},
        )
        directly_changed = sorted(changed_set | iface_changed_set)
        all_affected = set(directly_changed) | set(dep_result.invalidated_files)
        transitively_affected = sorted(all_affected - set(directly_changed))

        if request.bump_global_epoch or all_affected:
            self._current_epoch += 1

        inv_artifacts = self.artifact_cache.invalidate_by_files(all_affected)
        inv_symbols = self.symbol_cache.invalidate_by_files(all_affected)
        inv_embeddings = self.embedding_cache.invalidate_by_files(all_affected)
        inv_models = self.model_cache.invalidate_by_files(all_affected)

        preserved = (
            self.artifact_cache.count()
            + self.symbol_cache.count()
            + self.embedding_cache.count()
            + self.model_cache.count()
        )
        return InvalidationReport(
            reason=request.reason,
            previous_epoch=prev_epoch,
            new_epoch=self._current_epoch,
            directly_changed_files=directly_changed,
            transitively_affected_files=transitively_affected,
            invalidated_artifact_keys=inv_artifacts,
            invalidated_symbol_keys=inv_symbols,
            invalidated_embedding_keys=inv_embeddings,
            invalidated_model_keys=inv_models,
            preserved_entry_count=preserved,
        )

    def get_observability_snapshot(self) -> CacheObservabilitySnapshot:
        """Return live observability metrics across all cache namespaces."""
        return self.observability.snapshot(current_epoch=self._current_epoch)

    def run_incremental_analysis(
        self,
        repo_root: Path,
        *,
        run_label: str = "run",
        commit_sha: str = "HEAD",
        analyzer_version: str = "1.0.0",
        config_hash: str = "default",
        model_id: str = "gemini-hydrogen-low",
        model_version: str = "2026.12",
        is_verification: bool = False,
        simulate_analysis_delay_ms: float = 0.0,
    ) -> IncrementalRunMetrics:
        """Execute repository analysis leveraging all cache layers and dependency invalidation."""
        start = time.perf_counter()
        diff, file_entries, iface_changed = self.scan_repository_files(
            repo_root,
            commit_sha=commit_sha,
        )

        if diff.changed_files:
            self.invalidate(
                InvalidationRequest(
                    changed_files=list(diff.changed_files),
                    interface_changed_files=sorted(iface_changed),
                    reason=f"incremental_commit:{commit_sha}",
                )
            )

        symbols_recomputed = 0
        symbols_reused = 0
        embeddings_recomputed = 0
        embeddings_reused = 0
        model_calls_executed = 0
        model_calls_reused = 0
        verification_bypassed = False

        compiled_summary: dict[str, Any] = {}

        for rel_path, f_entry in sorted(file_entries.items()):
            abs_path = repo_root / rel_path
            sym_entry, sym_hit = self.symbol_cache.get_or_extract(
                file_path=abs_path,
                rel_path=rel_path,
                file_sha256=f_entry.sha256,
                commit_sha=f_entry.commit_sha,
                parser_version=analyzer_version,
                config_hash=config_hash,
                invalidation_epoch=self._current_epoch,
            )
            if sym_hit:
                symbols_reused += 1
            else:
                symbols_recomputed += 1
                if simulate_analysis_delay_ms > 0:
                    time.sleep(simulate_analysis_delay_ms / 1000.0)

            text = abs_path.read_text(encoding="utf-8", errors="ignore")
            emb_entry, emb_hit = self.embedding_cache.get_or_compute(
                file_path=rel_path,
                chunk_id="full_file",
                text=text,
                config_hash=config_hash,
                commit_sha=f_entry.commit_sha,
                invalidation_epoch=self._current_epoch,
            )
            if emb_hit:
                embeddings_reused += 1
            else:
                embeddings_recomputed += 1
                if simulate_analysis_delay_ms > 0:
                    time.sleep(simulate_analysis_delay_ms / 1000.0)

            art_key_inputs = CacheKeyInputs(
                namespace=CacheNamespace.ARTIFACT,
                artifact_type="file_analysis_summary",
                subject_id=rel_path,
                content_sha256=f_entry.sha256,
                commit_sha=f_entry.commit_sha,
                analyzer_version=analyzer_version,
                config_hash=config_hash,
            )
            art_key = build_canonical_cache_key(art_key_inputs)
            art_lookup = self.artifact_cache.get(
                art_key,
                for_verification=is_verification,
                min_epoch=self._current_epoch if is_verification else None,
                expected_inputs=art_key_inputs,
            )
            if art_lookup.hit and art_lookup.payload is not None:
                file_summary = art_lookup.payload
            else:
                file_summary = {
                    "file": rel_path,
                    "sha256": f_entry.sha256,
                    "symbol_names": [s.name for s in sym_entry.symbols],
                    "imports": list(sym_entry.imports),
                    "embedding_point_id": emb_entry.point_id,
                }
                self.artifact_cache.put(
                    art_key_inputs,
                    file_summary,
                    dependency_files=[rel_path],
                    verification_safe=True,
                    invalidation_epoch=self._current_epoch,
                )

            compiled_summary[rel_path] = file_summary

        # Safe model-result synthesis over the repository summary
        context_sha = sha256_canonical(compiled_summary)
        prompt_text = f"Summarize architecture for {len(compiled_summary)} files."
        model_inputs = ModelCacheKeyInputs(
            task_type="repo_architecture_summary",
            model_id=model_id,
            model_version=model_version,
            prompt_template_version="v1",
            prompt_sha256=sha256_text(prompt_text),
            context_sha256=context_sha,
            config_hash=config_hash,
            commit_sha=commit_sha,
            temperature=0.0,
            seed=0,
            is_verification=is_verification,
            dependency_files=sorted(file_entries.keys()),
        )
        model_lookup = self.model_cache.get(
            model_inputs,
            for_verification=is_verification,
            min_epoch=self._current_epoch,
        )
        if model_lookup.hit and model_lookup.payload is not None:
            model_calls_reused += 1
            synthesis = model_lookup.payload
        else:
            if model_lookup.status == CacheLookupStatus.VERIFICATION_BYPASSED:
                verification_bypassed = True
            model_calls_executed += 1
            if simulate_analysis_delay_ms > 0:
                time.sleep((simulate_analysis_delay_ms * 2.0) / 1000.0)
            synthesis = {
                "file_count": len(compiled_summary),
                "total_symbols": sum(len(v["symbol_names"]) for v in compiled_summary.values()),
                "summary_digest": context_sha[:16],
            }
            if not is_verification or self.model_cache.policy.allow_verification_reuse:
                self.model_cache.put(
                    model_inputs,
                    synthesis,
                    raw_prompt=prompt_text,
                    invalidation_epoch=self._current_epoch,
                )

        duration_ms = round((time.perf_counter() - start) * 1000.0, 3)
        output_digest = sha256_canonical({"files": compiled_summary, "synthesis": synthesis})

        return IncrementalRunMetrics(
            run_label=run_label,
            commit_sha=commit_sha,
            total_files=len(file_entries),
            files_reanalyzed=len(diff.added) + len(diff.modified),
            files_reused_from_cache=len(diff.unchanged),
            symbols_recomputed=symbols_recomputed,
            symbols_reused=symbols_reused,
            embeddings_recomputed=embeddings_recomputed,
            embeddings_reused=embeddings_reused,
            model_calls_executed=model_calls_executed,
            model_calls_reused=model_calls_reused,
            duration_ms=duration_ms,
            output_digest=output_digest,
            verification_cache_bypassed=verification_bypassed,
        )


def compare_cold_and_warm_runs(
    repo_root: Path,
    *,
    commit_sha: str = "commit-v1",
    analyzer_version: str = "1.0.0",
    config_hash: str = "default",
    simulate_analysis_delay_ms: float = 2.0,
    incremental_edit_file: str | None = None,
    incremental_edit_content: str | None = None,
) -> ColdVsWarmComparisonReport:
    """Compare a cold cache run against a warm cache run (and optional incremental edit run)."""
    manager = IncrementalIntelligenceCacheManager()

    cold_run = manager.run_incremental_analysis(
        repo_root,
        run_label="cold",
        commit_sha=commit_sha,
        analyzer_version=analyzer_version,
        config_hash=config_hash,
        simulate_analysis_delay_ms=simulate_analysis_delay_ms,
    )
    warm_run = manager.run_incremental_analysis(
        repo_root,
        run_label="warm",
        commit_sha=commit_sha,
        analyzer_version=analyzer_version,
        config_hash=config_hash,
        simulate_analysis_delay_ms=simulate_analysis_delay_ms,
    )

    inc_run: IncrementalRunMetrics | None = None
    if incremental_edit_file is not None and incremental_edit_content is not None:
        target = repo_root / incremental_edit_file
        target.write_text(incremental_edit_content, encoding="utf-8")
        inc_run = manager.run_incremental_analysis(
            repo_root,
            run_label="incremental_edit",
            commit_sha=f"{commit_sha}-inc",
            analyzer_version=analyzer_version,
            config_hash=config_hash,
            simulate_analysis_delay_ms=simulate_analysis_delay_ms,
        )

    speedup = round(cold_run.duration_ms / max(warm_run.duration_ms, 0.001), 3)
    total_files = max(warm_run.total_files, 1)
    total_syms = max(warm_run.symbols_reused + warm_run.symbols_recomputed, 1)
    total_embs = max(warm_run.embeddings_reused + warm_run.embeddings_recomputed, 1)
    total_models = max(warm_run.model_calls_reused + warm_run.model_calls_executed, 1)

    return ColdVsWarmComparisonReport(
        cold_run=cold_run,
        warm_run=warm_run,
        incremental_edit_run=inc_run,
        outputs_identical_cold_vs_warm=(cold_run.output_digest == warm_run.output_digest),
        speedup_ratio=speedup,
        files_reuse_rate_warm=round(warm_run.files_reused_from_cache / total_files, 4),
        symbols_reuse_rate_warm=round(warm_run.symbols_reused / total_syms, 4),
        embeddings_reuse_rate_warm=round(warm_run.embeddings_reused / total_embs, 4),
        model_reuse_rate_warm=round(warm_run.model_calls_reused / total_models, 4),
        observability=manager.get_observability_snapshot(),
    )
