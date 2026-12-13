"""Discovery benchmark for PR 22.2: source quality, signal detection, problem validation, and dossier quality."""

from __future__ import annotations

from pydantic import BaseModel, Field

from packages.discovery_contracts.benchmarks import (
    BenchmarkEvaluationResult,
    BenchmarkMeasurement,
    ComparisonDirection,
    MetricCategory,
    MetricDefinition,
    SpecializedSystem,
    SystemBenchmarkSpec,
    evaluate_benchmark_run,
)

DISCOVERY_BENCHMARK_SPEC = SystemBenchmarkSpec(
    system=SpecializedSystem.FRONTIER,
    benchmark_id="discovery.benchmark.v1",
    baseline_name="unfiltered_keyword_discovery",
    dataset_fixture_id="discovery_benchmark_fixtures_v1",
    deterministic_seed=42,
    metrics=[
        MetricDefinition(
            metric_id="discovery.source_quality_score",
            name="Source Quality Score",
            category=MetricCategory.EVIDENCE_QUALITY,
            unit="ratio",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.55,
            target_threshold=0.80,
            measurement_method="Mean source_quality_score across benchmark samples.",
        ),
        MetricDefinition(
            metric_id="discovery.signal_detection_f1",
            name="Signal Detection F1",
            category=MetricCategory.ACCURACY,
            unit="f1",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.50,
            target_threshold=0.75,
            measurement_method="Harmonic mean of signal precision and recall across samples.",
        ),
        MetricDefinition(
            metric_id="discovery.problem_validation_accuracy",
            name="Problem Validation Accuracy",
            category=MetricCategory.ACCURACY,
            unit="ratio",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.60,
            target_threshold=0.80,
            measurement_method="Fraction of samples where predicted_valid_problem matches expected_valid_problem.",
        ),
        MetricDefinition(
            metric_id="discovery.dossier_quality_score",
            name="Dossier Quality Score",
            category=MetricCategory.REPRODUCIBILITY,
            unit="ratio",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.50,
            target_threshold=0.85,
            measurement_method="Mean dossier completeness and provenance score across valid problem dossiers.",
        ),
    ],
)


class DiscoveryBenchmarkSample(BaseModel):
    """Single fixture sample for evaluating discovery quality."""

    sample_id: str = Field(min_length=2)
    domain: str = Field(min_length=2)
    source_quality_score: float = Field(ge=0.0, le=1.0)
    expected_signals: list[str] = Field(default_factory=list)
    detected_signals: list[str] = Field(default_factory=list)
    expected_valid_problem: bool
    predicted_valid_problem: bool
    dossier_completeness: float = Field(ge=0.0, le=1.0)
    dossier_provenance_coverage: float = Field(ge=0.0, le=1.0)


class DiscoveryBenchmarkReport(BaseModel):
    """Aggregated report for PR 22.2 Discovery benchmark."""

    benchmark_id: str
    sample_count: int
    source_quality_score: float = Field(ge=0.0, le=1.0)
    signal_detection_f1: float = Field(ge=0.0, le=1.0)
    problem_validation_accuracy: float = Field(ge=0.0, le=1.0)
    dossier_quality_score: float = Field(ge=0.0, le=1.0)
    evaluation: BenchmarkEvaluationResult
    passed: bool


def _compute_signal_f1(samples: list[DiscoveryBenchmarkSample]) -> float:
    tp = 0
    fp = 0
    fn = 0
    for sample in samples:
        expected = set(sample.expected_signals)
        detected = set(sample.detected_signals)
        tp += len(expected & detected)
        fp += len(detected - expected)
        fn += len(expected - detected)
    if tp == 0:
        return 0.0
    precision = tp / (tp + fp)
    recall = tp / (tp + fn)
    return (2 * precision * recall) / (precision + recall)


def evaluate_discovery_benchmark(
    samples: list[DiscoveryBenchmarkSample],
    spec: SystemBenchmarkSpec = DISCOVERY_BENCHMARK_SPEC,
) -> DiscoveryBenchmarkReport:
    """Evaluate discovery samples against source, signal, validation, and dossier thresholds."""
    if not samples:
        evaluation = evaluate_benchmark_run(spec, [])
        return DiscoveryBenchmarkReport(
            benchmark_id=spec.benchmark_id,
            sample_count=0,
            source_quality_score=0.0,
            signal_detection_f1=0.0,
            problem_validation_accuracy=0.0,
            dossier_quality_score=0.0,
            evaluation=evaluation,
            passed=False,
        )

    n = len(samples)
    source_quality = sum(s.source_quality_score for s in samples) / n
    signal_f1 = _compute_signal_f1(samples)
    validation_acc = (
        sum(1 for s in samples if s.predicted_valid_problem == s.expected_valid_problem) / n
    )
    dossier_quality = (
        sum((s.dossier_completeness + s.dossier_provenance_coverage) / 2.0 for s in samples) / n
    )

    measurements = [
        BenchmarkMeasurement(
            metric_id="discovery.source_quality_score",
            observed_value=round(source_quality, 4),
        ),
        BenchmarkMeasurement(
            metric_id="discovery.signal_detection_f1",
            observed_value=round(signal_f1, 4),
        ),
        BenchmarkMeasurement(
            metric_id="discovery.problem_validation_accuracy",
            observed_value=round(validation_acc, 4),
        ),
        BenchmarkMeasurement(
            metric_id="discovery.dossier_quality_score",
            observed_value=round(dossier_quality, 4),
        ),
    ]
    evaluation = evaluate_benchmark_run(spec, measurements)

    return DiscoveryBenchmarkReport(
        benchmark_id=spec.benchmark_id,
        sample_count=n,
        source_quality_score=round(source_quality, 4),
        signal_detection_f1=round(signal_f1, 4),
        problem_validation_accuracy=round(validation_acc, 4),
        dossier_quality_score=round(dossier_quality, 4),
        evaluation=evaluation,
        passed=evaluation.passed,
    )


def build_default_discovery_benchmark_samples() -> list[DiscoveryBenchmarkSample]:
    """Return deterministic fixture samples covering all 4 discovery benchmark dimensions."""
    return [
        DiscoveryBenchmarkSample(
            sample_id="disc-001",
            domain="supply_chain",
            source_quality_score=0.92,
            expected_signals=["port_congestion", "lead_time_spike"],
            detected_signals=["port_congestion", "lead_time_spike"],
            expected_valid_problem=True,
            predicted_valid_problem=True,
            dossier_completeness=0.95,
            dossier_provenance_coverage=0.98,
        ),
        DiscoveryBenchmarkSample(
            sample_id="disc-002",
            domain="clinical_ops",
            source_quality_score=0.88,
            expected_signals=["discharge_delay", "bed_turnover_bottleneck"],
            detected_signals=["discharge_delay", "bed_turnover_bottleneck"],
            expected_valid_problem=True,
            predicted_valid_problem=True,
            dossier_completeness=0.90,
            dossier_provenance_coverage=0.94,
        ),
        DiscoveryBenchmarkSample(
            sample_id="disc-003",
            domain="synthetic_noise",
            source_quality_score=0.82,
            expected_signals=[],
            detected_signals=[],
            expected_valid_problem=False,
            predicted_valid_problem=False,
            dossier_completeness=0.85,
            dossier_provenance_coverage=0.90,
        ),
    ]
