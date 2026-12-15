"""Unit and Control Plane API tests for P7-01 Engineering Task Benchmark Suite."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.common_models.engineering_task_benchmark import (
    BenchmarkRunMetadata,
    BenchmarkSuiteSubmission,
    DatasetSplit,
    EngineeringTaskCategory,
    HardwareProfile,
    PromotionThresholds,
    PromotionVerdict,
    TaskExecutionSubmission,
    VersionedBenchmarkDataset,
)
from workers.intelligence.engineering_task_benchmark import (
    DEFAULT_DATASET_ID,
    DEFAULT_DATASET_VERSION,
    L3_VERIFIED_CAPABILITIES,
    EngineeringTaskBenchmarkEvaluator,
    EngineeringTaskBenchmarkRegistry,
    build_versioned_engineering_dataset,
    compute_dataset_checksum,
)

_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.engineering_benchmark_routes import reset_engineering_benchmark_registry  # noqa: E402

from app.main import app  # noqa: E402


def _make_metadata(
    *,
    model_id: str = "gemini-hydrogen-low",
    model_version: str = "2026.12",
    provider: str = "google",
    prompt_version: str = "p7-01-v1",
) -> BenchmarkRunMetadata:
    return BenchmarkRunMetadata(
        model_id=model_id,
        model_version=model_version,
        provider=provider,
        prompt_version=prompt_version,
        prompt_template_id="eng-bench-structured-v1",
        tools_enabled=["ast_parser", "pytest_runner", "license_scanner"],
        hardware=HardwareProfile(
            cpu="AMD Ryzen AI 7 445",
            gpu="Radeon 840M",
            ram_gb=32.0,
            os_name="Windows 11",
            runtime_env="python-3.13",
        ),
        context_window_tokens=65536,
        workflow_name="envior-foundry-pipeline",
        workflow_version="2.0.0",
    )


def _build_passing_executions(
    dataset: VersionedBenchmarkDataset,
    *,
    latency_ms: float = 1200.0,
    cost_usd: float = 0.01,
    interventions: int = 0,
    skip_held_out: bool = False,
) -> list[TaskExecutionSubmission]:
    executions: list[TaskExecutionSubmission] = []
    for task in dataset.tasks:
        if skip_held_out and task.split == DatasetSplit.HELD_OUT:
            continue
        output = " ".join(task.expected_signals) + " verified evidence output."
        executions.append(
            TaskExecutionSubmission(
                task_id=task.task_id,
                output_text=output,
                latency_ms=latency_ms,
                input_tokens=600,
                output_tokens=250,
                cost_usd=cost_usd,
                human_interventions=interventions,
                tests_passed=True,
                tool_calls=2,
            )
        )
    return executions


def test_versioned_dataset_covers_all_10_categories_and_held_out_splits() -> None:
    ds1 = build_versioned_engineering_dataset()
    ds2 = build_versioned_engineering_dataset()

    assert ds1.dataset_id == DEFAULT_DATASET_ID
    assert ds1.dataset_version == DEFAULT_DATASET_VERSION
    assert ds1.checksum_sha256 == ds2.checksum_sha256
    assert len(ds1.checksum_sha256) == 64

    all_categories = set(EngineeringTaskCategory)
    assert len(all_categories) == 10

    dev_cats = {t.category for t in ds1.public_dev_tasks}
    held_out_cats = {t.category for t in ds1.held_out_tasks}
    assert dev_cats == all_categories
    assert held_out_cats == all_categories
    assert any(t.is_hard_negative for t in ds1.held_out_tasks)


def test_l3_verified_capabilities_reused_explicitly() -> None:
    expected_caps = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected_caps.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap in expected_caps:
        assert L3_VERIFIED_CAPABILITIES[cap]["maturity"] == "L3"


def test_evaluate_passing_run_records_metrics_and_harness_history() -> None:
    ds = build_versioned_engineering_dataset()
    evaluator = EngineeringTaskBenchmarkEvaluator()
    submission = BenchmarkSuiteSubmission(
        run_id="run-pass-01",
        metadata=_make_metadata(),
        executions=_build_passing_executions(ds, latency_ms=1000.0, cost_usd=0.01),
    )

    report = evaluator.evaluate(ds, submission)

    assert report.passed is True
    assert report.overall_quality_score == 1.0
    assert report.public_dev_quality_score == 1.0
    assert report.held_out_quality_score == 1.0
    assert report.pass_rate == 1.0
    assert report.avg_latency_ms == 1000.0
    assert report.p95_latency_ms == 1000.0
    assert report.total_cost_usd == pytest.approx(0.20, rel=1e-4)
    assert report.total_interventions == 0
    assert report.intervention_rate == 0.0
    assert report.quality_per_dollar == pytest.approx(5.0, rel=1e-4)
    assert len(report.category_summaries) == 10
    assert len(report.split_summaries) == 2

    # Reused BenchmarkHarness recorded the underlying run
    harness_run = evaluator.history_store.get_run(report.harness_run_id)
    assert harness_run is not None
    assert harness_run.passed is True
    assert len(harness_run.results) == len(ds.tasks)


def test_negative_cases_missing_execution_forbidden_signal_and_budget_breach() -> None:
    ds = build_versioned_engineering_dataset()
    evaluator = EngineeringTaskBenchmarkEvaluator()
    executions = _build_passing_executions(ds)

    # 1. Drop first task -> missing_execution (never auto-passed)
    dropped_id = executions[0].task_id
    executions = executions[1:]

    # 2. Inject forbidden hard-negative signal on second task
    executions[0] = TaskExecutionSubmission(
        task_id=executions[0].task_id,
        output_text="agpl-3.0 nested unpinned file_path mit_only",
        latency_ms=800.0,
        cost_usd=0.01,
        tests_passed=True,
    )

    # 3. Exceed latency and cost budget on third task
    executions[1] = TaskExecutionSubmission(
        task_id=executions[1].task_id,
        output_text=executions[1].output_text,
        latency_ms=99999.0,
        cost_usd=5.00,
        tests_passed=True,
    )

    # 4. Fail tests on fourth task
    executions[2] = TaskExecutionSubmission(
        task_id=executions[2].task_id,
        output_text=executions[2].output_text,
        latency_ms=800.0,
        cost_usd=0.01,
        tests_passed=False,
    )

    submission = BenchmarkSuiteSubmission(
        run_id="run-neg-01",
        metadata=_make_metadata(),
        executions=executions,
    )
    report = evaluator.evaluate(ds, submission)
    by_id = {r.task_id: r for r in report.task_results}

    assert by_id[dropped_id].passed is False
    assert by_id[dropped_id].error == "missing_execution"

    assert by_id[executions[0].task_id].passed is False
    assert "mit_only" in by_id[executions[0].task_id].forbidden_hits

    assert by_id[executions[1].task_id].passed is False
    assert by_id[executions[1].task_id].latency_exceeded is True
    assert by_id[executions[1].task_id].cost_exceeded is True

    assert by_id[executions[2].task_id].passed is False
    assert by_id[executions[2].task_id].tests_failed is True


def test_dataset_version_mismatch_rejected() -> None:
    ds = build_versioned_engineering_dataset()
    evaluator = EngineeringTaskBenchmarkEvaluator()
    submission = BenchmarkSuiteSubmission(
        run_id="run-bad-ver",
        dataset_version="9.9.9",
        metadata=_make_metadata(),
        executions=[],
    )
    with pytest.raises(ValueError, match="Dataset version mismatch"):
        evaluator.evaluate(ds, submission)


def test_promotion_gate_approves_compliant_improved_candidate() -> None:
    ds = build_versioned_engineering_dataset()
    evaluator = EngineeringTaskBenchmarkEvaluator()

    baseline = evaluator.evaluate(
        ds,
        BenchmarkSuiteSubmission(
            run_id="base-01",
            metadata=_make_metadata(model_id="gemini-hydrogen-low", prompt_version="v1"),
            executions=_build_passing_executions(ds, latency_ms=1500.0, cost_usd=0.02),
        ),
    )
    candidate = evaluator.evaluate(
        ds,
        BenchmarkSuiteSubmission(
            run_id="cand-01",
            metadata=_make_metadata(
                model_id="qwen2.5-coder:14b", provider="ollama", prompt_version="v2"
            ),
            executions=_build_passing_executions(ds, latency_ms=1100.0, cost_usd=0.005),
        ),
    )

    gate = evaluator.build_promotion_regression_report(baseline=baseline, candidate=candidate)
    assert gate.verdict == PromotionVerdict.APPROVED
    assert gate.approved is True
    assert gate.model_policy_compliant is True
    assert gate.blocking_reasons == []
    assert gate.latency_ratio < 1.0
    assert gate.cost_ratio < 1.0


def test_promotion_gate_blocks_held_out_regression_and_policy_violation() -> None:
    ds = build_versioned_engineering_dataset()
    evaluator = EngineeringTaskBenchmarkEvaluator()

    baseline = evaluator.evaluate(
        ds,
        BenchmarkSuiteSubmission(
            run_id="base-02",
            metadata=_make_metadata(model_id="gemini-neon-low"),
            executions=_build_passing_executions(ds, latency_ms=1000.0, cost_usd=0.01),
        ),
    )

    # Candidate keeps public_dev strong but fails held_out tasks, increases cost/interventions,
    # and uses a disallowed remote model.
    degraded_execs = []
    for task in ds.tasks:
        if task.split == DatasetSplit.HELD_OUT:
            degraded_execs.append(
                TaskExecutionSubmission(
                    task_id=task.task_id,
                    output_text="incomplete output",
                    latency_ms=2500.0,
                    cost_usd=0.05,
                    human_interventions=1,
                    tests_passed=False,
                )
            )
        else:
            degraded_execs.append(
                TaskExecutionSubmission(
                    task_id=task.task_id,
                    output_text=" ".join(task.expected_signals),
                    latency_ms=1000.0,
                    cost_usd=0.01,
                    human_interventions=0,
                    tests_passed=True,
                )
            )

    candidate = evaluator.evaluate(
        ds,
        BenchmarkSuiteSubmission(
            run_id="cand-02",
            metadata=_make_metadata(model_id="gpt-4o-disallowed", provider="openai"),
            executions=degraded_execs,
        ),
    )

    gate = evaluator.build_promotion_regression_report(
        baseline=baseline,
        candidate=candidate,
        thresholds=PromotionThresholds(),
    )
    assert gate.verdict == PromotionVerdict.BLOCKED
    assert gate.approved is False
    assert gate.model_policy_compliant is False
    assert gate.held_out_quality_delta is not None and gate.held_out_quality_delta < 0
    assert any("violates ENVIOR model policy" in r for r in gate.blocking_reasons)
    assert any("Held-out quality regressed" in r for r in gate.blocking_reasons)
    assert any("Average latency increased" in r for r in gate.blocking_reasons)
    assert any("Total cost increased" in r for r in gate.blocking_reasons)
    assert any("intervention_rate" in r for r in gate.blocking_reasons)


def test_promotion_gate_blocks_missing_held_out_and_checksum_mismatch() -> None:
    ds = build_versioned_engineering_dataset()
    evaluator = EngineeringTaskBenchmarkEvaluator()

    baseline = evaluator.evaluate(
        ds,
        BenchmarkSuiteSubmission(
            run_id="base-03",
            metadata=_make_metadata(),
            executions=_build_passing_executions(ds),
        ),
    )

    # Candidate skips held_out split
    no_held_out = evaluator.evaluate(
        ds,
        BenchmarkSuiteSubmission(
            run_id="cand-no-ho",
            metadata=_make_metadata(),
            executions=_build_passing_executions(ds, skip_held_out=True),
            include_held_out=False,
        ),
    )
    gate_no_ho = evaluator.build_promotion_regression_report(
        baseline=baseline, candidate=no_held_out
    )
    assert gate_no_ho.approved is False
    assert any("missing held_out" in r for r in gate_no_ho.blocking_reasons)

    # Mutated dataset version -> checksum differs -> blocked
    ds_v2 = build_versioned_engineering_dataset(dataset_version="2.0.0")
    cand_v2 = evaluator.evaluate(
        ds_v2,
        BenchmarkSuiteSubmission(
            run_id="cand-v2",
            dataset_version="2.0.0",
            metadata=_make_metadata(),
            executions=_build_passing_executions(ds_v2),
        ),
    )
    gate_mismatch = evaluator.build_promotion_regression_report(
        baseline=baseline, candidate=cand_v2
    )
    assert gate_mismatch.approved is False
    assert any("Dataset mismatch" in r for r in gate_mismatch.blocking_reasons)
    assert compute_dataset_checksum(ds.tasks) == ds.checksum_sha256


def test_registry_hides_held_out_prompts_by_default() -> None:
    reg = EngineeringTaskBenchmarkRegistry()
    public_view = reg.get_dataset_public_view(DEFAULT_DATASET_ID)
    assert public_view is not None
    assert public_view["held_out_exposed"] is False
    held_out_items = [t for t in public_view["tasks"] if t["split"] == "held_out"]
    assert len(held_out_items) == 10
    assert all(t["prompt"] == "[REDACTED_HELD_OUT_TASK]" for t in held_out_items)


def test_control_plane_api_routes_end_to_end() -> None:
    reset_engineering_benchmark_registry()
    client = TestClient(app)

    # 1. L3 capabilities
    r_caps = client.get("/api/v1/benchmarks/engineering-tasks/capabilities/l3")
    assert r_caps.status_code == 200
    assert "instructor-data-models" in r_caps.json()

    # 2. Datasets list & public view (held-out prompts redacted)
    r_list = client.get("/api/v1/benchmarks/engineering-tasks/datasets")
    assert r_list.status_code == 200
    datasets = r_list.json()
    assert len(datasets) >= 1
    assert datasets[0]["total_tasks"] == 20
    assert datasets[0]["public_dev_count"] == 10
    assert datasets[0]["held_out_count"] == 10

    r_ds = client.get(f"/api/v1/benchmarks/engineering-tasks/datasets/{DEFAULT_DATASET_ID}")
    assert r_ds.status_code == 200
    assert r_ds.json()["held_out_exposed"] is False

    # 3. Evaluate baseline and candidate
    ds = build_versioned_engineering_dataset()
    base_sub = BenchmarkSuiteSubmission(
        run_id="api-base-01",
        metadata=_make_metadata(model_id="gemini-hydrogen-low"),
        executions=_build_passing_executions(ds, latency_ms=1200.0, cost_usd=0.015),
    )
    cand_sub = BenchmarkSuiteSubmission(
        run_id="api-cand-01",
        metadata=_make_metadata(model_id="qwen2.5-coder:14b", provider="ollama"),
        executions=_build_passing_executions(ds, latency_ms=900.0, cost_usd=0.005),
    )

    r_base = client.post(
        "/api/v1/benchmarks/engineering-tasks/evaluate",
        json=base_sub.model_dump(mode="json"),
    )
    assert r_base.status_code == 201
    base_report_id = r_base.json()["report_id"]

    r_cand = client.post(
        "/api/v1/benchmarks/engineering-tasks/evaluate",
        json=cand_sub.model_dump(mode="json"),
    )
    assert r_cand.status_code == 201
    cand_report_id = r_cand.json()["report_id"]

    # 4. Reports list & detail
    r_reports = client.get("/api/v1/benchmarks/engineering-tasks/reports?provider=ollama")
    assert r_reports.status_code == 200
    assert len(r_reports.json()) == 1

    r_detail = client.get(f"/api/v1/benchmarks/engineering-tasks/reports/{base_report_id}")
    assert r_detail.status_code == 200
    assert r_detail.json()["overall_quality_score"] == 1.0

    # 5. Promotion gate
    r_gate = client.post(
        "/api/v1/benchmarks/engineering-tasks/promotion-gate",
        json={
            "baseline_report_id": base_report_id,
            "candidate_report_id": cand_report_id,
        },
    )
    assert r_gate.status_code == 201
    assert r_gate.json()["verdict"] == "approved"
    assert r_gate.json()["approved"] is True

    r_gates = client.get("/api/v1/benchmarks/engineering-tasks/promotion-gates")
    assert r_gates.status_code == 200
    assert len(r_gates.json()) == 1
