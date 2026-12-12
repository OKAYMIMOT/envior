"""Benchmark and acceptance plan contracts for the Discovery Network (PR 0.6)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

BENCHMARK_SCHEMA_VERSION = "1.0.0"


class SpecializedSystem(StrEnum):
    FRONTIER = "frontier"
    EVIDENCE = "evidence"
    FAILURE_LAB = "failure_lab"
    PATTERN = "pattern"
    AFTERMATH = "aftermath"
    HUMANITY_ATLAS = "humanity_atlas"
    GHOST = "ghost"


class MetricCategory(StrEnum):
    COST = "cost"
    LATENCY = "latency"
    ACCURACY = "accuracy"
    EVIDENCE_QUALITY = "evidence_quality"
    REPRODUCIBILITY = "reproducibility"


REQUIRED_PILOT_CATEGORIES: frozenset[MetricCategory] = frozenset(MetricCategory)


class ComparisonDirection(StrEnum):
    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"


class MetricDefinition(BaseModel):
    """Measurable, reproducible metric definition with baseline and acceptance threshold."""

    metric_id: str = Field(min_length=2)
    name: str = Field(min_length=2)
    category: MetricCategory
    unit: str = Field(min_length=1)
    direction: ComparisonDirection
    baseline_value: float
    target_threshold: float
    measurement_method: str = Field(min_length=5)
    reproducible: bool = True

    def is_met(self, observed_value: float) -> bool:
        """Return True if observed_value satisfies target_threshold."""
        if self.direction == ComparisonDirection.HIGHER_IS_BETTER:
            return observed_value >= self.target_threshold
        return observed_value <= self.target_threshold


class SystemBenchmarkSpec(BaseModel):
    """Baseline comparison and acceptance metrics for a specialized Discovery system."""

    schema_version: str = BENCHMARK_SCHEMA_VERSION
    system: SpecializedSystem
    benchmark_id: str = Field(min_length=3)
    baseline_name: str = Field(min_length=3)
    dataset_fixture_id: str = Field(min_length=3)
    deterministic_seed: int = Field(default=42, ge=0)
    metrics: list[MetricDefinition] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_unique_metric_ids(self) -> SystemBenchmarkSpec:
        ids = [m.metric_id for m in self.metrics]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate metric_id values are not allowed in a benchmark spec.")
        return self


class EndToEndPilotBenchmark(BaseModel):
    """End-to-end pilot benchmark spanning Discovery Core, specialized systems, and ENVIOR."""

    schema_version: str = BENCHMARK_SCHEMA_VERSION
    pilot_id: str = Field(min_length=3)
    name: str = Field(min_length=3)
    participating_systems: list[SpecializedSystem] = Field(min_length=2)
    scenario_description: str = Field(min_length=10)
    fixture_bundle_version: str = Field(min_length=3)
    deterministic_seed: int = Field(default=42, ge=0)
    metrics: list[MetricDefinition] = Field(min_length=5)

    @model_validator(mode="after")
    def _validate_pilot_coverage(self) -> EndToEndPilotBenchmark:
        ids = [m.metric_id for m in self.metrics]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate metric_id values are not allowed in pilot benchmark.")
        categories = {m.category for m in self.metrics}
        missing = REQUIRED_PILOT_CATEGORIES - categories
        if missing:
            missing_names = ", ".join(sorted(c.value for c in missing))
            raise ValueError(
                f"End-to-end pilot benchmark must cover all required metric categories; "
                f"missing: {missing_names}."
            )
        return self


class BenchmarkMeasurement(BaseModel):
    """Single observed metric measurement from a benchmark run."""

    metric_id: str = Field(min_length=2)
    observed_value: float


class BenchmarkEvaluationResult(BaseModel):
    """Deterministic acceptance evaluation result for a benchmark run."""

    benchmark_id: str
    passed: bool
    failed_metrics: list[str] = Field(default_factory=list)
    missing_metrics: list[str] = Field(default_factory=list)
    summary: str


def evaluate_benchmark_run(
    spec: SystemBenchmarkSpec | EndToEndPilotBenchmark,
    measurements: list[BenchmarkMeasurement],
) -> BenchmarkEvaluationResult:
    """Evaluate observed measurements against a benchmark spec; fails closed on missing metrics."""
    benchmark_id = spec.benchmark_id if isinstance(spec, SystemBenchmarkSpec) else spec.pilot_id
    observed_map = {m.metric_id: m.observed_value for m in measurements}

    missing_metrics: list[str] = []
    failed_metrics: list[str] = []

    for metric in spec.metrics:
        if metric.metric_id not in observed_map:
            missing_metrics.append(metric.metric_id)
            continue
        if not metric.is_met(observed_map[metric.metric_id]):
            failed_metrics.append(metric.metric_id)

    passed = not missing_metrics and not failed_metrics
    if passed:
        summary = f"Benchmark '{benchmark_id}' passed all {len(spec.metrics)} acceptance metrics."
    else:
        summary = (
            f"Benchmark '{benchmark_id}' failed: "
            f"{len(failed_metrics)} threshold violation(s), "
            f"{len(missing_metrics)} missing metric(s)."
        )

    return BenchmarkEvaluationResult(
        benchmark_id=benchmark_id,
        passed=passed,
        failed_metrics=failed_metrics,
        missing_metrics=missing_metrics,
        summary=summary,
    )


CORE_SYSTEM_BENCHMARKS: dict[SpecializedSystem, SystemBenchmarkSpec] = {
    SpecializedSystem.FRONTIER: SystemBenchmarkSpec(
        system=SpecializedSystem.FRONTIER,
        benchmark_id="bench.frontier.v1",
        baseline_name="Manual literature triage + keyword heuristics",
        dataset_fixture_id="fixture.frontier.problem_corpus.v1",
        metrics=[
            MetricDefinition(
                metric_id="frontier.precision_at_10",
                name="Problem candidate precision@10",
                category=MetricCategory.ACCURACY,
                unit="ratio",
                direction=ComparisonDirection.HIGHER_IS_BETTER,
                baseline_value=0.55,
                target_threshold=0.75,
                measurement_method=(
                    "Human-labeled gold corpus precision@10 over top ranked candidates."
                ),
            ),
            MetricDefinition(
                metric_id="frontier.provenance_coverage",
                name="Source provenance coverage",
                category=MetricCategory.EVIDENCE_QUALITY,
                unit="ratio",
                direction=ComparisonDirection.HIGHER_IS_BETTER,
                baseline_value=0.70,
                target_threshold=0.98,
                measurement_method="Fraction of problem claims linked to exact source locators.",
            ),
            MetricDefinition(
                metric_id="frontier.p95_dossier_latency_s",
                name="P95 dossier generation latency",
                category=MetricCategory.LATENCY,
                unit="seconds",
                direction=ComparisonDirection.LOWER_IS_BETTER,
                baseline_value=120.0,
                target_threshold=45.0,
                measurement_method="95th percentile wall-clock seconds per problem dossier.",
            ),
        ],
    ),
    SpecializedSystem.EVIDENCE: SystemBenchmarkSpec(
        system=SpecializedSystem.EVIDENCE,
        benchmark_id="bench.evidence.v1",
        baseline_name="Single-pass BM25 retrieval without citation verification",
        dataset_fixture_id="fixture.evidence.claim_verification.v1",
        metrics=[
            MetricDefinition(
                metric_id="evidence.claim_f1",
                name="Claim verification macro-F1",
                category=MetricCategory.ACCURACY,
                unit="ratio",
                direction=ComparisonDirection.HIGHER_IS_BETTER,
                baseline_value=0.62,
                target_threshold=0.82,
                measurement_method=(
                    "Macro-F1 across supported, contradicted, and insufficient labels."
                ),
            ),
            MetricDefinition(
                metric_id="evidence.citation_traceability",
                name="Exact citation traceability rate",
                category=MetricCategory.EVIDENCE_QUALITY,
                unit="ratio",
                direction=ComparisonDirection.HIGHER_IS_BETTER,
                baseline_value=0.65,
                target_threshold=0.99,
                measurement_method=(
                    "Fraction of verified claims with resolvable source version + span."
                ),
            ),
        ],
    ),
    SpecializedSystem.FAILURE_LAB: SystemBenchmarkSpec(
        system=SpecializedSystem.FAILURE_LAB,
        benchmark_id="bench.failure_lab.v1",
        baseline_name="Unstructured LLM critique without adversarial checklist",
        dataset_fixture_id="fixture.failure_lab.flawed_hypotheses.v1",
        metrics=[
            MetricDefinition(
                metric_id="failure_lab.flaw_recall",
                name="Seeded flaw detection recall",
                category=MetricCategory.ACCURACY,
                unit="ratio",
                direction=ComparisonDirection.HIGHER_IS_BETTER,
                baseline_value=0.50,
                target_threshold=0.80,
                measurement_method=(
                    "Recall on benchmark suite of known methodological and logic flaws."
                ),
            ),
            MetricDefinition(
                metric_id="failure_lab.false_alarm_rate",
                name="False positive challenge rate",
                category=MetricCategory.EVIDENCE_QUALITY,
                unit="ratio",
                direction=ComparisonDirection.LOWER_IS_BETTER,
                baseline_value=0.35,
                target_threshold=0.15,
                measurement_method="Fraction of raised challenges unsupported by fixture evidence.",
            ),
        ],
    ),
    SpecializedSystem.PATTERN: SystemBenchmarkSpec(
        system=SpecializedSystem.PATTERN,
        benchmark_id="bench.pattern.v1",
        baseline_name="Single-domain semantic similarity search",
        dataset_fixture_id="fixture.pattern.cross_domain_analogies.v1",
        metrics=[
            MetricDefinition(
                metric_id="pattern.analogy_precision_at_5",
                name="Cross-domain analogy precision@5",
                category=MetricCategory.ACCURACY,
                unit="ratio",
                direction=ComparisonDirection.HIGHER_IS_BETTER,
                baseline_value=0.40,
                target_threshold=0.70,
                measurement_method=(
                    "Expert-validated structural analogy precision in top 5 matches."
                ),
            ),
            MetricDefinition(
                metric_id="pattern.reproducibility_rate",
                name="Deterministic replay match rate",
                category=MetricCategory.REPRODUCIBILITY,
                unit="ratio",
                direction=ComparisonDirection.HIGHER_IS_BETTER,
                baseline_value=0.75,
                target_threshold=0.95,
                measurement_method=(
                    "Top-5 overlap across repeated runs with fixed seed and fixture."
                ),
            ),
        ],
    ),
    SpecializedSystem.AFTERMATH: SystemBenchmarkSpec(
        system=SpecializedSystem.AFTERMATH,
        benchmark_id="bench.aftermath.v1",
        baseline_name="Static impact checklist without scenario simulation",
        dataset_fixture_id="fixture.aftermath.consequence_scenarios.v1",
        metrics=[
            MetricDefinition(
                metric_id="aftermath.second_order_recall",
                name="Second-order risk recall",
                category=MetricCategory.ACCURACY,
                unit="ratio",
                direction=ComparisonDirection.HIGHER_IS_BETTER,
                baseline_value=0.45,
                target_threshold=0.75,
                measurement_method=(
                    "Recall of documented second-order failure modes in historical cases."
                ),
            ),
            MetricDefinition(
                metric_id="aftermath.simulation_reproducibility",
                name="Seeded simulation determinism",
                category=MetricCategory.REPRODUCIBILITY,
                unit="ratio",
                direction=ComparisonDirection.HIGHER_IS_BETTER,
                baseline_value=0.80,
                target_threshold=1.0,
                measurement_method="Exact output parity across repeated seeded simulation runs.",
            ),
        ],
    ),
    SpecializedSystem.HUMANITY_ATLAS: SystemBenchmarkSpec(
        system=SpecializedSystem.HUMANITY_ATLAS,
        benchmark_id="bench.humanity_atlas.v1",
        baseline_name="Unweighted aggregate public indicator tables",
        dataset_fixture_id="fixture.humanity_atlas.needs_indicators.v1",
        metrics=[
            MetricDefinition(
                metric_id="humanity_atlas.freshness_compliance",
                name="Source freshness & provenance compliance",
                category=MetricCategory.EVIDENCE_QUALITY,
                unit="ratio",
                direction=ComparisonDirection.HIGHER_IS_BETTER,
                baseline_value=0.70,
                target_threshold=0.98,
                measurement_method=(
                    "Fraction of need scores with timestamped, license-valid sources."
                ),
            ),
            MetricDefinition(
                metric_id="humanity_atlas.cost_per_region_usd",
                name="Compute cost per regional profile",
                category=MetricCategory.COST,
                unit="usd",
                direction=ComparisonDirection.LOWER_IS_BETTER,
                baseline_value=2.50,
                target_threshold=0.75,
                measurement_method=(
                    "Total inference + compute USD per generated regional needs profile."
                ),
            ),
        ],
    ),
    SpecializedSystem.GHOST: SystemBenchmarkSpec(
        system=SpecializedSystem.GHOST,
        benchmark_id="bench.ghost.v1",
        baseline_name="Manual workflow interviews without trace mining",
        dataset_fixture_id="fixture.ghost.workflow_traces.v1",
        metrics=[
            MetricDefinition(
                metric_id="ghost.bottleneck_f1",
                name="Workflow bottleneck detection F1",
                category=MetricCategory.ACCURACY,
                unit="ratio",
                direction=ComparisonDirection.HIGHER_IS_BETTER,
                baseline_value=0.55,
                target_threshold=0.80,
                measurement_method=(
                    "F1 against ground-truth bottlenecks in synthetic workflow logs."
                ),
            ),
            MetricDefinition(
                metric_id="ghost.p95_analysis_latency_s",
                name="P95 trace analysis latency",
                category=MetricCategory.LATENCY,
                unit="seconds",
                direction=ComparisonDirection.LOWER_IS_BETTER,
                baseline_value=90.0,
                target_threshold=30.0,
                measurement_method="95th percentile seconds to analyze a 10k-event workflow trace.",
            ),
        ],
    ),
}


END_TO_END_PILOT_BENCHMARK = EndToEndPilotBenchmark(
    pilot_id="pilot.discovery_network.e2e.v1",
    name="Discovery Network End-to-End Pilot (Problem -> Evidence -> Challenge -> ENVIOR POC)",
    participating_systems=[
        SpecializedSystem.FRONTIER,
        SpecializedSystem.EVIDENCE,
        SpecializedSystem.FAILURE_LAB,
        SpecializedSystem.AFTERMATH,
    ],
    scenario_description=(
        "Ingest a fixed multi-source research corpus, discover and rank candidate problems "
        "in FRONTIER, verify claims in EVIDENCE, adversarially challenge hypotheses in "
        "FAILURE_LAB, assess consequences in AFTERMATH, and hand off an approved protocol "
        "to ENVIOR POC Lab for reproducible execution."
    ),
    fixture_bundle_version="pilot-fixtures-2026.1",
    deterministic_seed=42,
    metrics=[
        MetricDefinition(
            metric_id="pilot.cost_per_dossier_usd",
            name="End-to-end cost per verified pilot dossier",
            category=MetricCategory.COST,
            unit="usd",
            direction=ComparisonDirection.LOWER_IS_BETTER,
            baseline_value=15.0,
            target_threshold=5.0,
            measurement_method="Sum of model token and sandbox compute USD across all stages.",
        ),
        MetricDefinition(
            metric_id="pilot.p95_e2e_latency_s",
            name="P95 end-to-end pipeline latency",
            category=MetricCategory.LATENCY,
            unit="seconds",
            direction=ComparisonDirection.LOWER_IS_BETTER,
            baseline_value=600.0,
            target_threshold=180.0,
            measurement_method="95th percentile wall-clock time from ingestion to final verdict.",
        ),
        MetricDefinition(
            metric_id="pilot.hypothesis_decision_accuracy",
            name="End-to-end hypothesis decision accuracy",
            category=MetricCategory.ACCURACY,
            unit="ratio",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.60,
            target_threshold=0.85,
            measurement_method="Agreement with expert panel on validated vs rejected hypotheses.",
        ),
        MetricDefinition(
            metric_id="pilot.evidence_traceability_rate",
            name="End-to-end evidence traceability rate",
            category=MetricCategory.EVIDENCE_QUALITY,
            unit="ratio",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.70,
            target_threshold=0.98,
            measurement_method="Fraction of final dossier claims traced to immutable source spans.",
        ),
        MetricDefinition(
            metric_id="pilot.run_reproducibility_rate",
            name="End-to-end reproducible run rate",
            category=MetricCategory.REPRODUCIBILITY,
            unit="ratio",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.75,
            target_threshold=0.95,
            measurement_method=(
                "Fraction of repeated seeded runs yielding identical accept/reject verdicts."
            ),
        ),
    ],
)
