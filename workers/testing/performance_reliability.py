"""Performance and reliability testing runner with target comparison and environment recording."""

from __future__ import annotations

import json
import os
import platform
import socket
import time
import tracemalloc
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass
class EnvironmentInfo:
    """Recorded execution environment metadata."""

    platform: str
    python_version: str
    cpu_count: int
    hostname: str
    recorded_at: str
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def capture(cls, metadata: dict[str, Any] | None = None) -> EnvironmentInfo:
        """Capture current host and runtime environment details."""
        return cls(
            platform=platform.platform(),
            python_version=platform.python_version(),
            cpu_count=os.cpu_count() or 1,
            hostname=socket.gethostname(),
            recorded_at=datetime.now(UTC).isoformat(),
            metadata=dict(metadata or {}),
        )


@dataclass
class PerformanceTarget:
    """Explicit performance and reliability thresholds."""

    max_avg_latency_ms: float | None = None
    max_p50_latency_ms: float | None = None
    max_p95_latency_ms: float | None = None
    max_p99_latency_ms: float | None = None
    min_throughput_rps: float | None = None
    max_peak_memory_kb: float | None = None
    max_cpu_time_ms: float | None = None
    max_error_rate: float | None = 0.0


@dataclass
class PerformanceMetrics:
    """Measured latency, throughput, resource use, and failure behavior."""

    total_requests: int
    successful_requests: int
    failed_requests: int
    error_rate: float
    total_duration_ms: float
    min_latency_ms: float
    avg_latency_ms: float
    p95_latency_ms: float
    max_latency_ms: float
    throughput_rps: float
    peak_memory_kb: float
    errors: list[str] = field(default_factory=list)
    p50_latency_ms: float = 0.0
    p99_latency_ms: float = 0.0
    cpu_time_ms: float = 0.0


@dataclass
class TargetComparison:
    """Comparison of a measured metric against an explicit target."""

    metric: str
    operator: str
    target: float
    actual: float
    passed: bool


@dataclass
class PerformanceReliabilityReport:
    """Machine-readable performance and reliability report."""

    test_name: str
    build_revision: str
    passed: bool
    metrics: PerformanceMetrics
    targets: PerformanceTarget
    comparisons: list[TargetComparison]
    environment: EnvironmentInfo
    executed_at: str

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation."""
        return asdict(self)

    def to_json(self) -> str:
        """Return a machine-readable JSON string representation."""
        return json.dumps(self.to_dict(), indent=2)


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    idx = int(round((pct / 100.0) * (len(sorted_values) - 1)))
    idx = max(0, min(idx, len(sorted_values) - 1))
    return sorted_values[idx]


def _compare_targets(
    metrics: PerformanceMetrics, targets: PerformanceTarget
) -> list[TargetComparison]:
    checks: list[tuple[str, str, float | None, float]] = [
        ("avg_latency_ms", "<=", targets.max_avg_latency_ms, metrics.avg_latency_ms),
        ("p50_latency_ms", "<=", targets.max_p50_latency_ms, metrics.p50_latency_ms),
        ("p95_latency_ms", "<=", targets.max_p95_latency_ms, metrics.p95_latency_ms),
        ("p99_latency_ms", "<=", targets.max_p99_latency_ms, metrics.p99_latency_ms),
        ("throughput_rps", ">=", targets.min_throughput_rps, metrics.throughput_rps),
        ("peak_memory_kb", "<=", targets.max_peak_memory_kb, metrics.peak_memory_kb),
        ("cpu_time_ms", "<=", targets.max_cpu_time_ms, metrics.cpu_time_ms),
        ("error_rate", "<=", targets.max_error_rate, metrics.error_rate),
    ]
    comparisons: list[TargetComparison] = []
    for metric, op, target, actual in checks:
        if target is None:
            continue
        passed = actual <= target if op == "<=" else actual >= target
        comparisons.append(
            TargetComparison(
                metric=metric,
                operator=op,
                target=target,
                actual=actual,
                passed=passed,
            )
        )
    return comparisons


class PerformanceReliabilityRunner:
    """Runs operations under load to measure performance, resources, and reliability."""

    def run(
        self,
        test_name: str,
        operation: Callable[[], Any],
        iterations: int,
        targets: PerformanceTarget,
        build_revision: str,
        concurrency: int = 1,
        env_metadata: dict[str, Any] | None = None,
    ) -> PerformanceReliabilityReport:
        """Execute operation for given iterations, compare against targets, and record environment."""
        if not build_revision or not build_revision.strip():
            raise ValueError("build_revision must be a non-empty string")
        if iterations <= 0:
            raise ValueError("iterations must be greater than 0")
        if concurrency <= 0:
            raise ValueError("concurrency must be greater than 0")

        environment = EnvironmentInfo.capture(metadata=env_metadata)
        latencies_ms: list[float] = []
        errors: list[str] = []
        successful = 0
        failed = 0

        def _invoke() -> tuple[float, str | None]:
            start = time.perf_counter()
            try:
                operation()
                return (time.perf_counter() - start) * 1000.0, None
            except Exception as exc:  # noqa: BLE001
                return (time.perf_counter() - start) * 1000.0, f"{type(exc).__name__}: {exc}"

        was_tracing = tracemalloc.is_tracing()
        if not was_tracing:
            tracemalloc.start()
        else:
            tracemalloc.reset_peak()

        suite_start = time.perf_counter()
        cpu_start = time.process_time()
        if concurrency == 1:
            for _ in range(iterations):
                lat, err = _invoke()
                latencies_ms.append(lat)
                if err is None:
                    successful += 1
                else:
                    failed += 1
                    errors.append(err)
        else:
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                futures = [pool.submit(_invoke) for _ in range(iterations)]
                for fut in as_completed(futures):
                    lat, err = fut.result()
                    latencies_ms.append(lat)
                    if err is None:
                        successful += 1
                    else:
                        failed += 1
                        errors.append(err)

        total_duration_s = max(time.perf_counter() - suite_start, 1e-9)
        cpu_time_ms = max((time.process_time() - cpu_start) * 1000.0, 0.0)
        _, peak_bytes = tracemalloc.get_traced_memory()
        if not was_tracing:
            tracemalloc.stop()

        sorted_lat = sorted(latencies_ms)
        metrics = PerformanceMetrics(
            total_requests=iterations,
            successful_requests=successful,
            failed_requests=failed,
            error_rate=failed / iterations,
            total_duration_ms=total_duration_s * 1000.0,
            min_latency_ms=sorted_lat[0],
            avg_latency_ms=sum(sorted_lat) / len(sorted_lat),
            p50_latency_ms=_percentile(sorted_lat, 50.0),
            p95_latency_ms=_percentile(sorted_lat, 95.0),
            p99_latency_ms=_percentile(sorted_lat, 99.0),
            max_latency_ms=sorted_lat[-1],
            throughput_rps=iterations / total_duration_s,
            peak_memory_kb=peak_bytes / 1024.0,
            cpu_time_ms=cpu_time_ms,
            errors=errors,
        )

        comparisons = _compare_targets(metrics, targets)
        overall_passed = all(c.passed for c in comparisons)

        return PerformanceReliabilityReport(
            test_name=test_name,
            build_revision=build_revision,
            passed=overall_passed,
            metrics=metrics,
            targets=targets,
            comparisons=comparisons,
            environment=environment,
            executed_at=datetime.now(UTC).isoformat(),
        )
