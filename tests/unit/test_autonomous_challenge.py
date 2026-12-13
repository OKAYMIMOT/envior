"""Unit tests for PR 22.7 — Full autonomous challenge benchmark."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.benchmarks.autonomous_challenge import (
    ChallengeStatus,
    evaluate_autonomous_challenge,
    run_autonomous_challenge,
)
from packages.benchmarks.harness import RunHistoryStore
from packages.benchmarks.models import BenchmarkFixture


def test_autonomous_challenge_passes_and_emits_learning_records(tmp_path: Path) -> None:
    store = RunHistoryStore(storage_path=tmp_path / "runs.json")
    run = run_autonomous_challenge(store=store, seed=227)

    assert run.passed is True
    assert run.aggregate_score == 1.0
    assert len(run.results) == 2

    for case in run.results:
        assert case.passed is True
        assert case.raw_output is not None
        assert case.raw_output["status"] == ChallengeStatus.VERIFIED.value
        lr = case.raw_output["learning_record"]
        assert lr["build_verified"] is True
        assert lr["test_pass_rate"] == 1.0
        assert lr["data_classification"] == "public_synthetic"
        assert len(lr["reused_capabilities"]) == len(lr["discovered_requirements"])

    assert len(store.list_runs(suite_id="pr-22.7-autonomous-challenge")) == 1


def test_autonomous_challenge_is_reproducible() -> None:
    run_a = run_autonomous_challenge(seed=227)
    run_b = run_autonomous_challenge(seed=227)

    assert run_a.aggregate_score == run_b.aggregate_score
    assert [r.metrics for r in run_a.results] == [r.metrics for r in run_b.results]


def test_failed_and_inconclusive_tests_remain_visible() -> None:
    fixtures = [
        BenchmarkFixture(
            fixture_id="challenge-failing-tests",
            name="Failing Test Case",
            domain="testing",
            input_data={
                "data_classification": "public_synthetic",
                "problem_statement": "Verify failing tests stay visible.",
                "required_capabilities": ["instructor-data-models"],
                "simulated_test_total": 4,
                "simulated_test_passed": 2,
                "build_succeeds": True,
            },
        ),
        BenchmarkFixture(
            fixture_id="challenge-inconclusive-tests",
            name="Inconclusive Test Case",
            domain="testing",
            input_data={
                "data_classification": "public_synthetic",
                "problem_statement": "Verify zero-test runs stay inconclusive.",
                "required_capabilities": ["instructor-data-models"],
                "simulated_test_total": 0,
                "simulated_test_passed": 0,
                "build_succeeds": True,
            },
        ),
    ]

    run = run_autonomous_challenge(fixtures=fixtures, seed=227)
    assert run.passed is False

    by_id = {r.fixture_id: r for r in run.results}
    assert by_id["challenge-failing-tests"].passed is False
    assert by_id["challenge-failing-tests"].raw_output["status"] == ChallengeStatus.FAILED.value
    assert by_id["challenge-failing-tests"].raw_output["learning_record"]["limitations"]

    assert by_id["challenge-inconclusive-tests"].passed is False
    assert (
        by_id["challenge-inconclusive-tests"].raw_output["status"]
        == ChallengeStatus.INCONCLUSIVE.value
    )
    assert by_id["challenge-inconclusive-tests"].raw_output["learning_record"]["limitations"]


def test_rejects_non_public_synthetic_data() -> None:
    fixture = BenchmarkFixture(
        fixture_id="challenge-private-pii",
        name="Disallowed Private Data",
        domain="governance",
        input_data={
            "data_classification": "restricted_pii",
            "problem_statement": "Should be rejected.",
            "required_capabilities": ["instructor-data-models"],
        },
    )
    with pytest.raises(ValueError, match="public/synthetic"):
        evaluate_autonomous_challenge(fixture, seed=227)
