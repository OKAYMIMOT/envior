"""P4-04 Performance and Resource Verification Engine.

Prevents generated systems from passing with unusable performance by enforcing:
- Workload-specific load tests with p50/p95/p99 latency and throughput budgets
- Memory and CPU resource limits
- Database query profiling (p50/p95/p99, slow queries, N+1, full-table scans)
- Frontend performance checks (TTFB, DCL, LCP, CLS, bundle size, asset count)
- Concurrency scaling and backpressure shedding verification
- Reproducible reports tied to commit SHA and build ID

Reuses existing ENVIOR modules (`workers/testing/performance_reliability.py`,
`workers/testing/independent_product_verifier.py`) and L3-verified capabilities.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
import tracemalloc
import uuid
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from html.parser import HTMLParser
from typing import Any

from packages.common_models.performance_verification import (
    BudgetViolation,
    ConcurrencyBackpressureBudget,
    ConcurrencyBackpressureResult,
    ConcurrencyLevelResult,
    DatabaseProfileResult,
    DatabaseQueryBudget,
    DatabaseQueryRecord,
    FrontendMetricsSample,
    FrontendPerformanceBudget,
    FrontendPerformanceResult,
    LatencyPercentiles,
    LatencyThroughputBudget,
    LoadTestResult,
    PerformancePlanValidationIssue,
    PerformancePlanValidationResult,
    PerformanceVerificationPlan,
    PerformanceVerificationReport,
    ResourceLimitBudget,
    ResourceProfileResult,
    WorkloadType,
)
from workers.testing.independent_product_verifier import GateEvidence
from workers.testing.performance_reliability import (
    EnvironmentInfo,
    PerformanceReliabilityRunner,
    PerformanceTarget,
    _percentile,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic performance verification contracts and report schemas",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane validation and verification route patterns",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated load and resource verification runtime blueprint",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized report delivery and alerting blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-stage execution telemetry and percentile distribution modeling",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Structured evidence metadata and fingerprint record models",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-gated load profile and backpressure policy configuration",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent report retrieval and versioned API contract patterns",
    },
}

DEFAULT_REUSED_CAPABILITIES: tuple[str, ...] = (
    "instructor-data-models",
    "instructor-api-subsystem",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
)


class BackpressureRejectedError(Exception):
    """Raised when a system gracefully sheds load under backpressure (e.g., HTTP 429/503)."""


class PerformancePlanValidationError(ValueError):
    """Raised when a PerformanceVerificationPlan fails validation."""

    def __init__(self, message: str, validation: PerformancePlanValidationResult) -> None:
        super().__init__(message)
        self.validation = validation


def _compute_percentiles(samples_ms: list[float]) -> LatencyPercentiles:
    if not samples_ms:
        return LatencyPercentiles(
            min_ms=0.0, avg_ms=0.0, p50_ms=0.0, p95_ms=0.0, p99_ms=0.0, max_ms=0.0
        )
    ordered = sorted(samples_ms)
    return LatencyPercentiles(
        min_ms=ordered[0],
        avg_ms=sum(ordered) / len(ordered),
        p50_ms=_percentile(ordered, 50.0),
        p95_ms=_percentile(ordered, 95.0),
        p99_ms=_percentile(ordered, 99.0),
        max_ms=ordered[-1],
    )


def _check_upper(
    violations: list[BudgetViolation],
    gate: str,
    metric: str,
    budget: float | None,
    actual: float,
) -> None:
    if budget is not None and actual > budget:
        violations.append(
            BudgetViolation(
                gate=gate,
                metric=metric,
                operator="<=",
                budget=float(budget),
                actual=float(actual),
                message=f"{gate}.{metric} breached budget: actual={actual:.3f} > max={budget:.3f}",
            )
        )


def _check_lower(
    violations: list[BudgetViolation],
    gate: str,
    metric: str,
    budget: float | None,
    actual: float,
) -> None:
    if budget is not None and actual < budget:
        violations.append(
            BudgetViolation(
                gate=gate,
                metric=metric,
                operator=">=",
                budget=float(budget),
                actual=float(actual),
                message=f"{gate}.{metric} breached budget: actual={actual:.3f} < min={budget:.3f}",
            )
        )


_SQL_STRING_LITERAL_RE = re.compile(r"'[^']*'")
_SQL_NUMBER_LITERAL_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_SQL_WHITESPACE_RE = re.compile(r"\s+")


def normalize_sql(sql: str) -> str:
    """Normalize SQL literals and whitespace for N+1 pattern detection."""
    normalized = _SQL_STRING_LITERAL_RE.sub("?", sql.strip())
    normalized = _SQL_NUMBER_LITERAL_RE.sub("?", normalized)
    normalized = _SQL_WHITESPACE_RE.sub(" ", normalized)
    return normalized.upper()


class _AssetCountingHTMLParser(HTMLParser):
    """Counts external/inline frontend assets referenced in an HTML response."""

    def __init__(self) -> None:
        super().__init__()
        self.asset_count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        is_asset = (
            (tag_lower in {"script", "img"} and bool(attr_map.get("src")))
            or (
                tag_lower == "link"
                and attr_map.get("rel", "").lower() in {"stylesheet", "preload", "modulepreload"}
            )
        )
        if is_asset:
            self.asset_count += 1


def compute_reproducibility_fingerprint(plan: PerformanceVerificationPlan) -> str:
    """Compute a deterministic SHA-256 fingerprint tied to commit, build, assumptions, and seed."""
    payload = {
        "commit_sha": plan.assumptions.commit_sha,
        "build_id": plan.assumptions.build_id,
        "project_slug": plan.assumptions.project_slug,
        "assumptions": plan.assumptions.model_dump(mode="json"),
        "load_budget": plan.load_budget.model_dump(mode="json"),
        "resource_budget": plan.resource_budget.model_dump(mode="json"),
        "database_budget": plan.database_budget.model_dump(mode="json")
        if plan.database_budget
        else None,
        "frontend_budget": plan.frontend_budget.model_dump(mode="json")
        if plan.frontend_budget
        else None,
        "concurrency_budget": plan.concurrency_budget.model_dump(mode="json")
        if plan.concurrency_budget
        else None,
        "deterministic_seed": plan.deterministic_seed,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_performance_plan(plan: PerformanceVerificationPlan) -> PerformancePlanValidationResult:
    """Validate that a plan has explicit workload assumptions and consistent budgets."""
    issues: list[PerformancePlanValidationIssue] = []

    lb = plan.load_budget
    if (
        lb.max_p50_latency_ms is not None
        and lb.max_p95_latency_ms is not None
        and lb.max_p50_latency_ms > lb.max_p95_latency_ms
    ):
        issues.append(
            PerformancePlanValidationIssue(
                field="load_budget",
                message="max_p50_latency_ms cannot exceed max_p95_latency_ms",
            )
        )
    if (
        lb.max_p95_latency_ms is not None
        and lb.max_p99_latency_ms is not None
        and lb.max_p95_latency_ms > lb.max_p99_latency_ms
    ):
        issues.append(
            PerformancePlanValidationIssue(
                field="load_budget",
                message="max_p95_latency_ms cannot exceed max_p99_latency_ms",
            )
        )

    if plan.concurrency_budget is not None and max(
        plan.concurrency_budget.concurrency_levels
    ) > max(plan.assumptions.peak_concurrent_users * 10, 1000):
        issues.append(
            PerformancePlanValidationIssue(
                field="concurrency_budget.concurrency_levels",
                message="concurrency level exceeds safe test ceiling relative to assumptions",
            )
        )

    return PerformancePlanValidationResult(valid=len(issues) == 0, issues=issues)


class WorkloadLoadTester:
    """Executes workload-specific load tests reusing PerformanceReliabilityRunner."""

    def __init__(self, runner: PerformanceReliabilityRunner | None = None) -> None:
        self._runner = runner or PerformanceReliabilityRunner()

    def run_workload(
        self,
        workload_name: str,
        workload_type: WorkloadType,
        operation: Callable[[], Any],
        iterations: int,
        budget: LatencyThroughputBudget,
        build_revision: str,
        concurrency: int = 1,
    ) -> LoadTestResult:
        """Run a load test and evaluate p50/p95/p99 latency, throughput, and error rate."""
        target = PerformanceTarget(
            max_p50_latency_ms=budget.max_p50_latency_ms,
            max_p95_latency_ms=budget.max_p95_latency_ms,
            max_p99_latency_ms=budget.max_p99_latency_ms,
            min_throughput_rps=budget.min_throughput_rps,
            max_error_rate=budget.max_error_rate,
        )
        raw = self._runner.run(
            test_name=workload_name,
            operation=operation,
            iterations=iterations,
            targets=target,
            build_revision=build_revision,
            concurrency=concurrency,
        )
        m = raw.metrics
        latency = LatencyPercentiles(
            min_ms=m.min_latency_ms,
            avg_ms=m.avg_latency_ms,
            p50_ms=m.p50_latency_ms,
            p95_ms=m.p95_latency_ms,
            p99_ms=m.p99_latency_ms,
            max_ms=m.max_latency_ms,
        )
        violations: list[BudgetViolation] = []
        gate = f"load:{workload_name}"
        _check_upper(violations, gate, "p50_latency_ms", budget.max_p50_latency_ms, latency.p50_ms)
        _check_upper(violations, gate, "p95_latency_ms", budget.max_p95_latency_ms, latency.p95_ms)
        _check_upper(violations, gate, "p99_latency_ms", budget.max_p99_latency_ms, latency.p99_ms)
        _check_lower(
            violations, gate, "throughput_rps", budget.min_throughput_rps, m.throughput_rps
        )
        _check_upper(violations, gate, "error_rate", budget.max_error_rate, m.error_rate)

        return LoadTestResult(
            workload_name=workload_name,
            workload_type=workload_type,
            iterations=iterations,
            concurrency=concurrency,
            successful_requests=m.successful_requests,
            failed_requests=m.failed_requests,
            error_rate=m.error_rate,
            total_duration_ms=m.total_duration_ms,
            throughput_rps=m.throughput_rps,
            latency=latency,
            peak_memory_kb=m.peak_memory_kb,
            cpu_time_ms=m.cpu_time_ms,
            passed=len(violations) == 0,
            violations=violations,
        )


class ResourceLimitVerifier:
    """Profiles memory and CPU utilization of an operation against strict resource limits."""

    def profile(
        self,
        operation: Callable[[], Any],
        budget: ResourceLimitBudget,
        iterations: int = 1,
    ) -> ResourceProfileResult:
        """Execute operation and enforce peak memory, memory delta, CPU time, and CPU% limits."""
        if iterations < 1:
            raise ValueError("iterations must be >= 1")

        was_tracing = tracemalloc.is_tracing()
        if not was_tracing:
            tracemalloc.start()
        else:
            tracemalloc.reset_peak()

        start_mem, _ = tracemalloc.get_traced_memory()
        wall_start = time.perf_counter()
        cpu_start = time.process_time()

        for _ in range(iterations):
            operation()

        cpu_time_ms = max((time.process_time() - cpu_start) * 1000.0, 0.0)
        wall_time_ms = max((time.perf_counter() - wall_start) * 1000.0, 1e-6)
        end_mem, peak_mem = tracemalloc.get_traced_memory()

        if not was_tracing:
            tracemalloc.stop()

        peak_memory_kb = peak_mem / 1024.0
        memory_delta_kb = (end_mem - start_mem) / 1024.0
        cpu_utilization_pct = (cpu_time_ms / wall_time_ms) * 100.0

        violations: list[BudgetViolation] = []
        gate = "resource_limits"
        _check_upper(
            violations, gate, "peak_memory_kb", budget.max_peak_memory_kb, peak_memory_kb
        )
        _check_upper(
            violations, gate, "memory_delta_kb", budget.max_memory_delta_kb, memory_delta_kb
        )
        _check_upper(violations, gate, "cpu_time_ms", budget.max_cpu_time_ms, cpu_time_ms)
        _check_upper(
            violations,
            gate,
            "cpu_utilization_pct",
            budget.max_cpu_utilization_pct,
            cpu_utilization_pct,
        )

        return ResourceProfileResult(
            peak_memory_kb=peak_memory_kb,
            memory_delta_kb=memory_delta_kb,
            cpu_time_ms=cpu_time_ms,
            wall_time_ms=wall_time_ms,
            cpu_utilization_pct=cpu_utilization_pct,
            passed=len(violations) == 0,
            violations=violations,
        )


class DatabaseQueryProfiler:
    """Profiles SQLite queries for latency percentiles, N+1 patterns, and full-table scans."""

    def profile_sqlite_queries(
        self,
        connection: sqlite3.Connection,
        queries: list[tuple[str, tuple[Any, ...]] | str],
        budget: DatabaseQueryBudget,
    ) -> DatabaseProfileResult:
        """Execute and profile SQL statements on a live sqlite3 connection."""
        records: list[DatabaseQueryRecord] = []
        for item in queries:
            sql, params = (item, ()) if isinstance(item, str) else item
            full_scan = self._is_full_table_scan(connection, sql, params)
            start = time.perf_counter()
            cursor = connection.execute(sql, params)
            cursor.fetchall()
            duration_ms = (time.perf_counter() - start) * 1000.0
            records.append(
                DatabaseQueryRecord(
                    sql=sql,
                    normalized_sql=normalize_sql(sql),
                    duration_ms=duration_ms,
                    full_table_scan=full_scan,
                )
            )
        return self.evaluate_records(records, budget)

    @staticmethod
    def _is_full_table_scan(
        connection: sqlite3.Connection, sql: str, params: tuple[Any, ...]
    ) -> bool:
        stripped = sql.strip().upper()
        if not stripped.startswith("SELECT"):
            return False
        try:
            plan_rows = connection.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
        except sqlite3.Error:
            return False
        for row in plan_rows:
            detail = " ".join(str(col) for col in row).upper()
            if "SCAN " in detail and "USING INDEX" not in detail and "USING COVERING INDEX" not in detail:
                return True
        return False

    def evaluate_records(
        self,
        records: list[DatabaseQueryRecord],
        budget: DatabaseQueryBudget,
    ) -> DatabaseProfileResult:
        """Evaluate recorded SQL queries against a DatabaseQueryBudget."""
        durations = [r.duration_ms for r in records]
        latency = _compute_percentiles(durations)
        total_time_ms = sum(durations)

        slow_queries = [
            r
            for r in records
            if budget.max_single_query_ms is not None and r.duration_ms > budget.max_single_query_ms
        ]

        pattern_counts = Counter(r.normalized_sql for r in records)
        n_plus_one_patterns = (
            {
                sql: count
                for sql, count in pattern_counts.items()
                if count >= budget.max_n_plus_one_repeats
            }
            if budget.max_n_plus_one_repeats is not None
            else {}
        )

        full_table_scans = [r.sql for r in records if r.full_table_scan]

        violations: list[BudgetViolation] = []
        gate = "database_profiling"
        _check_upper(
            violations,
            gate,
            "query_count",
            float(budget.max_query_count) if budget.max_query_count is not None else None,
            float(len(records)),
        )
        _check_upper(
            violations,
            gate,
            "total_query_time_ms",
            budget.max_total_query_time_ms,
            total_time_ms,
        )
        _check_upper(
            violations,
            gate,
            "max_single_query_ms",
            budget.max_single_query_ms,
            latency.max_ms,
        )
        _check_upper(
            violations,
            gate,
            "p95_query_ms",
            budget.max_p95_query_ms,
            latency.p95_ms,
        )
        if n_plus_one_patterns and budget.max_n_plus_one_repeats is not None:
            worst_repeat = max(n_plus_one_patterns.values())
            violations.append(
                BudgetViolation(
                    gate=gate,
                    metric="n_plus_one_repeats",
                    operator="<",
                    budget=float(budget.max_n_plus_one_repeats),
                    actual=float(worst_repeat),
                    message=(
                        f"Detected N+1 query pattern repeated {worst_repeat} times "
                        f"(threshold={budget.max_n_plus_one_repeats})"
                    ),
                )
            )
        if budget.disallow_full_table_scans and full_table_scans:
            violations.append(
                BudgetViolation(
                    gate=gate,
                    metric="full_table_scans",
                    operator="==",
                    budget=0.0,
                    actual=float(len(full_table_scans)),
                    message=f"Detected {len(full_table_scans)} full-table-scan SELECT queries",
                )
            )

        return DatabaseProfileResult(
            query_count=len(records),
            total_query_time_ms=total_time_ms,
            latency=latency,
            slow_queries=slow_queries,
            n_plus_one_patterns=n_plus_one_patterns,
            full_table_scan_queries=full_table_scans,
            passed=len(violations) == 0,
            violations=violations,
        )


class FrontendPerformanceChecker:
    """Checks frontend TTFB, bundle/payload size, asset count, and Web Vitals."""

    def measure_html_route(
        self,
        route: str,
        fetch_html: Callable[[], str],
        dom_content_loaded_ms: float | None = None,
        lcp_ms: float | None = None,
        cls: float | None = None,
    ) -> FrontendMetricsSample:
        """Fetch an HTML view, measure TTFB and payload size, and count asset tags."""
        start = time.perf_counter()
        html = fetch_html()
        ttfb_ms = (time.perf_counter() - start) * 1000.0
        parser = _AssetCountingHTMLParser()
        parser.feed(html)
        bundle_size_kb = len(html.encode("utf-8")) / 1024.0
        return FrontendMetricsSample(
            route=route,
            ttfb_ms=ttfb_ms,
            dom_content_loaded_ms=dom_content_loaded_ms,
            lcp_ms=lcp_ms,
            cls=cls,
            bundle_size_kb=bundle_size_kb,
            asset_count=parser.asset_count,
        )

    def evaluate_samples(
        self,
        samples: list[FrontendMetricsSample],
        budget: FrontendPerformanceBudget,
    ) -> FrontendPerformanceResult:
        """Validate measured frontend samples against a FrontendPerformanceBudget."""
        violations: list[BudgetViolation] = []
        for sample in samples:
            gate = f"frontend:{sample.route}"
            _check_upper(violations, gate, "ttfb_ms", budget.max_ttfb_ms, sample.ttfb_ms)
            if sample.dom_content_loaded_ms is not None:
                _check_upper(
                    violations,
                    gate,
                    "dom_content_loaded_ms",
                    budget.max_dom_content_loaded_ms,
                    sample.dom_content_loaded_ms,
                )
            if sample.lcp_ms is not None:
                _check_upper(violations, gate, "lcp_ms", budget.max_lcp_ms, sample.lcp_ms)
            if sample.cls is not None:
                _check_upper(violations, gate, "cls", budget.max_cls, sample.cls)
            _check_upper(
                violations,
                gate,
                "bundle_size_kb",
                budget.max_bundle_size_kb,
                sample.bundle_size_kb,
            )
            _check_upper(
                violations,
                gate,
                "asset_count",
                float(budget.max_asset_count) if budget.max_asset_count is not None else None,
                float(sample.asset_count),
            )
        return FrontendPerformanceResult(
            samples=samples,
            passed=len(violations) == 0,
            violations=violations,
        )


class ConcurrencyBackpressureVerifier:
    """Runs stepped concurrency tests and verifies graceful backpressure shedding."""

    def verify(
        self,
        operation: Callable[[], Any],
        budget: ConcurrencyBackpressureBudget,
        requests_per_level: int = 20,
    ) -> ConcurrencyBackpressureResult:
        """Execute operation across concurrency levels and check scaling/backpressure limits."""
        if requests_per_level < 1:
            raise ValueError("requests_per_level must be >= 1")

        level_results: list[ConcurrencyLevelResult] = []
        violations: list[BudgetViolation] = []
        backpressure_triggered = False

        for concurrency in budget.concurrency_levels:
            latencies_ms: list[float] = []
            succeeded = 0
            rejected = 0
            errored = 0
            in_flight = 0
            max_in_flight = 0
            lock = threading.Lock()
            semaphore = (
                threading.BoundedSemaphore(budget.max_in_flight)
                if budget.max_in_flight is not None
                else None
            )

            def _call(
                _lock: threading.Lock = lock,
                _semaphore: threading.BoundedSemaphore | None = semaphore,
            ) -> tuple[float, str]:
                nonlocal in_flight, max_in_flight
                acquired = False
                if _semaphore is not None:
                    acquired = _semaphore.acquire(blocking=False)
                    if not acquired:
                        return 0.0, "rejected"

                with _lock:
                    in_flight += 1
                    if in_flight > max_in_flight:
                        max_in_flight = in_flight

                start = time.perf_counter()
                try:
                    operation()
                    return (time.perf_counter() - start) * 1000.0, "ok"
                except BackpressureRejectedError:
                    return (time.perf_counter() - start) * 1000.0, "rejected"
                except Exception:  # noqa: BLE001
                    return (time.perf_counter() - start) * 1000.0, "error"
                finally:
                    with _lock:
                        in_flight -= 1
                    if acquired and _semaphore is not None:
                        _semaphore.release()

            t0 = time.perf_counter()
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                futures = [pool.submit(_call) for _ in range(requests_per_level)]
                for fut in as_completed(futures):
                    lat, outcome = fut.result()
                    if outcome == "ok":
                        succeeded += 1
                        latencies_ms.append(lat)
                    elif outcome == "rejected":
                        rejected += 1
                    else:
                        errored += 1
            elapsed_s = max(time.perf_counter() - t0, 1e-9)

            if rejected > 0:
                backpressure_triggered = True

            rejection_rate = rejected / requests_per_level
            error_rate = errored / requests_per_level
            lvl_res = ConcurrencyLevelResult(
                concurrency=concurrency,
                total_requests=requests_per_level,
                succeeded=succeeded,
                rejected_backpressure=rejected,
                errored=errored,
                rejection_rate=rejection_rate,
                error_rate=error_rate,
                max_observed_in_flight=max_in_flight,
                throughput_rps=succeeded / elapsed_s,
                latency=_compute_percentiles(latencies_ms),
            )
            level_results.append(lvl_res)

            gate = f"concurrency:{concurrency}"
            _check_upper(
                violations, gate, "rejection_rate", budget.max_rejection_rate, rejection_rate
            )
            _check_upper(violations, gate, "error_rate", budget.max_error_rate, error_rate)
            if budget.max_in_flight is not None:
                _check_upper(
                    violations,
                    gate,
                    "max_observed_in_flight",
                    float(budget.max_in_flight),
                    float(max_in_flight),
                )

        baseline_p95 = max(level_results[0].latency.p95_ms, 0.001)
        peak_p95 = level_results[-1].latency.p95_ms
        degradation_ratio = peak_p95 / baseline_p95
        _check_upper(
            violations,
            "concurrency_backpressure",
            "latency_degradation_ratio",
            budget.max_latency_degradation_ratio,
            degradation_ratio,
        )

        graceful_shedding_verified = (not budget.require_graceful_shedding) or (
            backpressure_triggered and all(lvl.errored == 0 for lvl in level_results)
        )
        if budget.require_graceful_shedding and not graceful_shedding_verified:
            violations.append(
                BudgetViolation(
                    gate="concurrency_backpressure",
                    metric="graceful_shedding",
                    operator="==",
                    budget=1.0,
                    actual=0.0,
                    message="Backpressure shedding was required but not gracefully triggered without errors",
                )
            )

        return ConcurrencyBackpressureResult(
            levels=level_results,
            latency_degradation_ratio=degradation_ratio,
            backpressure_triggered=backpressure_triggered,
            graceful_shedding_verified=graceful_shedding_verified,
            passed=len(violations) == 0,
            violations=violations,
        )


class PerformanceVerificationHarness:
    """Orchestrates all P4-04 performance and resource verification checks."""

    def __init__(self) -> None:
        self.load_tester = WorkloadLoadTester()
        self.resource_verifier = ResourceLimitVerifier()
        self.db_profiler = DatabaseQueryProfiler()
        self.frontend_checker = FrontendPerformanceChecker()
        self.concurrency_verifier = ConcurrencyBackpressureVerifier()

    def verify(
        self,
        plan: PerformanceVerificationPlan,
        workloads: dict[str, Callable[[], Any]] | None = None,
        load_iterations: int = 25,
        load_concurrency: int = 1,
        resource_operation: Callable[[], Any] | None = None,
        resource_iterations: int = 10,
        sqlite_connection: sqlite3.Connection | None = None,
        sqlite_queries: list[tuple[str, tuple[Any, ...]] | str] | None = None,
        db_records: list[DatabaseQueryRecord] | None = None,
        frontend_samples: list[FrontendMetricsSample] | None = None,
        concurrency_operation: Callable[[], Any] | None = None,
        concurrency_requests_per_level: int = 20,
    ) -> PerformanceVerificationReport:
        """Run configured P4-04 gates and return a commit/build-tied verification report."""
        validation = validate_performance_plan(plan)
        if not validation.valid:
            raise PerformancePlanValidationError(
                "Performance verification plan failed validation", validation
            )

        env = asdict(
            EnvironmentInfo.capture(
                metadata={
                    "commit_sha": plan.assumptions.commit_sha,
                    "build_id": plan.assumptions.build_id,
                    "deterministic_seed": plan.deterministic_seed,
                }
            )
        )

        load_results: list[LoadTestResult] = []
        failed_gates: list[str] = []
        all_violations: list[BudgetViolation] = []

        for name, op in (workloads or {}).items():
            res = self.load_tester.run_workload(
                workload_name=name,
                workload_type=plan.assumptions.workload_type,
                operation=op,
                iterations=load_iterations,
                budget=plan.load_budget,
                build_revision=f"{plan.assumptions.commit_sha}:{plan.assumptions.build_id}",
                concurrency=load_concurrency,
            )
            load_results.append(res)
            if not res.passed:
                failed_gates.append(f"load:{name}")
                all_violations.extend(res.violations)

        resource_result: ResourceProfileResult | None = None
        if resource_operation is not None:
            resource_result = self.resource_verifier.profile(
                operation=resource_operation,
                budget=plan.resource_budget,
                iterations=resource_iterations,
            )
            if not resource_result.passed:
                failed_gates.append("resource_limits")
                all_violations.extend(resource_result.violations)

        database_result: DatabaseProfileResult | None = None
        if plan.database_budget is not None:
            if sqlite_connection is not None and sqlite_queries is not None:
                database_result = self.db_profiler.profile_sqlite_queries(
                    connection=sqlite_connection,
                    queries=sqlite_queries,
                    budget=plan.database_budget,
                )
            elif db_records is not None:
                database_result = self.db_profiler.evaluate_records(
                    records=db_records,
                    budget=plan.database_budget,
                )
            if database_result is not None and not database_result.passed:
                failed_gates.append("database_profiling")
                all_violations.extend(database_result.violations)

        frontend_result: FrontendPerformanceResult | None = None
        if plan.frontend_budget is not None and frontend_samples is not None:
            frontend_result = self.frontend_checker.evaluate_samples(
                samples=frontend_samples,
                budget=plan.frontend_budget,
            )
            if not frontend_result.passed:
                failed_gates.append("frontend_performance")
                all_violations.extend(frontend_result.violations)

        concurrency_result: ConcurrencyBackpressureResult | None = None
        if plan.concurrency_budget is not None and concurrency_operation is not None:
            concurrency_result = self.concurrency_verifier.verify(
                operation=concurrency_operation,
                budget=plan.concurrency_budget,
                requests_per_level=concurrency_requests_per_level,
            )
            if not concurrency_result.passed:
                failed_gates.append("concurrency_backpressure")
                all_violations.extend(concurrency_result.violations)

        reused = sorted(set(plan.reused_capabilities) | set(DEFAULT_REUSED_CAPABILITIES))
        fingerprint = compute_reproducibility_fingerprint(plan)

        return PerformanceVerificationReport(
            report_id=f"perf-{uuid.uuid4().hex[:12]}",
            project_slug=plan.assumptions.project_slug,
            commit_sha=plan.assumptions.commit_sha,
            build_id=plan.assumptions.build_id,
            reproducibility_fingerprint=fingerprint,
            deterministic_seed=plan.deterministic_seed,
            assumptions=plan.assumptions,
            environment=env,
            load_results=load_results,
            resource_result=resource_result,
            database_result=database_result,
            frontend_result=frontend_result,
            concurrency_result=concurrency_result,
            failed_gates=failed_gates,
            violations=all_violations,
            passed=len(failed_gates) == 0,
            reused_capabilities=reused,
        )


class PerformanceVerificationRegistry:
    """In-memory registry for P4-04 verification reports used by the Control Plane API."""

    def __init__(self, harness: PerformanceVerificationHarness | None = None) -> None:
        self._harness = harness or PerformanceVerificationHarness()
        self._reports: dict[str, PerformanceVerificationReport] = {}

    def validate(self, plan: PerformanceVerificationPlan) -> PerformancePlanValidationResult:
        return validate_performance_plan(plan)

    def record(self, report: PerformanceVerificationReport) -> PerformanceVerificationReport:
        self._reports[report.report_id] = report
        return report

    def run_and_record(
        self,
        plan: PerformanceVerificationPlan,
        **kwargs: Any,
    ) -> PerformanceVerificationReport:
        report = self._harness.verify(plan, **kwargs)
        return self.record(report)

    def get(self, report_id: str) -> PerformanceVerificationReport | None:
        return self._reports.get(report_id)

    def list_all(self) -> list[PerformanceVerificationReport]:
        return list(self._reports.values())


def to_independent_gate_evidence(
    report: PerformanceVerificationReport,
) -> dict[str, GateEvidence]:
    """Export a P4-04 report as IndependentProductVerifier GateEvidence."""
    p95_summary = (
        ", ".join(
            f"{r.workload_name}:p50={r.latency.p50_ms:.2f}ms/p95={r.latency.p95_ms:.2f}ms/"
            f"p99={r.latency.p99_ms:.2f}ms/rps={r.throughput_rps:.1f}"
            for r in report.load_results
        )
        or "no_load_workloads"
    )
    summary = (
        f"commit={report.commit_sha} build={report.build_id} "
        f"fingerprint={report.reproducibility_fingerprint[:12]} "
        f"passed={report.passed} failed_gates={report.failed_gates} [{p95_summary}]"
    )
    return {
        "performance_and_load_tests": GateEvidence(
            passed=report.passed,
            evidence_summary=summary,
        )
    }
