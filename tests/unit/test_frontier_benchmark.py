"""Unit tests for FRONTIER benchmark and pilot evaluation (PR 2.10)."""

from packages.frontier.benchmark import (
    BenchmarkCandidate,
    BenchmarkSourceKind,
    BenchmarkSystemOutput,
    BenchmarkThresholds,
    FrontierBenchmarkRunner,
    build_default_benchmark_dataset,
    evaluate_system_output,
)


def test_default_benchmark_dataset_contains_real_and_synthetic_controls() -> None:
    dataset = build_default_benchmark_dataset()
    real_items = [c for c in dataset if c.source_kind == BenchmarkSourceKind.REAL_PUBLIC]
    synthetic_items = [c for c in dataset if c.source_kind == BenchmarkSourceKind.SYNTHETIC_CONTROL]

    assert len(real_items) >= 3
    assert len(synthetic_items) >= 2
    assert any(not c.is_valid_problem for c in synthetic_items)


def test_frontier_outperforms_baseline_and_passes_quality_gate() -> None:
    dataset = build_default_benchmark_dataset()
    valid_items = [c for c in dataset if c.is_valid_problem]

    frontier_output = BenchmarkSystemOutput(
        system_name="frontier",
        candidates=valid_items,
    )
    baseline_output = BenchmarkSystemOutput(
        system_name="conventional_ai_baseline",
        candidates=dataset,  # includes invalid synthetic controls & unsupported claims
    )
    human_sample = BenchmarkSystemOutput(
        system_name="human_reviewed_sample",
        candidates=valid_items[:3],
    )

    report = FrontierBenchmarkRunner().run_benchmark(
        frontier_output=frontier_output,
        baseline_output=baseline_output,
        ground_truth=dataset,
        human_sample=human_sample,
        top_k=5,
    )

    assert report.quality_gate_passed is True
    assert report.frontier_outperforms_baseline is True
    assert report.frontier_metrics.high_ranked_precision == 1.0
    assert report.frontier_metrics.evidence_traceability == 1.0
    assert report.frontier_metrics.unsupported_claim_rate == 0.0
    assert report.frontier_metrics.coverage == 1.0
    assert report.baseline_metrics.high_ranked_precision < 1.0
    assert report.human_sample_metrics is not None
    assert "PASSED" in report.summary


def test_ten_problems_target_fails_when_quality_thresholds_unmet() -> None:
    dataset = build_default_benchmark_dataset()
    # 10 candidates, but all lack evidence and have unsupported claims
    low_quality_ten = [
        BenchmarkCandidate(
            candidate_id=f"lq-{i}",
            title=f"Low quality problem {i}",
            domain="general",
            source_kind=BenchmarkSourceKind.SYNTHETIC_CONTROL,
            is_valid_problem=False,
            rank=i,
            claims=[f"Unsupported claim {i}"],
            supported_claims=[],
            evidence_ids=[],
        )
        for i in range(1, 11)
    ]

    metrics = evaluate_system_output(
        BenchmarkSystemOutput(system_name="noisy_ten", candidates=low_quality_ten),
        ground_truth=dataset,
        thresholds=BenchmarkThresholds(),
        top_k=5,
    )

    assert metrics.total_candidates == 10
    assert metrics.thresholds_met is False
    assert len(metrics.failed_thresholds) >= 3
