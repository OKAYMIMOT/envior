"""Unit and API tests for PR IA-05 — Qwen Model Registry and Capability Profiles."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.qwen_model_registry import (
    L3_VERIFIED_CAPABILITIES,
    BenchmarkRecord,
    CapabilitySupport,
    CapabilityVerificationStatus,
    HardwareCompatibility,
    HardwareProfile,
    MemoryEstimate,
    QwenModelProfile,
    RuntimeAvailabilityStatus,
)
from workers.intelligence.model_registry import build_default_model_registry
from workers.intelligence.qwen_model_registry import (
    DEFAULT_HARDWARE_PROFILE,
    QwenModelRegistry,
    build_default_qwen_registry,
)


def _sample_profile(
    *,
    model_id: str = "qwen3:8b",
    profile_version: str = "1.0.0",
    qwen_family: str = "qwen3",
    qwen_version: str = "3.0",
    parameter_size_b: float = 8.0,
    quantization: str = "Q4_K_M",
    context_capacity: int = 32_768,
    tool_advertised: bool = True,
    structured_advertised: bool = True,
) -> QwenModelProfile:
    return QwenModelProfile(
        model_id=model_id,
        profile_version=profile_version,
        qwen_family=qwen_family,
        qwen_version=qwen_version,
        parameter_size_b=parameter_size_b,
        quantization=quantization,
        context_capacity=context_capacity,
        tier="tier1_small",
        task_capabilities=["classification", "coding", "extraction"],
        tool_calling=CapabilitySupport(
            advertised=tool_advertised,
            status=(
                CapabilityVerificationStatus.UNVERIFIED
                if tool_advertised
                else CapabilityVerificationStatus.UNSUPPORTED
            ),
        ),
        structured_output=CapabilitySupport(
            advertised=structured_advertised,
            status=(
                CapabilityVerificationStatus.UNVERIFIED
                if structured_advertised
                else CapabilityVerificationStatus.UNSUPPORTED
            ),
        ),
        supported_runtimes=["ollama", "llama.cpp"],
        memory_estimate=MemoryEstimate(
            weights_ram_gb=5.2,
            kv_cache_gb_per_8k_ctx=0.8,
            recommended_system_ram_gb=16.0,
            recommended_vram_gb=8.0,
        ),
        hardware_compatibility=HardwareCompatibility(
            min_system_ram_gb=12.0,
            min_vram_gb=0.0,
            supports_cpu_inference=True,
            supports_igpu=True,
            supports_discrete_gpu=True,
            conservative_ram_headroom_gb=4.0,
        ),
        known_limitations=["Unverified until local tests pass."],
    )


def test_default_registry_populates_qwen_variants_and_discovers_by_filters() -> None:
    registry = build_default_qwen_registry()
    all_models = registry.list_all()
    assert len(all_models) >= 5
    assert {m.model_id for m in all_models} >= {
        "qwen2.5:3b",
        "qwen2.5-coder:7b",
        "qwen2.5-coder:7b-q8_0",
        "qwen2.5-coder:14b",
        "qwen2.5:14b",
    }

    q8_models = registry.discover(quantization="q8_0")
    assert [m.model_id for m in q8_models] == ["qwen2.5-coder:7b-q8_0"]

    coder_models = registry.discover(qwen_family="qwen2.5-coder", tier="tier2_strong")
    assert {m.model_id for m in coder_models} == {"qwen2.5-coder:7b-q8_0", "qwen2.5-coder:14b"}

    ollama_coding = registry.discover(runtime="ollama", task_capability="coding")
    assert "qwen2.5-coder:14b" in {m.model_id for m in ollama_coding}
    assert "qwen2.5:3b" not in {m.model_id for m in ollama_coding}


def test_metadata_validation_rejects_non_qwen_and_invalid_fields() -> None:
    # Competing local model families must be rejected
    with pytest.raises(ValidationError, match="not a Qwen model"):
        _sample_profile(model_id="llama3.1:8b", qwen_family="qwen2.5")

    with pytest.raises(ValidationError, match="Qwen family"):
        _sample_profile(model_id="qwen3:8b", qwen_family="mistral")

    # Invalid semver profile version
    with pytest.raises(ValidationError, match="semver"):
        _sample_profile(profile_version="v1")

    # Invalid quantization
    with pytest.raises(ValidationError, match="Unsupported quantization"):
        _sample_profile(quantization="INVALID_Q99")

    # Non-positive parameter size / context capacity
    with pytest.raises(ValidationError):
        _sample_profile(parameter_size_b=0.0)
    with pytest.raises(ValidationError):
        _sample_profile(context_capacity=0)

    # Cannot mark an unadvertised/unsupported capability as verified
    with pytest.raises(ValidationError, match="cannot be marked as verified"):
        CapabilitySupport(
            advertised=False,
            status=CapabilityVerificationStatus.VERIFIED,
        )


def test_profile_versioning_and_conflict_handling() -> None:
    registry = QwenModelRegistry()
    v1 = _sample_profile(model_id="qwen3:8b", profile_version="1.0.0", context_capacity=32_768)
    registry.register(v1)

    # Duplicate version rejected by default
    with pytest.raises(ValueError, match="already registered"):
        registry.register(v1)

    # Upgrade to v1.1.0 retains v1.0.0 history and promotes latest
    v1_1 = _sample_profile(model_id="qwen3:8b", profile_version="1.1.0", context_capacity=65_536)
    registry.register(v1_1)

    assert registry.list_versions("qwen3:8b") == ["1.0.0", "1.1.0"]
    latest = registry.get("qwen3:8b")
    assert latest is not None
    assert latest.profile_version == "1.1.0"
    assert latest.context_capacity == 65_536

    older = registry.get("qwen3:8b", version="1.0.0")
    assert older is not None
    assert older.context_capacity == 32_768


def test_runtime_availability_distinguished_from_registry_presence() -> None:
    registry = build_default_qwen_registry()

    # Registered models are present in registry, NOT automatically runtime-available
    coder = registry.get("qwen2.5-coder:14b")
    assert coder is not None
    assert coder.availability.registered is True
    assert coder.availability.is_runtime_available is False
    assert coder.availability.status == RuntimeAvailabilityStatus.UNKNOWN
    assert registry.discover(runtime_available_only=True) == []

    # Probe reports Ollama reachable with only qwen2.5-coder:7b installed and loaded
    probed = registry.probe_runtime_availability(
        lambda _rt: {"qwen2.5-coder:7b": True},
        runtime="ollama",
    )
    assert probed["qwen2.5-coder:7b"].is_runtime_available is True
    assert probed["qwen2.5-coder:7b"].loaded is True
    assert probed["qwen2.5-coder:14b"].registered is True
    assert probed["qwen2.5-coder:14b"].is_runtime_available is False
    assert probed["qwen2.5-coder:14b"].status == RuntimeAvailabilityStatus.NOT_INSTALLED

    avail = registry.discover(runtime_available_only=True)
    assert [m.model_id for m in avail] == ["qwen2.5-coder:7b"]

    # Unreachable runtime marks all models unreachable without unregistering them
    def _failing_probe(_rt: str) -> set[str]:
        raise ConnectionError("Ollama daemon not running")

    unreachable = registry.probe_runtime_availability(_failing_probe, runtime="ollama")
    assert unreachable["qwen2.5-coder:7b"].registered is True
    assert unreachable["qwen2.5-coder:7b"].is_runtime_available is False
    assert unreachable["qwen2.5-coder:7b"].status == RuntimeAvailabilityStatus.RUNTIME_UNREACHABLE
    assert "not running" in (unreachable["qwen2.5-coder:7b"].error or "")


def test_advertised_capabilities_not_assumed_working_until_locally_verified() -> None:
    registry = QwenModelRegistry()
    profile = _sample_profile(
        model_id="qwen3:8b",
        tool_advertised=True,
        structured_advertised=False,
    )
    registry.register(profile)

    stored = registry.get("qwen3:8b")
    assert stored is not None
    # Advertised tool_calling is UNVERIFIED -> not working yet; unsupported structured_output -> UNSUPPORTED
    assert stored.working_capabilities() == {"tool_calling": False, "structured_output": False}
    summary_before = stored.to_public_capability_summary()
    assert summary_before["verified_working_capabilities"] == []
    assert summary_before["unverified_capabilities"] == ["tool_calling"]
    assert summary_before["unsupported_capabilities"] == ["structured_output"]
    assert registry.discover(require_verified_tool_calling=True) == []

    # Run local capability validation: tool_calling passes; structured_output is unsupported so stays UNSUPPORTED
    result = registry.validate_capabilities_locally(
        "qwen3:8b",
        tool_calling_test=lambda _mid: True,
        structured_output_test=lambda _mid: True,
    )
    assert result["tool_calling"].is_working is True
    assert result["tool_calling"].status == CapabilityVerificationStatus.VERIFIED
    assert result["structured_output"].is_working is False
    assert result["structured_output"].status == CapabilityVerificationStatus.UNSUPPORTED

    summary_after = stored.to_public_capability_summary()
    assert summary_after["verified_working_capabilities"] == ["tool_calling"]
    assert summary_after["unsupported_capabilities"] == ["structured_output"]
    assert [m.model_id for m in registry.discover(require_verified_tool_calling=True)] == [
        "qwen3:8b"
    ]

    # Failed local test marks capability FAILED and excludes it from verified discovery
    registry.validate_capabilities_locally("qwen3:8b", tool_calling_test=lambda _mid: False)
    assert stored.tool_calling.status == CapabilityVerificationStatus.FAILED
    assert stored.tool_calling.is_working is False
    assert registry.discover(require_verified_tool_calling=True) == []


def test_hardware_compatibility_and_conservative_ram_policy() -> None:
    registry = build_default_qwen_registry()

    # Default 32 GB RAM / 24 GB available / Radeon 840M iGPU should support 14B Q4_K_M at 8k ctx
    coder_14b = registry.get("qwen2.5-coder:14b")
    assert coder_14b is not None
    ok, reasons = coder_14b.check_hardware_compatibility(
        DEFAULT_HARDWARE_PROFILE,
        context_tokens=8192,
    )
    assert ok is True
    assert reasons == []

    # Tight 12 GB available RAM machine can fit 3B, but NOT 14B Q4_K_M (9 GB weights + 1.4 GB KV + 6 GB headroom)
    tight_hw = HardwareProfile(
        name="laptop-16gb",
        total_ram_gb=16.0,
        available_ram_gb=10.0,
        is_integrated_gpu=True,
    )
    ok_14b, reasons_14b = coder_14b.check_hardware_compatibility(tight_hw, context_tokens=8192)
    assert ok_14b is False
    assert any("Available RAM" in r for r in reasons_14b)

    compatible_models = registry.discover(hardware=tight_hw, context_tokens=8192)
    ids = {m.model_id for m in compatible_models}
    assert "qwen2.5:3b" in ids
    assert "qwen2.5-coder:14b" not in ids


def test_config_loading_benchmark_recording_and_base_model_registry_sync(tmp_path: Path) -> None:
    cfg_file = tmp_path / "qwen_models.json"
    custom = _sample_profile(
        model_id="qwen2.5-coder:14b-q5_k_m",
        profile_version="1.0.0",
        qwen_family="qwen2.5-coder",
        qwen_version="2.5",
        parameter_size_b=14.0,
        quantization="Q5_K_M",
    )
    cfg_file.write_text(
        json.dumps({"models": [custom.model_dump(mode="json")]}),
        encoding="utf-8",
    )

    base_registry = build_default_model_registry()
    qwen_registry = build_default_qwen_registry(
        config_path=cfg_file,
        base_registry=base_registry,
    )

    loaded = qwen_registry.get("qwen2.5-coder:14b-q5_k_m")
    assert loaded is not None
    assert loaded.quantization == "Q5_K_M"

    # Benchmark recording
    qwen_registry.record_benchmark(
        "qwen2.5-coder:14b-q5_k_m",
        BenchmarkRecord(
            benchmark_id="bench-001",
            hardware_profile=DEFAULT_HARDWARE_PROFILE.name,
            tokens_per_second=14.2,
            ttft_ms=620.0,
            schema_validity_rate=0.95,
            passed=True,
        ),
    )
    assert len(loaded.benchmark_results) == 1
    assert loaded.benchmark_results[0].tokens_per_second == 14.2

    # Base ModelRegistry sync reflects runtime availability and verified capabilities only
    entry_before = base_registry.get("ollama", "qwen2.5-coder:14b-q5_k_m")
    assert entry_before is not None
    assert entry_before.available is False
    assert "tool_calling" not in entry_before.capabilities

    qwen_registry.update_runtime_availability(
        "qwen2.5-coder:14b-q5_k_m",
        runtime_reachable=True,
        installed=True,
        loaded=True,
    )
    qwen_registry.validate_capabilities_locally(
        "qwen2.5-coder:14b-q5_k_m",
        tool_calling_test=lambda _mid: True,
    )
    entry_after = base_registry.get("ollama", "qwen2.5-coder:14b-q5_k_m")
    assert entry_after is not None
    assert entry_after.available is True
    assert "tool_calling" in entry_after.capabilities
    assert "structured_output" not in entry_after.capabilities


def test_control_plane_api_routes() -> None:
    import sys

    cp_dir = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
    if cp_dir not in sys.path:
        sys.path.insert(0, cp_dir)

    from app.qwen_model_registry_routes import reset_qwen_model_registry, router

    reset_qwen_model_registry(build_default_qwen_registry())
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    # L3 capabilities endpoint
    l3_resp = client.get("/api/v1/models/qwen/capabilities/l3")
    assert l3_resp.status_code == 200
    assert set(l3_resp.json().keys()) == set(L3_VERIFIED_CAPABILITIES.keys())

    # Discover all registered models
    list_resp = client.get("/api/v1/models/qwen")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) >= 5

    # None are runtime-available initially
    avail_resp = client.get("/api/v1/models/qwen", params={"runtime_available_only": True})
    assert avail_resp.status_code == 200
    assert avail_resp.json() == []

    # Register a new Qwen variant
    new_profile = _sample_profile(
        model_id="qwen3:4b", profile_version="1.0.0", parameter_size_b=4.0
    )
    reg_resp = client.post("/api/v1/models/qwen", json=new_profile.model_dump(mode="json"))
    assert reg_resp.status_code == 201
    assert reg_resp.json()["model_id"] == "qwen3:4b"

    # Reject non-Qwen model via API validation (422)
    bad_payload = new_profile.model_dump(mode="json")
    bad_payload["model_id"] = "llama3:8b"
    bad_resp = client.post("/api/v1/models/qwen", json=bad_payload)
    assert bad_resp.status_code == 422

    # Update runtime availability
    upd_resp = client.post(
        "/api/v1/models/qwen/qwen3:4b/availability",
        json={
            "runtime": "ollama",
            "runtime_reachable": True,
            "installed": True,
            "loaded": True,
        },
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["is_runtime_available"] is True

    # Record benchmark
    bench_resp = client.post(
        "/api/v1/models/qwen/qwen3:4b/benchmarks",
        json={
            "benchmark_id": "api-bench-1",
            "hardware_profile": DEFAULT_HARDWARE_PROFILE.name,
            "tokens_per_second": 28.5,
            "passed": True,
        },
    )
    assert bench_resp.status_code == 201
    assert bench_resp.json()["benchmark_count"] == 1

    # Check hardware compatibility
    compat_resp = client.post(
        "/api/v1/models/qwen/qwen3:4b/compatibility",
        json={
            "hardware": DEFAULT_HARDWARE_PROFILE.model_dump(mode="json"),
            "context_tokens": 8192,
        },
    )
    assert compat_resp.status_code == 200
    assert compat_resp.json()["compatible"] is True

    # Get single profile with versions & capability summary
    get_resp = client.get("/api/v1/models/qwen/qwen3:4b")
    assert get_resp.status_code == 200
    body = get_resp.json()
    assert body["available_versions"] == ["1.0.0"]
    assert body["capability_summary"]["runtime_available"] is True
    assert body["capability_summary"]["verified_working_capabilities"] == []
