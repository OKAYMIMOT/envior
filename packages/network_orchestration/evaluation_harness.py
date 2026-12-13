"""PR 10.8: Network-wide evaluation harness and release gate.

Runs standardized evaluation suites across systems and contracts, measures
evidence quality, citation correctness, reproducibility, task success, and
failure handling, and enforces a release gate that blocks any system version
regressing critical quality metrics.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from packages.network_orchestration.capability_registry import (
    CapabilityRegistry,
    ContractMismatchError,
    SystemNotRegisteredError,
)


class EvaluationMetric(StrEnum):
    """Standardized network-wide quality metrics."""

    EVIDENCE_QUALITY = "evidence_quality"
    CITATION_CORRECTNESS = "citation_correctness"
    REPRODUCIBILITY = "reproducibility"
    TASK_SUCCESS = "task_success"
    FAILURE_HANDLING = "failure_handling"


class TestCaseStatus(StrEnum):
    """Execution status of a standardized evaluation test case."""

    __test__ = False

    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"


class ReleaseGateDecision(StrEnum):
    """Outcome of a release gate check."""

    APPROVED = "approved"
    BLOCKED = "blocked"


class EvaluationHarnessError(Exception):
    """Base error for evaluation harness operations."""


class EvaluationSuiteNotFoundError(EvaluationHarnessError):
    """Raised when an evaluation suite ID is not registered."""


class EvaluationRunNotFoundError(EvaluationHarnessError):
    """Raised when an evaluation run ID is not found."""


class BaselineNotFoundError(EvaluationHarnessError):
    """Raised when no baseline run is registered for a system."""


class ReleaseGateBlockedError(EvaluationHarnessError):
    """Raised when a system version is blocked by the release gate."""

    def __init__(self, result: ReleaseGateResult) -> None:
        self.result = result
        reasons = "; ".join(r.reason for r in result.regressions)
        super().__init__(
            f"Release gate blocked {result.system_id}@{result.candidate_version}: {reasons}"
        )


class MetricScores(BaseModel):
    """Normalized [0.0, 1.0] scores for the five network-wide quality metrics."""

    evidence_quality: float = Field(ge=0.0, le=1.0)
    citation_correctness: float = Field(ge=0.0, le=1.0)
    reproducibility: float = Field(ge=0.0, le=1.0)
    task_success: float = Field(ge=0.0, le=1.0)
    failure_handling: float = Field(ge=0.0, le=1.0)

    def get(self, metric: EvaluationMetric) -> float:
        return float(getattr(self, metric.value))

    def as_dict(self) -> dict[EvaluationMetric, float]:
        return {m: self.get(m) for m in EvaluationMetric}

    @property
    def overall_score(self) -> float:
        values = [self.get(m) for m in EvaluationMetric]
        return round(sum(values) / len(values), 6)


class StandardizedTestCase(BaseModel):
    """A standardized evaluation test case targeting a system and contract."""

    test_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    target_system: str = Field(min_length=1)
    contract_name: str = Field(min_length=1)
    contract_version: str = Field(default="1.0.0", min_length=1)
    input_payload: dict[str, Any] = Field(default_factory=dict)
    expected_behavior: str = Field(default="")
    expect_graceful_failure: bool = Field(default=False)
    required_metrics: list[EvaluationMetric] = Field(
        default_factory=lambda: list(EvaluationMetric)
    )


class TestCaseResult(BaseModel):
    """Result of executing a single standardized test case."""

    test_id: str
    target_system: str
    contract_name: str
    contract_version: str
    status: TestCaseStatus
    scores: MetricScores
    latency_ms: float = Field(ge=0.0, default=0.0)
    error_message: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class EvaluationRunReport(BaseModel):
    """Aggregated report for an evaluation suite run against a system version."""

    run_id: str = Field(default_factory=lambda: f"eval-{uuid.uuid4().hex[:12]}")
    suite_id: str
    system_id: str
    system_version: str
    contract_versions: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    total_tests: int = Field(ge=0)
    passed_tests: int = Field(ge=0)
    failed_tests: int = Field(ge=0)
    error_tests: int = Field(ge=0)
    aggregate_scores: MetricScores
    results: list[TestCaseResult] = Field(default_factory=list)


class QualityThresholdPolicy(BaseModel):
    """Policy governing release gate thresholds and regression tolerances."""

    policy_id: str = Field(default="default-release-gate")
    critical_metrics: list[EvaluationMetric] = Field(
        default_factory=lambda: list(EvaluationMetric)
    )
    min_scores: dict[EvaluationMetric, float] = Field(
        default_factory=lambda: {
            EvaluationMetric.EVIDENCE_QUALITY: 0.75,
            EvaluationMetric.CITATION_CORRECTNESS: 0.80,
            EvaluationMetric.REPRODUCIBILITY: 0.80,
            EvaluationMetric.TASK_SUCCESS: 0.75,
            EvaluationMetric.FAILURE_HANDLING: 0.75,
        }
    )
    max_regression_delta: dict[EvaluationMetric, float] = Field(
        default_factory=lambda: {m: 0.0 for m in EvaluationMetric}
    )


class MetricRegression(BaseModel):
    """Details of a single quality threshold breach or regression."""

    metric: EvaluationMetric
    baseline_score: float | None = None
    candidate_score: float
    min_threshold: float | None = None
    delta: float | None = None
    reason: str


class ReleaseGateResult(BaseModel):
    """Decision record produced by evaluating a candidate version against the release gate."""

    gate_id: str = Field(default_factory=lambda: f"gate-{uuid.uuid4().hex[:12]}")
    system_id: str
    candidate_version: str
    baseline_version: str | None = None
    run_id: str
    baseline_run_id: str | None = None
    decision: ReleaseGateDecision
    passed: bool
    regressions: list[MetricRegression] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


TestExecutor = Callable[[StandardizedTestCase], TestCaseResult | MetricScores | dict[str, Any]]


def _zero_scores() -> MetricScores:
    return MetricScores(
        evidence_quality=0.0,
        citation_correctness=0.0,
        reproducibility=0.0,
        task_success=0.0,
        failure_handling=0.0,
    )


def _aggregate_scores(results: list[TestCaseResult]) -> MetricScores:
    if not results:
        return _zero_scores()
    count = len(results)
    return MetricScores(
        evidence_quality=round(sum(r.scores.evidence_quality for r in results) / count, 6),
        citation_correctness=round(
            sum(r.scores.citation_correctness for r in results) / count, 6
        ),
        reproducibility=round(sum(r.scores.reproducibility for r in results) / count, 6),
        task_success=round(sum(r.scores.task_success for r in results) / count, 6),
        failure_handling=round(sum(r.scores.failure_handling for r in results) / count, 6),
    )


class NetworkEvaluationHarness:
    """Runs standardized tests across systems/contracts and enforces release gates."""

    def __init__(self, capability_registry: CapabilityRegistry | None = None) -> None:
        self._capability_registry = capability_registry
        self._suites: dict[str, list[StandardizedTestCase]] = {}
        self._executors: dict[str, TestExecutor] = {}
        self._runs: dict[str, EvaluationRunReport] = {}
        self._baselines: dict[str, str] = {}
        self._gate_history: list[ReleaseGateResult] = []

    def register_suite(
        self, suite_id: str, test_cases: list[StandardizedTestCase]
    ) -> list[StandardizedTestCase]:
        """Register or replace a standardized evaluation test suite."""
        if not suite_id.strip():
            raise ValueError("suite_id must be non-empty")
        if not test_cases:
            raise ValueError("test_cases must contain at least one test case")
        self._suites[suite_id] = list(test_cases)
        return self._suites[suite_id]

    def get_suite(self, suite_id: str) -> list[StandardizedTestCase]:
        if suite_id not in self._suites:
            raise EvaluationSuiteNotFoundError(f"Evaluation suite not found: {suite_id}")
        return list(self._suites[suite_id])

    def register_executor(self, system_id: str, executor: TestExecutor) -> None:
        """Register a callable executor for a target system."""
        self._executors[system_id] = executor

    def _verify_system_contracts(
        self, system_id: str, cases: list[StandardizedTestCase]
    ) -> None:
        if self._capability_registry is None:
            return
        registration = self._capability_registry.get(system_id)
        registered_contracts = {
            c.capability: c.version for c in registration.capabilities
        }
        for case in cases:
            if case.contract_name not in registered_contracts:
                raise ContractMismatchError(
                    f"System '{system_id}' does not expose contract '{case.contract_name}'"
                )
            actual_version = registered_contracts[case.contract_name]
            if actual_version != case.contract_version:
                raise ContractMismatchError(
                    f"Contract '{case.contract_name}' version mismatch for '{system_id}': "
                    f"expected {case.contract_version}, got {actual_version}"
                )

    def _normalize_result(
        self,
        case: StandardizedTestCase,
        raw: TestCaseResult | MetricScores | dict[str, Any],
        elapsed_ms: float,
    ) -> TestCaseResult:
        if isinstance(raw, TestCaseResult):
            if raw.latency_ms == 0.0:
                return raw.model_copy(update={"latency_ms": elapsed_ms})
            return raw
        if isinstance(raw, MetricScores):
            status = (
                TestCaseStatus.PASSED
                if raw.task_success >= 0.5 and raw.failure_handling >= 0.5
                else TestCaseStatus.FAILED
            )
            return TestCaseResult(
                test_id=case.test_id,
                target_system=case.target_system,
                contract_name=case.contract_name,
                contract_version=case.contract_version,
                status=status,
                scores=raw,
                latency_ms=elapsed_ms,
            )
        if isinstance(raw, dict):
            scores = (
                raw["scores"]
                if isinstance(raw.get("scores"), MetricScores)
                else MetricScores(**(raw.get("scores") or raw))
            )
            status = TestCaseStatus(
                raw.get(
                    "status",
                    TestCaseStatus.PASSED.value
                    if scores.task_success >= 0.5 and scores.failure_handling >= 0.5
                    else TestCaseStatus.FAILED.value,
                )
            )
            return TestCaseResult(
                test_id=case.test_id,
                target_system=case.target_system,
                contract_name=case.contract_name,
                contract_version=case.contract_version,
                status=status,
                scores=scores,
                latency_ms=float(raw.get("latency_ms", elapsed_ms)),
                error_message=raw.get("error_message"),
                details=dict(raw.get("details", {})),
            )
        raise TypeError(f"Unsupported executor return type: {type(raw)!r}")

    def run_evaluation(
        self,
        suite_id: str,
        system_id: str,
        system_version: str,
        *,
        executor: TestExecutor | None = None,
        verify_contracts: bool = False,
    ) -> EvaluationRunReport:
        """Execute all suite test cases matching system_id and return an aggregated report."""
        suite_cases = self.get_suite(suite_id)
        target_cases = [c for c in suite_cases if c.target_system == system_id]
        if not target_cases:
            target_cases = suite_cases

        if verify_contracts:
            self._verify_system_contracts(system_id, target_cases)

        active_executor = executor or self._executors.get(system_id)
        if active_executor is None:
            raise EvaluationHarnessError(
                f"No executor provided or registered for system '{system_id}'"
            )

        results: list[TestCaseResult] = []
        contract_versions: dict[str, str] = {}
        for case in target_cases:
            contract_versions[case.contract_name] = case.contract_version
            started = time.perf_counter()
            try:
                raw = active_executor(case)
                elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
                results.append(self._normalize_result(case, raw, elapsed_ms))
            except Exception as exc:  # noqa: BLE001
                elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
                results.append(
                    TestCaseResult(
                        test_id=case.test_id,
                        target_system=case.target_system,
                        contract_name=case.contract_name,
                        contract_version=case.contract_version,
                        status=TestCaseStatus.ERROR,
                        scores=_zero_scores(),
                        latency_ms=elapsed_ms,
                        error_message=str(exc),
                    )
                )

        passed = sum(1 for r in results if r.status == TestCaseStatus.PASSED)
        failed = sum(1 for r in results if r.status == TestCaseStatus.FAILED)
        errors = sum(1 for r in results if r.status == TestCaseStatus.ERROR)

        report = EvaluationRunReport(
            suite_id=suite_id,
            system_id=system_id,
            system_version=system_version,
            contract_versions=contract_versions,
            total_tests=len(results),
            passed_tests=passed,
            failed_tests=failed,
            error_tests=errors,
            aggregate_scores=_aggregate_scores(results),
            results=results,
        )
        self._runs[report.run_id] = report
        return report

    def get_run(self, run_id: str) -> EvaluationRunReport:
        if run_id not in self._runs:
            raise EvaluationRunNotFoundError(f"Evaluation run not found: {run_id}")
        return self._runs[run_id]

    def set_baseline(self, system_id: str, run_id: str) -> EvaluationRunReport:
        """Promote a completed evaluation run as the baseline for a system."""
        report = self.get_run(run_id)
        if report.system_id != system_id:
            raise EvaluationHarnessError(
                f"Run '{run_id}' belongs to '{report.system_id}', not '{system_id}'"
            )
        self._baselines[system_id] = run_id
        return report

    def get_baseline(self, system_id: str) -> EvaluationRunReport:
        run_id = self._baselines.get(system_id)
        if run_id is None:
            raise BaselineNotFoundError(f"No baseline registered for system: {system_id}")
        return self._runs[run_id]

    def evaluate_release_gate(
        self,
        run_id: str,
        policy: QualityThresholdPolicy | None = None,
        *,
        baseline_run_id: str | None = None,
        raise_on_block: bool = False,
    ) -> ReleaseGateResult:
        """Check whether a candidate evaluation run passes thresholds and has no regressions."""
        candidate = self.get_run(run_id)
        active_policy = policy or QualityThresholdPolicy()

        baseline: EvaluationRunReport | None = None
        if baseline_run_id is not None:
            baseline = self.get_run(baseline_run_id)
        elif candidate.system_id in self._baselines:
            baseline = self._runs[self._baselines[candidate.system_id]]

        regressions: list[MetricRegression] = []

        for metric in active_policy.critical_metrics:
            candidate_score = candidate.aggregate_scores.get(metric)
            min_threshold = active_policy.min_scores.get(metric)
            if min_threshold is not None and candidate_score < min_threshold:
                regressions.append(
                    MetricRegression(
                        metric=metric,
                        baseline_score=(
                            baseline.aggregate_scores.get(metric) if baseline else None
                        ),
                        candidate_score=candidate_score,
                        min_threshold=min_threshold,
                        delta=(
                            round(candidate_score - baseline.aggregate_scores.get(metric), 6)
                            if baseline
                            else None
                        ),
                        reason=(
                            f"{metric.value} ({candidate_score:.4f}) below minimum "
                            f"threshold ({min_threshold:.4f})"
                        ),
                    )
                )
                continue

            if baseline is not None:
                baseline_score = baseline.aggregate_scores.get(metric)
                allowed_drop = active_policy.max_regression_delta.get(metric, 0.0)
                delta = round(candidate_score - baseline_score, 6)
                if candidate_score < baseline_score - allowed_drop - 1e-9:
                    regressions.append(
                        MetricRegression(
                            metric=metric,
                            baseline_score=baseline_score,
                            candidate_score=candidate_score,
                            min_threshold=min_threshold,
                            delta=delta,
                            reason=(
                                f"{metric.value} regressed from {baseline_score:.4f} to "
                                f"{candidate_score:.4f} (delta {delta:+.4f}, max allowed "
                                f"drop {allowed_drop:.4f})"
                            ),
                        )
                    )

        passed = len(regressions) == 0
        gate_result = ReleaseGateResult(
            system_id=candidate.system_id,
            candidate_version=candidate.system_version,
            baseline_version=baseline.system_version if baseline else None,
            run_id=candidate.run_id,
            baseline_run_id=baseline.run_id if baseline else None,
            decision=(
                ReleaseGateDecision.APPROVED if passed else ReleaseGateDecision.BLOCKED
            ),
            passed=passed,
            regressions=regressions,
        )
        self._gate_history.append(gate_result)

        if not passed and raise_on_block:
            raise ReleaseGateBlockedError(gate_result)

        return gate_result

    def list_gate_history(self, system_id: str | None = None) -> list[ReleaseGateResult]:
        if system_id is None:
            return list(self._gate_history)
        return [g for g in self._gate_history if g.system_id == system_id]


class _RunEvaluationRequest(BaseModel):
    suite_id: str
    system_id: str
    system_version: str
    verify_contracts: bool = False


class _SetBaselineRequest(BaseModel):
    run_id: str


class _EvaluateReleaseGateRequest(BaseModel):
    run_id: str
    baseline_run_id: str | None = None
    policy: QualityThresholdPolicy | None = None
    block_as_http_error: bool = False


def create_evaluation_router(harness: NetworkEvaluationHarness) -> APIRouter:
    """Create FastAPI router exposing the network evaluation harness."""
    router = APIRouter(prefix="/api/v1/evaluation", tags=["evaluation-harness"])

    @router.post("/suites/{suite_id}", response_model=list[StandardizedTestCase])
    def register_suite(
        suite_id: str, test_cases: list[StandardizedTestCase]
    ) -> list[StandardizedTestCase]:
        try:
            return harness.register_suite(suite_id, test_cases)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/runs", response_model=EvaluationRunReport)
    def run_evaluation(payload: _RunEvaluationRequest) -> EvaluationRunReport:
        try:
            return harness.run_evaluation(
                suite_id=payload.suite_id,
                system_id=payload.system_id,
                system_version=payload.system_version,
                verify_contracts=payload.verify_contracts,
            )
        except (
            EvaluationSuiteNotFoundError,
            SystemNotRegisteredError,
        ) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (ContractMismatchError, EvaluationHarnessError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/runs/{run_id}", response_model=EvaluationRunReport)
    def get_run(run_id: str) -> EvaluationRunReport:
        try:
            return harness.get_run(run_id)
        except EvaluationRunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/baselines/{system_id}", response_model=EvaluationRunReport)
    def set_baseline(
        system_id: str, payload: _SetBaselineRequest
    ) -> EvaluationRunReport:
        try:
            return harness.set_baseline(system_id, payload.run_id)
        except EvaluationRunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except EvaluationHarnessError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/release-gate", response_model=ReleaseGateResult)
    def evaluate_release_gate(
        payload: _EvaluateReleaseGateRequest,
    ) -> ReleaseGateResult:
        try:
            result = harness.evaluate_release_gate(
                run_id=payload.run_id,
                policy=payload.policy,
                baseline_run_id=payload.baseline_run_id,
            )
        except EvaluationRunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if payload.block_as_http_error and not result.passed:
            raise HTTPException(status_code=409, detail=result.model_dump(mode="json"))
        return result

    return router
