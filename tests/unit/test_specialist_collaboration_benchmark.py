"""Unit tests for PR 22.4 — Specialist collaboration benchmark."""

from __future__ import annotations

from packages.benchmarks import BenchmarkFixture
from packages.benchmarks.specialist_collaboration import (
    HandoffEnvelope,
    SpecialistDomain,
    build_specialist_collaboration_suite,
    evaluate_handoff,
    run_specialist_collaboration_benchmark,
)


def test_specialist_collaboration_benchmark_passes_all_domains() -> None:
    run = run_specialist_collaboration_benchmark(seed=42)

    assert run.suite_id == "specialist-collaboration-v1"
    assert len(run.results) == 4
    assert all(result.passed for result in run.results)
    assert run.aggregate_score == 1.0


def test_evaluate_handoff_partial_artifacts_and_unacknowledged() -> None:
    envelope = HandoffEnvelope(
        handoff_id="ho-partial-1",
        source_specialist="workflow",
        target_specialist=SpecialistDomain.PATTERN,
        required_artifacts=["a", "b"],
        provided_artifacts=["a"],
        expected_context_keys=["k1", "k2"],
        context_keys=["k1"],
        acknowledged=False,
    )

    metrics = evaluate_handoff(envelope)
    assert metrics["artifact_completeness"] == 0.5
    assert metrics["context_preservation"] == 0.5
    assert metrics["handoff_acknowledged"] == 0.0


def test_specialist_collaboration_benchmark_detects_failed_handoff() -> None:
    failing_fixture = BenchmarkFixture(
        fixture_id="collab-fail-01",
        name="Incomplete Failure Lab handoff",
        domain="failure_lab",
        input_data={
            "handoffs": [
                {
                    "handoff_id": "ho-fl-fail",
                    "source_specialist": "consequence",
                    "target_specialist": SpecialistDomain.FAILURE_LAB.value,
                    "required_artifacts": ["failure_hypotheses", "adversarial_cases"],
                    "provided_artifacts": ["failure_hypotheses"],
                    "expected_context_keys": ["severity_threshold"],
                    "context_keys": [],
                    "acknowledged": False,
                }
            ]
        },
        expected_output={"domains": [SpecialistDomain.FAILURE_LAB.value]},
    )

    suite = build_specialist_collaboration_suite(fixtures=[failing_fixture])
    run = run_specialist_collaboration_benchmark(suite=suite, seed=7)

    assert len(run.results) == 1
    assert run.results[0].passed is False
    assert run.results[0].metrics["artifact_completeness"] == 0.5
    assert run.results[0].metrics["context_preservation"] == 0.0
    assert run.results[0].metrics["handoff_acknowledged"] == 0.0


def test_specialist_collaboration_benchmark_empty_handoffs() -> None:
    empty_fixture = BenchmarkFixture(
        fixture_id="collab-empty-01",
        name="Empty handoffs",
        domain="workflow",
        input_data={"handoffs": []},
        expected_output={"domains": [SpecialistDomain.WORKFLOW.value]},
    )

    suite = build_specialist_collaboration_suite(fixtures=[empty_fixture])
    run = run_specialist_collaboration_benchmark(suite=suite, seed=1)

    assert len(run.results) == 1
    assert run.results[0].passed is False
    assert run.results[0].score == 0.0


def test_specialist_collaboration_benchmark_is_reproducible() -> None:
    run1 = run_specialist_collaboration_benchmark(seed=99)
    run2 = run_specialist_collaboration_benchmark(seed=99)

    assert run1.aggregate_score == run2.aggregate_score
    assert [r.metrics for r in run1.results] == [r.metrics for r in run2.results]
