"""Unit and API tests for PR IA-07 — Local Model Benchmark Harness."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.benchmarks.local_model_benchmark import (
    DEFAULT_BENCHMARK_TASKS,
    LocalModelBenchmarkHarness,
    ModelInferenceResponse,
    evaluate_task_output,
)
from packages.common_models.local_model_benchmark import (
    L3_VERIFIED_CAPABILITIES,
    BenchmarkCategory,
    BenchmarkTask,
    ModelBenchmarkConfig,
)
from packages.common_models.qwen_model_registry import HardwareProfile
from workers.intelligence.qwen_model_registry import build_default_qwen_registry

_ROUTES_PATH = (
    Path(__file__).resolve().parents[1]
    / "apps"
    / "control-plane"
    / "app"
    / "local_model_benchmark_routes.py"
)
_SPEC = importlib.util.spec_from_file_location("local_model_benchmark_routes", _ROUTES_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_ROUTES_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_ROUTES_MOD)
reset_local_model_benchmark_harness = _ROUTES_MOD.reset_local_model_benchmark_harness
local_model_benchmark_router = _ROUTES_MOD.router


def test_default_suite_covers_all_10_required_categories() -> None:
    categories = {task.category for task in DEFAULT_BENCHMARK_TASKS}
    assert len(DEFAULT_BENCHMARK_TASKS) == 10
    assert categories == set(BenchmarkCategory)


def test_models_receive_equivalent_tasks_across_quantizations_and_context_sizes(
    tmp_path: Path,
) -> None:
    seen: dict[str, list[str]] = {}

    def _recording_inference(
        config: ModelBenchmarkConfig,
        task: BenchmarkTask,
    ) -> ModelInferenceResponse:
        seen.setdefault(config.config_key, []).append(task.task_id)
        if task.expected_schema_keys:
            payload = {
                k: (task.expected_tool if k == "tool" else "ok") for k in task.expected_schema_keys
            }
            text = json.dumps(payload)
        else:
            text = " ".join(task.expected_keywords)
        return ModelInferenceResponse(
            text=text,
            latency_ms=420.0,
            time_to_first_token_ms=95.0,
            output_tokens=64,
            memory_mb=4800.0,
        )

    models = [
        ModelBenchmarkConfig(model_id="qwen2.5-coder:7b", quantization="Q4_K_M", context_size=8192),
        ModelBenchmarkConfig(model_id="qwen2.5-coder:7b", quantization="Q8_0", context_size=16384),
        ModelBenchmarkConfig(
            model_id="qwen2.5-coder:14b", quantization="Q4_K_M", context_size=8192
        ),
    ]
    harness = LocalModelBenchmarkHarness(
        inference_fn=_recording_inference,
        persist_dir=tmp_path,
    )
    report = harness.run(models=models, persist=True)

    assert report.task_count == 10
    assert len(report.results) == 30
    expected_ids = [t.task_id for t in DEFAULT_BENCHMARK_TASKS]
    for cfg in models:
        assert seen[cfg.config_key] == expected_ids


def test_quality_and_speed_measured_separately_and_failures_tracked() -> None:
    schema_task = next(
        t for t in DEFAULT_BENCHMARK_TASKS if t.category == BenchmarkCategory.TOOL_SELECTION
    )

    good_resp = ModelInferenceResponse(
        text=json.dumps({"tool": "search_repository", "reason": "Locate ModelRegistry"}),
        latency_ms=500.0,
        time_to_first_token_ms=100.0,
        output_tokens=50,
        memory_mb=4096.0,
    )
    good_metrics = evaluate_task_output(schema_task, good_resp)
    assert good_metrics.correctness_score == 1.0
    assert good_metrics.task_completed is True
    assert good_metrics.schema_valid is True
    assert good_metrics.tool_call_accurate is True
    assert good_metrics.tokens_per_second == 100.0
    assert good_metrics.failed is False

    bad_resp = ModelInferenceResponse(
        text="not valid json at all",
        latency_ms=100.0,
        time_to_first_token_ms=20.0,
        output_tokens=20,
        memory_mb=2048.0,
    )
    bad_metrics = evaluate_task_output(schema_task, bad_resp)
    assert bad_metrics.schema_valid is False
    assert bad_metrics.tool_call_accurate is False
    assert bad_metrics.task_completed is False
    assert bad_metrics.tokens_per_second == 200.0  # Fast but low quality

    failed_resp = ModelInferenceResponse(
        text="",
        latency_ms=1500.0,
        time_to_first_token_ms=1500.0,
        output_tokens=0,
        memory_mb=0.0,
        failed=True,
        error_message="connection refused",
    )
    failed_metrics = evaluate_task_output(schema_task, failed_resp)
    assert failed_metrics.failed is True
    assert failed_metrics.correctness_score == 0.0
    assert failed_metrics.error_message == "connection refused"


def test_persistence_hardware_limitations_recommendation_and_registry_sync(
    tmp_path: Path,
) -> None:
    registry = build_default_qwen_registry()
    harness = LocalModelBenchmarkHarness(
        persist_dir=tmp_path,
        qwen_registry=registry,
    )
    hardware = HardwareProfile(
        name="workstation-32gb-radeon-840m",
        total_ram_gb=32.0,
        available_ram_gb=16.0,
        gpu_name="AMD Radeon 840M (iGPU)",
        vram_gb=2.0,
        is_integrated_gpu=True,
        cpu_only=False,
    )
    models = [
        ModelBenchmarkConfig(model_id="qwen2.5-coder:7b", quantization="Q4_K_M", context_size=8192),
        ModelBenchmarkConfig(model_id="qwen2.5-coder:14b", quantization="Q8_0", context_size=32768),
    ]
    report = harness.run(models=models, hardware_profile=hardware, persist=True)

    # Hardware limitations documented
    assert len(report.hardware_limitations) >= 2
    assert any("VRAM" in lim.component for lim in report.hardware_limitations)

    # Evidence-based recommendation prefers hardware-compatible variant
    assert report.recommendation is not None
    assert report.recommendation.recommended_model_id == "qwen2.5-coder:7b"
    assert report.recommendation.evidence_run_id == report.run_id

    # Persisted to disk and reloadable
    loaded = harness.load_report(report.run_id)
    assert loaded is not None
    assert loaded.run_id == report.run_id
    assert len(harness.list_reports()) == 1


def test_fastapi_local_model_benchmark_routes(tmp_path: Path) -> None:
    reset_local_model_benchmark_harness(LocalModelBenchmarkHarness(persist_dir=tmp_path))
    app = FastAPI()
    app.include_router(local_model_benchmark_router)
    client = TestClient(app)

    # L3 capabilities endpoint
    cap_resp = client.get("/api/v1/benchmarks/local-models/capabilities/l3")
    assert cap_resp.status_code == 200
    assert set(cap_resp.json().keys()) == set(L3_VERIFIED_CAPABILITIES.keys())

    # Tasks endpoint
    tasks_resp = client.get("/api/v1/benchmarks/local-models/tasks")
    assert tasks_resp.status_code == 200
    assert len(tasks_resp.json()) == 10

    # Trigger benchmark run
    run_resp = client.post(
        "/api/v1/benchmarks/local-models/runs",
        json={
            "models": [
                {"model_id": "qwen2.5-coder:7b", "quantization": "Q4_K_M", "context_size": 8192},
                {"model_id": "qwen2.5-coder:14b", "quantization": "Q4_K_M", "context_size": 8192},
            ],
            "persist": True,
        },
    )
    assert run_resp.status_code == 201
    run_data = run_resp.json()
    run_id = run_data["run_id"]
    assert run_data["task_count"] == 10
    assert run_data["recommendation"] is not None

    # List & get persisted run
    list_resp = client.get("/api/v1/benchmarks/local-models/runs")
    assert list_resp.status_code == 200
    assert any(r["run_id"] == run_id for r in list_resp.json())

    get_resp = client.get(f"/api/v1/benchmarks/local-models/runs/{run_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["run_id"] == run_id

    # Latest recommendation
    rec_resp = client.get("/api/v1/benchmarks/local-models/recommendation/latest")
    assert rec_resp.status_code == 200
    assert rec_resp.json()["evidence_run_id"] == run_id
