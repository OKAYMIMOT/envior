"""Unit tests for PR 18.6 — Experiment Lab."""

from __future__ import annotations

import pytest

from packages.foundry_ui.experiment_lab import (
    ExperimentKind,
    ExperimentLabService,
    ExperimentStatus,
    ExperimentVariant,
    MetricSample,
)


def _make_service_with_experiment() -> ExperimentLabService:
    svc = ExperimentLabService()
    svc.create_experiment(
        experiment_id="exp-1",
        title="Qdrant vs In-Memory Latency Benchmark",
        kind=ExperimentKind.BENCHMARK,
        hypothesis="Qdrant HNSW reduces p95 query latency below 20ms",
        provenance_ref="commit:abc123",
        variants=[
            ExperimentVariant(variant_id="v-base", name="In-Memory"),
            ExperimentVariant(variant_id="v-cand", name="Qdrant HNSW"),
        ],
    )
    return svc


def test_create_and_list_experiments() -> None:
    svc = _make_service_with_experiment()
    svc.create_experiment(
        experiment_id="exp-2",
        title="Isolated Sandbox Test",
        kind=ExperimentKind.ISOLATED_TEST,
    )

    assert len(svc.list_experiments()) == 2
    assert len(svc.list_experiments(kind=ExperimentKind.BENCHMARK)) == 1
    assert len(svc.list_experiments(status=ExperimentStatus.PENDING)) == 2
    assert svc.get_experiment("exp-1") is not None
    assert svc.get_experiment("missing") is None

    with pytest.raises(ValueError):
        svc.create_experiment(
            experiment_id="exp-1",
            title="Duplicate",
            kind=ExperimentKind.BENCHMARK,
        )


def test_experiment_lifecycle_controls() -> None:
    svc = _make_service_with_experiment()

    rec = svc.start_experiment("exp-1", sandbox_id="sbx-42")
    assert rec.status == ExperimentStatus.RUNNING
    assert rec.sandbox_id == "sbx-42"

    rec = svc.pause_experiment("exp-1")
    assert rec.status == ExperimentStatus.PAUSED

    rec = svc.resume_experiment("exp-1")
    assert rec.status == ExperimentStatus.RUNNING

    rec = svc.complete_experiment("exp-1")
    assert rec.status == ExperimentStatus.COMPLETED

    with pytest.raises(ValueError):
        svc.cancel_experiment("exp-1")


def test_experiment_cancel_and_fail() -> None:
    svc = _make_service_with_experiment()
    svc.start_experiment("exp-1")
    rec = svc.cancel_experiment("exp-1")
    assert rec.status == ExperimentStatus.CANCELLED

    svc.create_experiment(
        experiment_id="exp-fail",
        title="Failing Controlled Experiment",
        kind=ExperimentKind.CONTROLLED_EXPERIMENT,
    )
    svc.start_experiment("exp-fail")
    failed = svc.complete_experiment("exp-fail", failed=True)
    assert failed.status == ExperimentStatus.FAILED


def test_record_variant_and_compare() -> None:
    svc = _make_service_with_experiment()
    svc.start_experiment("exp-1")

    svc.record_variant_result(
        "exp-1",
        "v-base",
        metrics=[MetricSample(name="p95_ms", value=45.0, unit="ms", uncertainty=2.5)],
        passed=True,
    )
    svc.record_variant_result(
        "exp-1",
        "v-cand",
        metrics=[MetricSample(name="p95_ms", value=14.0, unit="ms", uncertainty=1.2)],
        passed=True,
    )

    comp_lower_better = svc.compare_variants(
        "exp-1", "v-base", "v-cand", higher_is_better=False
    )
    assert comp_lower_better.metric_deltas["p95_ms"] == pytest.approx(-31.0)
    assert comp_lower_better.winner_variant_id == "v-cand"

    comp_higher_better = svc.compare_variants(
        "exp-1", "v-base", "v-cand", higher_is_better=True
    )
    assert comp_higher_better.winner_variant_id == "v-base"
