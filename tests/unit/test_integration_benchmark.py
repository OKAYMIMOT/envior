"""Unit tests for the Discovery-to-ENVIOR integration benchmark (PR 22.6)."""

from __future__ import annotations

from packages.envior_integration.benchmark import (
    _eval_contracts,
    _eval_job_state,
    _eval_permissions,
    _eval_traceability,
    run_integration_benchmark,
)


def test_integration_benchmark_contracts() -> None:
    case = _eval_contracts()
    assert case.passed is True
    assert case.score == 1.0
    assert case.category == "contracts"


def test_integration_benchmark_permissions() -> None:
    case = _eval_permissions()
    assert case.passed is True
    assert case.score == 1.0
    assert case.category == "permissions"
    assert case.metrics["audit_events"] >= 1.0


def test_integration_benchmark_job_state() -> None:
    case = _eval_job_state()
    assert case.passed is True
    assert case.score == 1.0
    assert case.category == "job_state"


def test_integration_benchmark_traceability() -> None:
    case = _eval_traceability()
    assert case.passed is True
    assert case.score == 1.0
    assert case.category == "traceability"


def test_run_integration_benchmark_suite() -> None:
    run = run_integration_benchmark(run_id="test-run-22-6")
    assert run.run_id == "test-run-22-6"
    assert run.suite_id == "envior-integration-v1"
    assert run.passed is True
    assert run.aggregate_score == 1.0
    assert len(run.results) == 4
    assert all(r.passed for r in run.results)
