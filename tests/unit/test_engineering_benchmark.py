"""Unit tests for PR 22.5 — Engineering benchmark."""

from __future__ import annotations

from pathlib import Path

from packages.benchmarks.engineering import (
    EngineeringBenchmarkCase,
    EngineeringBenchmarkPrediction,
    EngineeringBenchmarkRunner,
    evaluate_engineering_case,
)
from packages.benchmarks.harness import RunHistoryStore


def _sample_case() -> EngineeringBenchmarkCase:
    return EngineeringBenchmarkCase(
        case_id="eng-001",
        repo_name="envior-sample-service",
        expected_components=("api", "models", "worker"),
        expected_reused_capabilities=(
            "instructor-container-blueprint",
            "instructor-data-models",
            "instructor-api-subsystem",
        ),
        expected_plan_steps=("analyze", "reuse", "assemble", "verify"),
        expected_assembled_subsystems=("api-router", "data-layer"),
    )


def test_evaluate_engineering_case_passes_with_full_reuse() -> None:
    case = _sample_case()
    prediction = EngineeringBenchmarkPrediction(
        case_id="eng-001",
        detected_components=("api", "models", "worker"),
        reused_capabilities=(
            "instructor-container-blueprint",
            "instructor-data-models",
            "instructor-api-subsystem",
        ),
        planned_steps=("analyze", "reuse", "assemble", "verify"),
        assembled_subsystems=("api-router", "data-layer"),
        build_passed=True,
        tests_passed=True,
        test_pass_rate=1.0,
    )

    outcome = evaluate_engineering_case(case, prediction)
    assert outcome.status == "passed"
    assert outcome.repo_analysis_score == 1.0
    assert outcome.reuse_rate == 1.0
    assert outcome.planning_score == 1.0
    assert outcome.assembly_score == 1.0
    assert outcome.build_quality_score == 1.0
    assert outcome.issues == ()


def test_evaluate_engineering_case_surfaces_failures() -> None:
    case = _sample_case()
    prediction = EngineeringBenchmarkPrediction(
        case_id="eng-001",
        detected_components=("api",),
        reused_capabilities=(),
        planned_steps=("analyze",),
        assembled_subsystems=("api-router",),
        build_passed=False,
        tests_passed=False,
    )

    outcome = evaluate_engineering_case(case, prediction)
    assert outcome.status == "failed"
    assert "build failed" in outcome.issues
    assert "tests failed" in outcome.issues
    assert outcome.reuse_rate == 0.0
    assert outcome.build_quality_score == 0.0


def test_evaluate_engineering_case_surfaces_inconclusive_state() -> None:
    case = _sample_case()
    prediction = EngineeringBenchmarkPrediction(
        case_id="eng-001",
        detected_components=("api", "models", "worker"),
        reused_capabilities=(
            "instructor-container-blueprint",
            "instructor-data-models",
            "instructor-api-subsystem",
        ),
        planned_steps=("analyze", "reuse", "assemble", "verify"),
        assembled_subsystems=("api-router", "data-layer"),
        build_passed=None,
        tests_passed=None,
    )

    outcome = evaluate_engineering_case(case, prediction)
    assert outcome.status == "inconclusive"
    assert "build_passed is None (inconclusive)" in outcome.issues
    assert "tests_passed is None (inconclusive)" in outcome.issues


def test_engineering_benchmark_runner_persists_run(tmp_path: Path) -> None:
    case = _sample_case()
    store = RunHistoryStore(tmp_path / "runs")
    runner = EngineeringBenchmarkRunner(cases=(case,), history_store=store)

    predictions = {
        "eng-001": EngineeringBenchmarkPrediction(
            case_id="eng-001",
            detected_components=("api", "models", "worker"),
            reused_capabilities=(
                "instructor-container-blueprint",
                "instructor-data-models",
                "instructor-api-subsystem",
            ),
            planned_steps=("analyze", "reuse", "assemble", "verify"),
            assembled_subsystems=("api-router", "data-layer"),
            build_passed=True,
            tests_passed=True,
        )
    }

    run = runner.run(predictions=predictions)
    assert run.suite_name == "engineering-benchmark"
    assert run.passed is True
    assert len(run.results) == 1
    assert run.results[0].raw_output["status"] == "passed"
    assert len(store.list_runs("engineering-benchmark")) == 1
