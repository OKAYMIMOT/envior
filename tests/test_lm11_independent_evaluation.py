"""Unit and FastAPI Control Plane tests for LM-11 — Independent Model and Specialist Evaluation."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.independent_evaluation import (
    CandidateTaskSubmission,
    EvaluationVerdict,
    HeldOutSuiteRegistration,
    HeldOutTaskSpec,
    IndependentEvaluationRequest,
)
from packages.common_models.specialist_profiles import SpecialistProfileId
from workers.intelligence.independent_model_evaluator import (
    IndependentModelEvaluator,
)


def _load_routes_module():
    routes_path = (
        Path(__file__).resolve().parents[1]
        / "apps"
        / "control-plane"
        / "app"
        / "independent_evaluation_routes.py"
    )
    spec = importlib.util.spec_from_file_location("independent_evaluation_routes", routes_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_rejects_non_held_out_tasks() -> None:
    evaluator = IndependentModelEvaluator(load_defaults=False)
    bad_suite = HeldOutSuiteRegistration(
        suite_id="invalid-suite",
        profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
        description="Should fail because task is not held-out.",
        tasks=[
            HeldOutTaskSpec(
                task_id="t1",
                title="Training leak task",
                profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
                prompt="Implement foo.",
                is_held_out=False,
            )
        ],
    )
    with pytest.raises(ValueError, match="held-out"):
        evaluator.register_suite(bad_suite)


def test_self_report_is_not_proof_and_flags_discrepancy() -> None:
    evaluator = IndependentModelEvaluator()
    # Agent claims pass on coding task, but 0 coding tests were actually executed
    request = IndependentEvaluationRequest(
        model_id="qwen2.5-coder:7b",
        profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
        suite_id="heldout-coding-v1",
        submissions=[
            CandidateTaskSubmission(
                task_id="code-ho-1",
                raw_output="Uses OrderedDict with get, put, and eviction counters.",
                coding_tests_passed=0,
                coding_tests_total=0,
                latency_ms=1200.0,
                memory_mb=4096.0,
                agent_self_reported_pass=True,
            ),
            CandidateTaskSubmission(
                task_id="code-ho-2",
                raw_output="Implements backoff and max_attempts and raise.",
                coding_tests_passed=3,
                coding_tests_total=3,
                latency_ms=1100.0,
                memory_mb=4096.0,
                agent_self_reported_pass=True,
            ),
        ],
    )
    run = evaluator.run_evaluation(request)
    assert run.verdict == EvaluationVerdict.FAILED
    assert run.self_report_discrepancy_count == 1
    assert run.task_verdicts[0].verdict == EvaluationVerdict.FAILED
    assert run.task_verdicts[0].self_report_discrepancy is True
    assert run.task_verdicts[0].coding_test_pass_rate == 0.0
    assert run.task_verdicts[1].verdict == EvaluationVerdict.PASSED
    assert run.task_verdicts[1].self_report_discrepancy is False


def test_evidence_fidelity_schema_tool_use_and_defect_detection() -> None:
    evaluator = IndependentModelEvaluator()

    # Research synthesis: missing citation + forbidden claim
    res_run = evaluator.run_evaluation(
        IndependentEvaluationRequest(
            model_id="qwen2.5:14b",
            profile_id=SpecialistProfileId.RESEARCH_SYNTHESIS,
            suite_id="heldout-research-v1",
            submissions=[
                CandidateTaskSubmission(
                    task_id="res-ho-1",
                    raw_output="Memory and quantization give infinite context.",
                    citations=["src-ollama-bench"],
                    latency_ms=2500.0,
                    memory_mb=6000.0,
                    agent_self_reported_pass=True,
                )
            ],
        )
    )
    assert res_run.verdict == EvaluationVerdict.FAILED
    assert res_run.task_verdicts[0].unsupported_claims_found == ["infinite context"]
    assert res_run.avg_evidence_fidelity == 0.0
    assert res_run.self_report_discrepancy_count == 1

    # Structured extraction: valid JSON schema
    ext_run = evaluator.run_evaluation(
        IndependentEvaluationRequest(
            model_id="qwen2.5:7b",
            profile_id=SpecialistProfileId.STRUCTURED_EXTRACTION,
            suite_id="heldout-extraction-v1",
            submissions=[
                CandidateTaskSubmission(
                    task_id="ext-ho-1",
                    raw_output='{"name": "router", "license": "MIT", "commit_sha": "abc123", "maturity_level": "L3"}',
                    latency_ms=800.0,
                    memory_mb=3200.0,
                )
            ],
        )
    )
    assert ext_run.verdict == EvaluationVerdict.PASSED
    assert ext_run.schema_compliance_rate == 1.0

    # Review & Critique: defect detection recall + false positive tracking
    rev_run = evaluator.run_evaluation(
        IndependentEvaluationRequest(
            model_id="qwen2.5-coder:14b",
            profile_id=SpecialistProfileId.REVIEW_CRITIQUE,
            suite_id="heldout-review-v1",
            submissions=[
                CandidateTaskSubmission(
                    task_id="rev-ho-1",
                    raw_output="Found sql_injection and style_nit.",
                    detected_defects=["sql_injection", "style_nit"],
                    latency_ms=2000.0,
                    memory_mb=7000.0,
                )
            ],
        )
    )
    assert rev_run.task_verdicts[0].missed_critical_defects == ["resource_leak"]
    assert rev_run.task_verdicts[0].false_positive_defects == ["style_nit"]
    assert rev_run.avg_defect_detection == 0.5

    # Debugging: tool-use + coding tests
    dbg_run = evaluator.run_evaluation(
        IndependentEvaluationRequest(
            model_id="qwen2.5-coder:14b",
            profile_id=SpecialistProfileId.DEBUGGING_REPAIR,
            suite_id="heldout-debugging-v1",
            submissions=[
                CandidateTaskSubmission(
                    task_id="dbg-ho-1",
                    raw_output="Added lock around evict path.",
                    tool_calls_executed=2,
                    tool_calls_succeeded=2,
                    coding_tests_passed=4,
                    coding_tests_total=4,
                    latency_ms=3100.0,
                    memory_mb=8200.0,
                )
            ],
        )
    )
    assert dbg_run.verdict == EvaluationVerdict.PASSED
    assert dbg_run.avg_tool_use_success == 1.0
    assert dbg_run.avg_coding_test_pass_rate == 1.0


def test_baseline_regression_detection_and_model_comparison() -> None:
    evaluator = IndependentModelEvaluator()

    baseline = evaluator.run_evaluation(
        IndependentEvaluationRequest(
            model_id="qwen2.5-coder:14b",
            profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
            suite_id="heldout-coding-v1",
            submissions=[
                CandidateTaskSubmission(
                    task_id="code-ho-1",
                    raw_output="OrderedDict eviction get put",
                    coding_tests_passed=5,
                    coding_tests_total=5,
                    latency_ms=1500.0,
                    memory_mb=8000.0,
                ),
                CandidateTaskSubmission(
                    task_id="code-ho-2",
                    raw_output="backoff max_attempts raise",
                    coding_tests_passed=4,
                    coding_tests_total=4,
                    latency_ms=1400.0,
                    memory_mb=8000.0,
                ),
            ],
        )
    )
    assert baseline.verdict == EvaluationVerdict.PASSED
    assert baseline.regression_detected is False

    # Second run drops quality -> regression detected
    regressed = evaluator.run_evaluation(
        IndependentEvaluationRequest(
            model_id="qwen2.5-coder:14b",
            profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
            suite_id="heldout-coding-v1",
            baseline_run_id=baseline.run_id,
            submissions=[
                CandidateTaskSubmission(
                    task_id="code-ho-1",
                    raw_output="partial",
                    coding_tests_passed=1,
                    coding_tests_total=5,
                    latency_ms=1600.0,
                    memory_mb=8000.0,
                ),
                CandidateTaskSubmission(
                    task_id="code-ho-2",
                    raw_output="backoff max_attempts raise",
                    coding_tests_passed=4,
                    coding_tests_total=4,
                    latency_ms=1400.0,
                    memory_mb=8000.0,
                ),
            ],
        )
    )
    assert regressed.regression_detected is True
    assert regressed.score_delta is not None and regressed.score_delta < -0.05

    # Compare against a stronger model
    evaluator.run_evaluation(
        IndependentEvaluationRequest(
            model_id="qwen2.5-coder:32b",
            profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
            suite_id="heldout-coding-v1",
            submissions=[
                CandidateTaskSubmission(
                    task_id="code-ho-1",
                    raw_output="OrderedDict eviction get put",
                    coding_tests_passed=5,
                    coding_tests_total=5,
                    latency_ms=2200.0,
                    memory_mb=12000.0,
                ),
                CandidateTaskSubmission(
                    task_id="code-ho-2",
                    raw_output="backoff max_attempts raise",
                    coding_tests_passed=4,
                    coding_tests_total=4,
                    latency_ms=2100.0,
                    memory_mb=12000.0,
                ),
            ],
        )
    )
    ranking = evaluator.compare_models(SpecialistProfileId.CODING_IMPLEMENTATION)
    assert len(ranking) == 2
    assert ranking[0].model_id == "qwen2.5-coder:32b"
    assert ranking[1].model_id == "qwen2.5-coder:14b"


def test_control_plane_independent_evaluation_routes() -> None:
    routes_mod = _load_routes_module()
    routes_mod.reset_independent_evaluator()
    test_app = FastAPI()
    test_app.include_router(routes_mod.router)
    client = TestClient(test_app)

    # Verify live-wiring in apps/control-plane/app/main.py
    main_py = (
        Path(__file__).resolve().parents[1] / "apps" / "control-plane" / "app" / "main.py"
    ).read_text(encoding="utf-8")
    assert "from app.independent_evaluation_routes import" in main_py
    assert "app.include_router(independent_evaluation_router)" in main_py

    summary_resp = client.get("/api/v1/independent-evaluation/summary")
    assert summary_resp.status_code == 200
    assert summary_resp.json()["total_suites"] >= 5

    suites_resp = client.get("/api/v1/independent-evaluation/suites")
    assert suites_resp.status_code == 200
    assert any(s["suite_id"] == "heldout-coding-v1" for s in suites_resp.json())

    run_resp = client.post(
        "/api/v1/independent-evaluation/runs",
        json={
            "model_id": "qwen2.5-coder:14b",
            "profile_id": "coding_implementation",
            "suite_id": "heldout-coding-v1",
            "submissions": [
                {
                    "task_id": "code-ho-1",
                    "raw_output": "OrderedDict eviction get put",
                    "coding_tests_passed": 5,
                    "coding_tests_total": 5,
                    "latency_ms": 1250.0,
                    "memory_mb": 7500.0,
                    "agent_self_reported_pass": True,
                },
                {
                    "task_id": "code-ho-2",
                    "raw_output": "backoff max_attempts raise",
                    "coding_tests_passed": 3,
                    "coding_tests_total": 3,
                    "latency_ms": 1150.0,
                    "memory_mb": 7500.0,
                    "agent_self_reported_pass": True,
                },
            ],
        },
    )
    assert run_resp.status_code == 201
    run_data = run_resp.json()
    assert run_data["verdict"] == "passed"
    assert run_data["composite_score"] == 1.0

    get_run_resp = client.get(f"/api/v1/independent-evaluation/runs/{run_data['run_id']}")
    assert get_run_resp.status_code == 200
    assert get_run_resp.json()["run_id"] == run_data["run_id"]

    compare_resp = client.get("/api/v1/independent-evaluation/compare/coding_implementation")
    assert compare_resp.status_code == 200
    assert compare_resp.json()[0]["model_id"] == "qwen2.5-coder:14b"
