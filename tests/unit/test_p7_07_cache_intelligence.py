"""Unit and Control Plane API tests for P7-07 — Cache and incremental intelligence."""

from __future__ import annotations

import importlib.util
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.cache_intelligence import (
    L3_VERIFIED_CAPABILITIES,
    CacheKeyInputs,
    CacheLookupStatus,
    CacheNamespace,
    InvalidationRequest,
    ModelCacheKeyInputs,
    ModelCachePolicy,
)
from workers.intelligence.cache_intelligence import (
    ImmutableArtifactCache,
    ImmutableCacheConflictError,
    IncrementalIntelligenceCacheManager,
    SafeModelResultCache,
    UnsafeModelCacheError,
    build_canonical_cache_key,
    build_model_cache_key,
    compare_cold_and_warm_runs,
    sha256_text,
)


def _load_routes_module() -> Any:
    routes_path = (
        Path(__file__).resolve().parents[2]
        / "apps"
        / "control-plane"
        / "app"
        / "cache_intelligence_routes.py"
    )
    spec = importlib.util.spec_from_file_location("cache_intelligence_routes", routes_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_sample_repo(root: Path) -> None:
    (root / "core.py").write_text(
        "FACTOR = 2\n\ndef multiply(x: int) -> int:\n    return x * FACTOR\n",
        encoding="utf-8",
    )
    (root / "service.py").write_text(
        "from core import multiply\n\ndef compute_total(a: int, b: int) -> int:\n    return multiply(a) + b\n",
        encoding="utf-8",
    )
    (root / "unrelated.py").write_text(
        "class Formatter:\n    def slugify(self, text: str) -> str:\n        return text.strip().lower()\n",
        encoding="utf-8",
    )


def test_cache_keys_include_all_version_and_config_inputs() -> None:
    base = CacheKeyInputs(
        namespace=CacheNamespace.ARTIFACT,
        artifact_type="ast_graph",
        subject_id="core.py",
        content_sha256="a" * 16,
        commit_sha="commit-1",
        analyzer_version="1.0.0",
        schema_version="1.0.0",
        toolchain_version="3.12.0",
        config_hash="cfg-alpha",
        extra_dimensions={"profile": "strict"},
    )
    base_key = build_canonical_cache_key(base)
    assert base_key == build_canonical_cache_key(base.model_copy())

    mutations = [
        {"artifact_type": "symbol_graph"},
        {"subject_id": "service.py"},
        {"content_sha256": "b" * 16},
        {"commit_sha": "commit-2"},
        {"analyzer_version": "1.1.0"},
        {"schema_version": "2.0.0"},
        {"toolchain_version": "3.13.0"},
        {"config_hash": "cfg-beta"},
        {"extra_dimensions": {"profile": "relaxed"}},
    ]
    for patch in mutations:
        mutated_key = build_canonical_cache_key(base.model_copy(update=patch))
        assert mutated_key != base_key, f"Key did not change for mutation {patch}"


def test_immutable_artifact_cache_write_once_integrity_and_persistence(tmp_path: Path) -> None:
    cache = ImmutableArtifactCache()
    key_inputs = CacheKeyInputs(
        namespace=CacheNamespace.ARTIFACT,
        artifact_type="dna_summary",
        subject_id="core.py",
        content_sha256=sha256_text("v1"),
        commit_sha="abc123",
    )
    rec1 = cache.put(key_inputs, {"symbols": ["multiply"]}, dependency_files=["core.py"])
    # Idempotent same payload succeeds
    rec2 = cache.put(key_inputs, {"symbols": ["multiply"]}, dependency_files=["core.py"])
    assert rec1.cache_key == rec2.cache_key

    # Conflicting payload for the same immutable key raises
    with pytest.raises(ImmutableCacheConflictError):
        cache.put(key_inputs, {"symbols": ["multiply", "hacked"]}, dependency_files=["core.py"])

    # Persistence round-trip
    store_path = tmp_path / "artifacts.json"
    cache.save(store_path)
    reloaded = ImmutableArtifactCache()
    assert reloaded.load(store_path) == 1
    hit = reloaded.get(rec1.cache_key)
    assert hit.hit is True
    assert hit.payload == {"symbols": ["multiply"]}

    # Tampered payload fails integrity check and is evicted
    reloaded._records[rec1.cache_key].payload["symbols"].append("tampered")
    tampered = reloaded.get(rec1.cache_key)
    assert tampered.hit is False
    assert tampered.status == CacheLookupStatus.INTEGRITY_FAILED


def test_stale_artifact_and_unsafe_artifact_cannot_silently_affect_verification() -> None:
    cache = ImmutableArtifactCache()
    unsafe_inputs = CacheKeyInputs(
        namespace=CacheNamespace.ARTIFACT,
        artifact_type="quick_scan",
        subject_id="core.py",
        content_sha256=sha256_text("v1"),
    )
    unsafe_rec = cache.put(
        unsafe_inputs, {"ok": True}, verification_safe=False, invalidation_epoch=1
    )

    # Normal lookup hits, verification lookup bypasses
    assert cache.get(unsafe_rec.cache_key, for_verification=False).hit is True
    verif_bypass = cache.get(unsafe_rec.cache_key, for_verification=True)
    assert verif_bypass.hit is False
    assert verif_bypass.status == CacheLookupStatus.VERIFICATION_BYPASSED

    # Stale epoch rejected for verification
    safe_inputs = unsafe_inputs.model_copy(update={"artifact_type": "verified_scan"})
    safe_rec = cache.put(safe_inputs, {"ok": True}, verification_safe=True, invalidation_epoch=1)
    stale_res = cache.get(safe_rec.cache_key, for_verification=True, min_epoch=2)
    assert stale_res.hit is False
    assert stale_res.status == CacheLookupStatus.STALE_REJECTED

    # Mismatched expected config/version inputs rejected
    different_cfg = safe_inputs.model_copy(update={"config_hash": "new-config"})
    mismatch = cache.get(safe_rec.cache_key, for_verification=True, expected_inputs=different_cfg)
    assert mismatch.hit is False
    assert mismatch.status == CacheLookupStatus.STALE_REJECTED


def test_safe_model_result_cache_policy_verification_and_ttl() -> None:
    cache = SafeModelResultCache(
        policy=ModelCachePolicy(max_temperature=0.0, default_ttl_seconds=60)
    )
    base_inputs = ModelCacheKeyInputs(
        task_type="code_summary",
        model_id="gemini-hydrogen-low",
        model_version="2026.12",
        prompt_template_version="v1",
        prompt_sha256=sha256_text("summarize"),
        context_sha256=sha256_text("context-1"),
        temperature=0.0,
        seed=0,
        dependency_files=["core.py"],
    )

    # Key changes when model_version or prompt_template_version changes
    assert build_model_cache_key(base_inputs) != build_model_cache_key(
        base_inputs.model_copy(update={"model_version": "2027.01"})
    )
    assert build_model_cache_key(base_inputs) != build_model_cache_key(
        base_inputs.model_copy(update={"prompt_template_version": "v2"})
    )

    # Disallowed remote model rejected
    with pytest.raises(UnsafeModelCacheError, match="disallowed_model"):
        cache.put(base_inputs.model_copy(update={"model_id": "gpt-4o"}), {"summary": "x"})

    # Non-deterministic temperature rejected
    with pytest.raises(UnsafeModelCacheError, match="nondeterministic_temperature"):
        cache.put(base_inputs.model_copy(update={"temperature": 0.7}), {"summary": "x"})

    # Secret-bearing prompt rejected
    with pytest.raises(UnsafeModelCacheError, match="secret"):
        cache.put(base_inputs, {"summary": "x"}, raw_prompt="Use api_key=sk-1234567890abcdef")

    # Side-effect task rejected
    with pytest.raises(UnsafeModelCacheError, match="side_effect"):
        cache.put(base_inputs.model_copy(update={"has_side_effects": True}), {"summary": "x"})

    # Valid entry hits for normal run
    entry = cache.put(base_inputs, {"summary": "clean"}, invalidation_epoch=1)
    hit = cache.get(base_inputs, min_epoch=1)
    assert hit.hit is True
    assert hit.payload == {"summary": "clean"}

    # Verification run bypasses model cache by default
    verif = cache.get(base_inputs, for_verification=True, min_epoch=1)
    assert verif.hit is False
    assert verif.status == CacheLookupStatus.VERIFICATION_BYPASSED

    # Stale epoch rejected
    stale_epoch = cache.get(base_inputs, min_epoch=2)
    assert stale_epoch.hit is False
    assert stale_epoch.status == CacheLookupStatus.STALE_REJECTED

    # Expired TTL rejected
    future = entry.expires_at + timedelta(seconds=5)
    expired = cache.get(base_inputs, now=future)
    assert expired.hit is False
    assert expired.status == CacheLookupStatus.STALE_REJECTED


def test_dependency_aware_invalidation_preserves_unrelated_entries(tmp_path: Path) -> None:
    _make_sample_repo(tmp_path)
    mgr = IncrementalIntelligenceCacheManager()

    # Initial cold analysis populates file, symbol, embedding, artifact, and model caches
    cold = mgr.run_incremental_analysis(tmp_path, run_label="cold", commit_sha="c1")
    assert cold.total_files == 3
    assert cold.files_reanalyzed == 3
    assert cold.symbols_recomputed == 3
    assert cold.embeddings_recomputed == 3

    # Interface-breaking change in core.py should invalidate core.py AND its dependent service.py,
    # while preserving unrelated.py in symbol/embedding/artifact caches!
    report = mgr.invalidate(
        InvalidationRequest(
            changed_files=["core.py"],
            interface_changed_files=["core.py"],
            reason="signature_change_in_core",
        )
    )
    assert report.new_epoch == report.previous_epoch + 1
    assert "core.py" in report.directly_changed_files
    assert "service.py" in report.transitively_affected_files
    assert "unrelated.py" not in report.transitively_affected_files
    assert len(report.invalidated_symbol_keys) == 2
    assert len(report.invalidated_embedding_keys) == 2
    assert len(report.invalidated_artifact_keys) == 2
    # unrelated.py stays preserved across symbol + embedding + artifact (3 entries)
    assert report.preserved_entry_count >= 3


def test_cold_vs_warm_and_incremental_edit_comparison(tmp_path: Path) -> None:
    _make_sample_repo(tmp_path)
    report = compare_cold_and_warm_runs(
        tmp_path,
        commit_sha="c100",
        simulate_analysis_delay_ms=2.0,
        incremental_edit_file="unrelated.py",
        incremental_edit_content=(
            "class Formatter:\n"
            "    def slugify(self, text: str) -> str:\n"
            "        return text.strip().lower().replace(' ', '-')\n"
        ),
    )

    assert report.outputs_identical_cold_vs_warm is True
    assert report.cold_run.files_reanalyzed == 3
    assert report.cold_run.files_reused_from_cache == 0
    assert report.cold_run.model_calls_executed == 1

    assert report.warm_run.files_reanalyzed == 0
    assert report.warm_run.files_reused_from_cache == 3
    assert report.warm_run.symbols_reused == 3
    assert report.warm_run.embeddings_reused == 3
    assert report.warm_run.model_calls_reused == 1
    assert report.files_reuse_rate_warm == 1.0
    assert report.symbols_reuse_rate_warm == 1.0
    assert report.embeddings_reuse_rate_warm == 1.0
    assert report.model_reuse_rate_warm == 1.0
    assert report.speedup_ratio > 1.0

    # Incremental edit of unrelated.py only reanalyzes 1 file and reuses the other 2
    assert report.incremental_edit_run is not None
    assert report.incremental_edit_run.files_reanalyzed == 1
    assert report.incremental_edit_run.files_reused_from_cache == 2
    assert report.incremental_edit_run.symbols_recomputed == 1
    assert report.incremental_edit_run.symbols_reused == 2
    assert report.incremental_edit_run.embeddings_recomputed == 1
    assert report.incremental_edit_run.embeddings_reused == 2

    # Observability snapshot captures hits and savings
    assert report.observability.total_hits > 0
    assert report.observability.total_estimated_time_saved_ms > 0.0
    assert report.observability.total_estimated_tokens_saved > 0


def test_verification_run_bypasses_model_cache_even_when_warm(tmp_path: Path) -> None:
    _make_sample_repo(tmp_path)
    mgr = IncrementalIntelligenceCacheManager()
    cold = mgr.run_incremental_analysis(tmp_path, run_label="cold", commit_sha="v1")
    verif = mgr.run_incremental_analysis(
        tmp_path,
        run_label="verification",
        commit_sha="v1",
        is_verification=True,
    )
    assert verif.verification_cache_bypassed is True
    assert verif.model_calls_executed == 1
    assert verif.model_calls_reused == 0
    assert verif.output_digest == cold.output_digest


def test_control_plane_cache_intelligence_routes() -> None:
    routes_mod = _load_routes_module()
    routes_mod.reset_cache_manager()

    app = FastAPI()
    app.include_router(routes_mod.router)
    client = TestClient(app)

    # L3 capabilities endpoint
    l3_resp = client.get("/api/v1/cache/intelligence/capabilities/l3")
    assert l3_resp.status_code == 200
    assert set(l3_resp.json().keys()) == set(L3_VERIFIED_CAPABILITIES.keys())

    # Put + Get immutable artifact + 409 conflict
    art_payload = {
        "key_inputs": {
            "namespace": "artifact",
            "artifact_type": "graph",
            "subject_id": "core.py",
            "content_sha256": sha256_text("core"),
            "commit_sha": "c1",
            "analyzer_version": "1.0.0",
            "config_hash": "cfg1",
        },
        "payload": {"nodes": 3},
        "dependency_files": ["core.py"],
        "verification_safe": True,
    }
    put_resp = client.post("/api/v1/cache/intelligence/artifacts", json=art_payload)
    assert put_resp.status_code == 201
    cache_key = put_resp.json()["cache_key"]

    conflict_payload = {**art_payload, "payload": {"nodes": 99}}
    conflict_resp = client.post("/api/v1/cache/intelligence/artifacts", json=conflict_payload)
    assert conflict_resp.status_code == 409

    get_resp = client.get(f"/api/v1/cache/intelligence/artifacts/{cache_key}")
    assert get_resp.status_code == 200
    assert get_resp.json()["hit"] is True

    # Safe model result put/get + unsafe 422
    model_inputs = {
        "task_type": "summary",
        "model_id": "gemini-neon-low",
        "model_version": "2026.12",
        "prompt_template_version": "v1",
        "prompt_sha256": sha256_text("p1"),
        "context_sha256": sha256_text("c1"),
        "temperature": 0.0,
        "seed": 0,
        "dependency_files": ["core.py"],
    }
    m_put = client.post(
        "/api/v1/cache/intelligence/model-results/put",
        json={"key_inputs": model_inputs, "output": {"plan": "ok"}},
    )
    assert m_put.status_code == 201

    m_get = client.post(
        "/api/v1/cache/intelligence/model-results/get",
        json={"key_inputs": model_inputs, "is_verification": False},
    )
    assert m_get.status_code == 200
    assert m_get.json()["hit"] is True

    m_verif = client.post(
        "/api/v1/cache/intelligence/model-results/get",
        json={"key_inputs": model_inputs, "is_verification": True},
    )
    assert m_verif.status_code == 200
    assert m_verif.json()["hit"] is False
    assert m_verif.json()["status"] == "verification_bypassed"

    unsafe_put = client.post(
        "/api/v1/cache/intelligence/model-results/put",
        json={
            "key_inputs": {**model_inputs, "temperature": 0.9},
            "output": {"plan": "random"},
        },
    )
    assert unsafe_put.status_code == 422

    # Invalidate core.py and verify artifact & model result are evicted
    inv_resp = client.post(
        "/api/v1/cache/intelligence/invalidate",
        json={"changed_files": ["core.py"], "reason": "file_edit"},
    )
    assert inv_resp.status_code == 200
    assert cache_key in inv_resp.json()["invalidated_artifact_keys"]
    assert len(inv_resp.json()["invalidated_model_keys"]) == 1

    # Metrics endpoint
    metrics_resp = client.get("/api/v1/cache/intelligence/metrics")
    assert metrics_resp.status_code == 200
    assert metrics_resp.json()["total_hits"] >= 2
    assert metrics_resp.json()["total_verification_bypasses"] >= 1

    # Cold vs warm benchmark endpoint
    bench_resp = client.post("/api/v1/cache/intelligence/benchmark/cold-vs-warm", json={})
    assert bench_resp.status_code == 200
    bench = bench_resp.json()
    assert bench["outputs_identical_cold_vs_warm"] is True
    assert bench["files_reuse_rate_warm"] == 1.0
    assert bench["symbols_reuse_rate_warm"] == 1.0
    assert bench["embeddings_reuse_rate_warm"] == 1.0
    assert bench["model_reuse_rate_warm"] == 1.0
