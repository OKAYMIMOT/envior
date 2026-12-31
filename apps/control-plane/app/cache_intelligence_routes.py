"""FastAPI Control Plane API routes for P7-07 Cache and Incremental Intelligence."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.cache_intelligence import (
    L3_VERIFIED_CAPABILITIES,
    ArtifactPutRequest,
    InvalidationRequest,
    ModelResultGetRequest,
    ModelResultPutRequest,
)
from workers.intelligence.cache_intelligence import (
    ImmutableCacheConflictError,
    IncrementalIntelligenceCacheManager,
    UnsafeModelCacheError,
    compare_cold_and_warm_runs,
)

router = APIRouter(
    prefix="/api/v1/cache/intelligence",
    tags=["cache-incremental-intelligence"],
)

_MANAGER = IncrementalIntelligenceCacheManager()


def get_cache_manager() -> IncrementalIntelligenceCacheManager:
    """Return the active in-process IncrementalIntelligenceCacheManager."""
    return _MANAGER


def reset_cache_manager(instance: IncrementalIntelligenceCacheManager | None = None) -> None:
    """Reset the in-process IncrementalIntelligenceCacheManager (used in tests)."""
    global _MANAGER
    _MANAGER = instance or IncrementalIntelligenceCacheManager()


class ColdVsWarmBenchmarkRequest(BaseModel):
    """Request payload for running a synthetic cold-vs-warm incremental cache comparison."""

    model_config = ConfigDict(extra="forbid")

    files: dict[str, str] = Field(
        default_factory=lambda: {
            "core.py": "def compute(x: int) -> int:\n    return x * 2\n",
            "service.py": "from core import compute\n\ndef run(v: int) -> int:\n    return compute(v) + 1\n",
            "utils.py": "VERSION = '1.0'\n\ndef slug(s: str) -> str:\n    return s.strip().lower()\n",
        }
    )
    commit_sha: str = Field(default="commit-v1")
    analyzer_version: str = Field(default="1.0.0")
    config_hash: str = Field(default="default")
    simulate_analysis_delay_ms: float = Field(default=1.0, ge=0.0, le=50.0)


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P7-07."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/metrics")
def get_cache_metrics() -> dict[str, Any]:
    """Return live cache observability metrics across all namespaces."""
    return get_cache_manager().get_observability_snapshot().model_dump(mode="json")


@router.post("/artifacts", status_code=status.HTTP_201_CREATED)
def put_immutable_artifact(payload: ArtifactPutRequest) -> dict[str, Any]:
    """Store an immutable content-addressed artifact."""
    mgr = get_cache_manager()
    try:
        record = mgr.artifact_cache.put(
            payload.key_inputs,
            payload.payload,
            dependency_files=payload.dependency_files,
            verification_safe=payload.verification_safe,
            invalidation_epoch=mgr.current_epoch,
        )
    except ImmutableCacheConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "immutable_artifact_conflict", "message": str(exc)},
        ) from exc
    return record.model_dump(mode="json")


@router.get("/artifacts/{cache_key}")
def get_immutable_artifact(
    cache_key: str,
    for_verification: bool = Query(default=False),
    min_epoch: int | None = Query(default=None, ge=0),
) -> dict[str, Any]:
    """Retrieve an immutable artifact with optional verification and epoch safety checks."""
    mgr = get_cache_manager()
    effective_min_epoch = (
        mgr.current_epoch if (for_verification and min_epoch is None) else min_epoch
    )
    result = mgr.artifact_cache.get(
        cache_key,
        for_verification=for_verification,
        min_epoch=effective_min_epoch,
    )
    return result.model_dump(mode="json")


@router.post("/model-results/put", status_code=status.HTTP_201_CREATED)
def put_model_result(payload: ModelResultPutRequest) -> dict[str, Any]:
    """Store a safe, version-pinned model result."""
    mgr = get_cache_manager()
    try:
        entry = mgr.model_cache.put(
            payload.key_inputs,
            payload.output,
            ttl_seconds=payload.ttl_seconds,
            invalidation_epoch=mgr.current_epoch,
            tokens_saved_estimate=payload.tokens_saved_estimate,
            cost_saved_usd_estimate=payload.cost_saved_usd_estimate,
            latency_saved_ms_estimate=payload.latency_saved_ms_estimate,
        )
    except UnsafeModelCacheError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error_code": "unsafe_model_cache_entry", "message": str(exc)},
        ) from exc
    return entry.model_dump(mode="json")


@router.post("/model-results/get", status_code=status.HTTP_200_OK)
def get_model_result(payload: ModelResultGetRequest) -> dict[str, Any]:
    """Look up a cached model result with verification and staleness guards."""
    mgr = get_cache_manager()
    min_epoch = payload.require_epoch if payload.require_epoch is not None else mgr.current_epoch
    result = mgr.model_cache.get(
        payload.key_inputs,
        for_verification=payload.is_verification,
        min_epoch=min_epoch,
    )
    return result.model_dump(mode="json")


@router.post("/invalidate", status_code=status.HTTP_200_OK)
def invalidate_cache(payload: InvalidationRequest) -> dict[str, Any]:
    """Run dependency-aware invalidation over affected files and increment epoch."""
    report = get_cache_manager().invalidate(payload)
    return report.model_dump(mode="json")


@router.post("/benchmark/cold-vs-warm", status_code=status.HTTP_200_OK)
def run_cold_vs_warm_benchmark(payload: ColdVsWarmBenchmarkRequest | None = None) -> dict[str, Any]:
    """Run a self-contained cold vs warm incremental intelligence benchmark."""
    req = payload or ColdVsWarmBenchmarkRequest()
    with tempfile.TemporaryDirectory(prefix="envior_p7_07_") as tmpdir:
        root = Path(tmpdir)
        for rel_path, content in req.files.items():
            safe_rel = Path(rel_path)
            if safe_rel.is_absolute() or ".." in safe_rel.parts:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "error_code": "invalid_relative_path",
                        "message": f"Invalid path: {rel_path}",
                    },
                )
            target = root / safe_rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

        report = compare_cold_and_warm_runs(
            root,
            commit_sha=req.commit_sha,
            analyzer_version=req.analyzer_version,
            config_hash=req.config_hash,
            simulate_analysis_delay_ms=req.simulate_analysis_delay_ms,
        )
    return report.model_dump(mode="json")
