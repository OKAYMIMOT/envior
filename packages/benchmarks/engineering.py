"""Engineering benchmark for repository analysis, reuse, planning, assembly, and build quality (PR 22.5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from packages.benchmarks.harness import BenchmarkHarness, BenchmarkSuite, RunHistoryStore
from packages.benchmarks.models import (
    BenchmarkFixture,
    BenchmarkRun,
    ScoringDirection,
    ScoringRule,
)


def _ratio_overlap(expected: tuple[str, ...], actual: tuple[str, ...]) -> float:
    """Return recall-style overlap ratio in [0.0, 1.0]; 1.0 if both are empty."""
    if not expected:
        return 1.0 if not actual else 0.0
    expected_set = set(expected)
    actual_set = set(actual)
    return len(expected_set & actual_set) / len(expected_set)


@dataclass(frozen=True)
class EngineeringBenchmarkCase:
    """Ground-truth case for evaluating ENVIOR engineering quality."""

    case_id: str
    repo_name: str
    expected_components: tuple[str, ...]
    expected_reused_capabilities: tuple[str, ...]
    expected_plan_steps: tuple[str, ...]
    expected_assembled_subsystems: tuple[str, ...]
    require_build_pass: bool = True
    require_tests_pass: bool = True


@dataclass(frozen=True)
class EngineeringBenchmarkPrediction:
    """Observed engineering output for a single benchmark case."""

    case_id: str
    detected_components: tuple[str, ...] = ()
    reused_capabilities: tuple[str, ...] = ()
    planned_steps: tuple[str, ...] = ()
    assembled_subsystems: tuple[str, ...] = ()
    build_passed: bool | None = None
    tests_passed: bool | None = None
    test_pass_rate: float | None = None
    notes: str = ""


@dataclass(frozen=True)
class EngineeringCaseOutcome:
    """Detailed outcome for a single engineering benchmark case."""

    case_id: str
    status: str  # "passed", "failed", or "inconclusive"
    repo_analysis_score: float
    reuse_rate: float
    planning_score: float
    assembly_score: float
    build_quality_score: float
    issues: tuple[str, ...] = field(default_factory=tuple)


ENGINEERING_SCORING_RULES: tuple[ScoringRule, ...] = (
    ScoringRule(
        metric_id="repo_analysis_score",
        name="Repository Analysis Score",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        weight=1.0,
        threshold=0.7,
    ),
    ScoringRule(
        metric_id="reuse_rate",
        name="Capability Reuse Rate",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        weight=1.0,
        threshold=0.7,
    ),
    ScoringRule(
        metric_id="planning_score",
        name="Planning Quality Score",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        weight=1.0,
        threshold=0.7,
    ),
    ScoringRule(
        metric_id="assembly_score",
        name="Assembly Quality Score",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        weight=1.0,
        threshold=0.7,
    ),
    ScoringRule(
        metric_id="build_quality_score",
        name="Build Quality Score",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        weight=1.5,
        threshold=0.8,
    ),
)


def evaluate_engineering_case(
    case: EngineeringBenchmarkCase,
    prediction: EngineeringBenchmarkPrediction,
) -> EngineeringCaseOutcome:
    """Evaluate a single engineering benchmark case without hiding failures or inconclusive states."""
    repo_analysis_score = _ratio_overlap(case.expected_components, prediction.detected_components)
    reuse_rate = _ratio_overlap(case.expected_reused_capabilities, prediction.reused_capabilities)
    planning_score = _ratio_overlap(case.expected_plan_steps, prediction.planned_steps)
    assembly_score = _ratio_overlap(
        case.expected_assembled_subsystems, prediction.assembled_subsystems
    )

    issues: list[str] = []
    inconclusive = False

    if case.require_build_pass and prediction.build_passed is None:
        inconclusive = True
        issues.append("build_passed is None (inconclusive)")
    elif case.require_build_pass and prediction.build_passed is False:
        issues.append("build failed")

    if case.require_tests_pass and prediction.tests_passed is None:
        inconclusive = True
        issues.append("tests_passed is None (inconclusive)")
    elif case.require_tests_pass and prediction.tests_passed is False:
        issues.append("tests failed")

    if inconclusive:
        build_quality_score = 0.0
    else:
        build_ok = 1.0 if (not case.require_build_pass or prediction.build_passed) else 0.0
        if prediction.test_pass_rate is not None:
            test_ok = max(0.0, min(1.0, prediction.test_pass_rate))
        else:
            test_ok = 1.0 if (not case.require_tests_pass or prediction.tests_passed) else 0.0
        build_quality_score = 0.5 * build_ok + 0.5 * test_ok

    if inconclusive:
        status = "inconclusive"
    elif (
        issues
        or repo_analysis_score < 0.7
        or reuse_rate < 0.7
        or planning_score < 0.7
        or assembly_score < 0.7
        or build_quality_score < 0.8
    ):
        status = "failed"
    else:
        status = "passed"

    return EngineeringCaseOutcome(
        case_id=case.case_id,
        status=status,
        repo_analysis_score=round(repo_analysis_score, 4),
        reuse_rate=round(reuse_rate, 4),
        planning_score=round(planning_score, 4),
        assembly_score=round(assembly_score, 4),
        build_quality_score=round(build_quality_score, 4),
        issues=tuple(issues),
    )


class EngineeringBenchmarkRunner:
    """Runs PR 22.5 engineering benchmarks on top of the PR 22.1 BenchmarkHarness."""

    def __init__(
        self,
        cases: tuple[EngineeringBenchmarkCase, ...],
        history_store: RunHistoryStore | None = None,
        suite_name: str = "engineering-benchmark",
        suite_version: str = "1.0.0",
    ) -> None:
        self._cases = {c.case_id: c for c in cases}
        fixtures = [
            BenchmarkFixture(
                fixture_id=c.case_id,
                name=f"Engineering benchmark for {c.repo_name}",
                input_data={"repo_name": c.repo_name},
                expected_output={
                    "expected_components": list(c.expected_components),
                    "expected_reused_capabilities": list(c.expected_reused_capabilities),
                    "expected_plan_steps": list(c.expected_plan_steps),
                    "expected_assembled_subsystems": list(c.expected_assembled_subsystems),
                },
            )
            for c in cases
        ]
        self._suite_name = suite_name
        self._fixtures = fixtures
        self._harness = BenchmarkHarness(history_store=history_store)

    def run(
        self,
        predictions: dict[str, EngineeringBenchmarkPrediction],
        seed: int = 42,
    ) -> BenchmarkRun:
        """Execute the engineering benchmark suite and return a reproducible BenchmarkRun."""

        def _evaluator(
            fixture: BenchmarkFixture, _seed: int
        ) -> tuple[dict[str, float], dict[str, Any]]:
            case = self._cases[fixture.fixture_id]
            pred = predictions.get(
                fixture.fixture_id,
                EngineeringBenchmarkPrediction(case_id=fixture.fixture_id),
            )
            outcome = evaluate_engineering_case(case, pred)
            scores = {
                "repo_analysis_score": outcome.repo_analysis_score,
                "reuse_rate": outcome.reuse_rate,
                "planning_score": outcome.planning_score,
                "assembly_score": outcome.assembly_score,
                "build_quality_score": outcome.build_quality_score,
            }
            raw_output: dict[str, Any] = {
                "status": outcome.status,
                "issues": list(outcome.issues),
            }
            return scores, raw_output

        suite = BenchmarkSuite(
            suite_id=self._suite_name,
            name=self._suite_name,
            fixtures=self._fixtures,
            scoring_rules=list(ENGINEERING_SCORING_RULES),
            evaluator=_evaluator,
        )
        return self._harness.run_suite(suite=suite, seed=seed)
