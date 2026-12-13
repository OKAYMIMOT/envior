"""Unit tests for PR 7.5 — Reproducibility harness."""

import pytest

from packages.failure_lab.reproducibility_harness import (
    EvaluationSnapshot,
    ReproducibilityHarness,
)
from packages.failure_lab.reproduction_check import ReproductionStatus


def test_exact_reproduction_from_stored_snapshot():
    harness = ReproducibilityHarness()
    snapshot = EvaluationSnapshot(
        snapshot_id="eval-1",
        name="latency-score",
        inputs={"samples": [10, 20, 30]},
        versions={"model": "v1.2.0", "dataset": "2026-12"},
        configuration={"threshold": 0.95, "mode": "strict"},
        expected_output={"mean": 20.0},
        runner=lambda inp: {"mean": sum(inp["samples"]) / len(inp["samples"])},
    )
    harness.register(snapshot)

    report = harness.rerun(
        "eval-1",
        current_versions={"model": "v1.2.0", "dataset": "2026-12"},
        current_configuration={"threshold": 0.95, "mode": "strict"},
    )

    assert report.status == ReproductionStatus.MATCHED
    assert report.is_reproducible is True
    assert report.reproduced_output == {"mean": 20.0}
    assert report.output_diff.matched is True
    assert report.version_diffs == []
    assert report.config_diffs == []
    assert report.explanations == []


def test_reproduction_explains_output_version_and_config_differences():
    harness = ReproducibilityHarness()
    snapshot = EvaluationSnapshot(
        snapshot_id="eval-2",
        name="accuracy-eval",
        inputs={"correct": 8, "total": 10},
        versions={"evaluator": "1.0.0"},
        configuration={"seed": 42},
        expected_output={"accuracy": 0.8},
        runner=lambda inp: {"accuracy": (inp["correct"] - 1) / inp["total"]},
    )
    harness.register(snapshot)

    report = harness.rerun(
        "eval-2",
        current_versions={"evaluator": "1.1.0"},
        current_configuration={"seed": 99},
    )

    assert report.status == ReproductionStatus.MISMATCHED
    assert report.is_reproducible is False
    assert len(report.version_diffs) == 1
    assert len(report.config_diffs) == 1
    assert len(report.output_diff.differences) == 1

    categories = {exp.category for exp in report.explanations}
    assert categories == {"version_drift", "config_drift", "output_mismatch"}


def test_reproduction_denied_snapshot_explains_permission():
    harness = ReproducibilityHarness()
    snapshot = EvaluationSnapshot(
        snapshot_id="eval-denied",
        name="restricted-eval",
        inputs={"x": 1},
        versions={"app": "1.0"},
        configuration={},
        expected_output=1,
        permitted=False,
        runner=lambda inp: inp["x"],
    )
    harness.register(snapshot)

    report = harness.rerun("eval-denied")

    assert report.status == ReproductionStatus.DENIED
    assert report.is_reproducible is False
    assert len(report.explanations) == 1
    assert report.explanations[0].category == "permission_denied"


def test_reproduction_execution_error_is_explained():
    harness = ReproducibilityHarness()
    snapshot = EvaluationSnapshot(
        snapshot_id="eval-err",
        name="broken-eval",
        inputs={"x": 0},
        versions={"app": "1.0"},
        configuration={},
        expected_output=1,
        runner=lambda inp: 1 / inp["x"],
    )
    harness.register(snapshot)

    report = harness.rerun("eval-err")

    assert report.status == ReproductionStatus.ERROR
    assert report.is_reproducible is False
    assert report.error is not None
    assert any(exp.category == "execution_error" for exp in report.explanations)


def test_unknown_snapshot_raises_key_error():
    harness = ReproducibilityHarness()
    with pytest.raises(KeyError, match="Unknown evaluation snapshot"):
        harness.rerun("missing-id")
