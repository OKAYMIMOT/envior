"""Tests for LM-15 — End-to-End Acceptance and Performance Hardening."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from workers.intelligence.e2e_acceptance_hardening import (
    EndToEndAcceptanceHarness,
    GateStatus,
    StageStatus,
    redact_secrets,
)


def _create_acceptance_test_app() -> FastAPI:
    routes_path = (
        Path(__file__).resolve().parents[1]
        / "apps"
        / "control-plane"
        / "app"
        / "e2e_acceptance_routes.py"
    )
    spec = importlib.util.spec_from_file_location("e2e_acceptance_routes", routes_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    test_app = FastAPI()
    test_app.include_router(module.router)
    return test_app


def test_full_12_step_e2e_workflow_passes_all_gates() -> None:
    harness = EndToEndAcceptanceHarness()
    report = harness.run_full_workflow(
        objective="Add caching layer and verify latency SLOs",
        repository="envior/control-plane",
        project_id="proj-e2e-01",
        hardware_budget_gb=16.0,
        max_resident_models=2,
    )

    assert len(report.stages) == 12
    assert report.all_gates_passed is True
    assert len(report.gates) == 11
    assert all(g.status == GateStatus.PASSED for g in report.gates)
    assert report.peak_memory_gb <= 16.0
    assert report.session_reuse_count > 0
    assert report.session_reuse_ratio > 0.0
    assert "deterministic-runner" in report.unique_models_used
    assert "independent_verifier" in report.unique_profiles_used
    assert report.security_checks.all_passed is True
    assert report.recovery_checks.all_passed is True


def test_e2e_workflow_recovers_from_test_failure_and_runtime_restart() -> None:
    harness = EndToEndAcceptanceHarness()
    report = harness.run_full_workflow(
        hardware_budget_gb=16.0,
        max_resident_models=2,
        simulate_test_failure=True,
        simulate_runtime_restart=True,
    )

    stage7 = next(s for s in report.stages if s.step_number == 7)
    stage8 = next(s for s in report.stages if s.step_number == 8)
    assert stage7.status == StageStatus.RECOVERED
    assert stage7.specialist_profile == "debugging_repair"
    assert stage8.status == StageStatus.RECOVERED
    assert report.all_gates_passed is True


def test_performance_hardening_enforces_memory_headroom_and_session_reuse() -> None:
    harness = EndToEndAcceptanceHarness()
    metrics = harness.run_performance_hardening(
        concurrent_tasks=30,
        max_resident_models=2,
        hardware_budget_gb=16.0,
    )

    assert metrics.passed is True
    assert metrics.total_tasks == 30
    assert metrics.within_hardware_budget is True
    assert metrics.peak_memory_gb <= 16.0
    assert metrics.duplicate_loads_detected == 0
    assert metrics.session_reuse_ratio > 0.0
    assert metrics.p50_latency_ms <= metrics.p95_latency_ms <= metrics.max_latency_ms


def test_secret_redaction_strips_credentials() -> None:
    raw = "auth failed: api_key=sk_test_1234567890 password=supersecretvalue"
    redacted = redact_secrets(raw)
    assert "sk_test_1234567890" not in redacted
    assert "supersecretvalue" not in redacted
    assert "[REDACTED]" in redacted


def test_live_control_plane_acceptance_routes() -> None:
    main_py = (
        Path(__file__).resolve().parents[1] / "apps" / "control-plane" / "app" / "main.py"
    ).read_text(encoding="utf-8")
    assert "from app.e2e_acceptance_routes import router as e2e_acceptance_router" in main_py
    assert "app.include_router(e2e_acceptance_router)" in main_py

    client = TestClient(_create_acceptance_test_app())

    run_resp = client.post(
        "/api/v1/local-models/acceptance/run",
        json={
            "objective": "Verify live LM-15 control-plane acceptance workflow",
            "repository": "envior/control-plane",
            "project_id": "proj-live-lm15",
            "hardware_budget_gb": 16.0,
            "max_resident_models": 2,
            "simulate_test_failure": True,
        },
    )
    assert run_resp.status_code == 200
    run_data = run_resp.json()
    run_id = run_data["run_id"]
    assert run_data["all_gates_passed"] is True
    assert len(run_data["stages"]) == 12

    list_resp = client.get("/api/v1/local-models/acceptance/reports")
    assert list_resp.status_code == 200
    assert any(r["run_id"] == run_id for r in list_resp.json())

    get_resp = client.get(f"/api/v1/local-models/acceptance/reports/{run_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["run_id"] == run_id

    missing_resp = client.get("/api/v1/local-models/acceptance/reports/nonexistent-id")
    assert missing_resp.status_code == 404

    gates_resp = client.get("/api/v1/local-models/acceptance/gates")
    assert gates_resp.status_code == 200
    gates_data = gates_resp.json()
    assert gates_data["all_gates_passed"] is True
    assert len(gates_data["gates"]) == 11

    perf_resp = client.post(
        "/api/v1/local-models/acceptance/performance-hardening",
        json={"concurrent_tasks": 24, "max_resident_models": 2, "hardware_budget_gb": 16.0},
    )
    assert perf_resp.status_code == 200
    assert perf_resp.json()["passed"] is True

    sec_resp = client.post("/api/v1/local-models/acceptance/security-recovery")
    assert sec_resp.status_code == 200
    assert sec_resp.json()["all_passed"] is True
