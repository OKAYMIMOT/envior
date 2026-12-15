"""P4-04 Performance and Resource Verification Data Models.

Typed Pydantic v2 contracts for workload-specific load testing, latency/throughput
budgets (p50/p95/p99), memory/CPU limits, database query profiling, frontend
performance checks, concurrency/backpressure testing, and commit/build-tied
reproducible verification reports.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class WorkloadType(StrEnum):
    """Supported workload profiles for project-specific performance testing."""

    API_READ = "api_read"
    API_WRITE = "api_write"
    MIXED_CRUD = "mixed_crud"
    BATCH_JOB = "batch_job"
    STREAMING = "streaming"
    FRONTEND_RENDER = "frontend_render"


class GateSeverity(StrEnum):
    """Severity of a performance or resource budget violation."""

    ERROR = "error"
    WARNING = "warning"


class WorkloadAssumptions(BaseModel):
    """Explicit workload assumptions required for every verified project."""

    model_config = ConfigDict(extra="forbid")

    project_slug: str = Field(min_length=1, max_length=128)
    commit_sha: str = Field(min_length=4, max_length=64)
    build_id: str = Field(min_length=1, max_length=128)
    workload_type: WorkloadType = WorkloadType.MIXED_CRUD
    expected_rps: float = Field(gt=0.0)
    peak_concurrent_users: int = Field(ge=1)
    dataset_size_rows: int = Field(default=1000, ge=0)
    payload_size_bytes: int = Field(default=1024, ge=0)
    notes: str = Field(default="", max_length=1000)

    @field_validator("project_slug", "commit_sha", "build_id")
    @classmethod
    def _must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must be a non-empty string")
        return stripped


class LatencyThroughputBudget(BaseModel):
    """Latency percentile (p50/p95/p99), throughput, and error-rate budgets."""

    model_config = ConfigDict(extra="forbid")

    max_p50_latency_ms: float | None = Field(default=None, gt=0.0)
    max_p95_latency_ms: float | None = Field(default=None, gt=0.0)
    max_p99_latency_ms: float | None = Field(default=None, gt=0.0)
    min_throughput_rps: float | None = Field(default=None, gt=0.0)
    max_error_rate: float = Field(default=0.0, ge=0.0, le=1.0)


class ResourceLimitBudget(BaseModel):
    """Memory and CPU resource ceilings enforced on the verification gate."""

    model_config = ConfigDict(extra="forbid")

    max_peak_memory_kb: float | None = Field(default=None, gt=0.0)
    max_memory_delta_kb: float | None = Field(default=None, ge=0.0)
    max_cpu_time_ms: float | None = Field(default=None, gt=0.0)
    max_cpu_utilization_pct: float | None = Field(default=None, gt=0.0)


class DatabaseQueryBudget(BaseModel):
    """Database query profiling limits including N+1 and full-table-scan guards."""

    model_config = ConfigDict(extra="forbid")

    max_query_count: int | None = Field(default=None, ge=1)
    max_total_query_time_ms: float | None = Field(default=None, gt=0.0)
    max_single_query_ms: float | None = Field(default=None, gt=0.0)
    max_p95_query_ms: float | None = Field(default=None, gt=0.0)
    max_n_plus_one_repeats: int | None = Field(default=5, ge=2)
    disallow_full_table_scans: bool = False


class FrontendPerformanceBudget(BaseModel):
    """Frontend performance budgets for server-rendered or SPA views."""

    model_config = ConfigDict(extra="forbid")

    max_ttfb_ms: float | None = Field(default=None, gt=0.0)
    max_dom_content_loaded_ms: float | None = Field(default=None, gt=0.0)
    max_lcp_ms: float | None = Field(default=None, gt=0.0)
    max_cls: float | None = Field(default=None, ge=0.0)
    max_bundle_size_kb: float | None = Field(default=None, gt=0.0)
    max_asset_count: int | None = Field(default=None, ge=0)


class ConcurrencyBackpressureBudget(BaseModel):
    """Concurrency scaling and backpressure shedding thresholds."""

    model_config = ConfigDict(extra="forbid")

    concurrency_levels: list[int] = Field(default_factory=lambda: [1, 4, 8], min_length=1)
    max_in_flight: int | None = Field(default=None, ge=1)
    max_rejection_rate: float = Field(default=0.25, ge=0.0, le=1.0)
    max_error_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    max_latency_degradation_ratio: float | None = Field(default=None, ge=1.0)
    require_graceful_shedding: bool = False

    @field_validator("concurrency_levels")
    @classmethod
    def _validate_levels(cls, levels: list[int]) -> list[int]:
        if any(lvl < 1 for lvl in levels):
            raise ValueError("all concurrency_levels must be >= 1")
        return sorted(set(levels))


class LatencyPercentiles(BaseModel):
    """Standard latency distribution statistics including p50/p95/p99."""

    model_config = ConfigDict(extra="forbid")

    min_ms: float = Field(ge=0.0)
    avg_ms: float = Field(ge=0.0)
    p50_ms: float = Field(ge=0.0)
    p95_ms: float = Field(ge=0.0)
    p99_ms: float = Field(ge=0.0)
    max_ms: float = Field(ge=0.0)


class BudgetViolation(BaseModel):
    """A single recorded budget or resource-limit breach."""

    model_config = ConfigDict(extra="forbid")

    gate: str
    metric: str
    operator: str
    budget: float
    actual: float
    severity: GateSeverity = GateSeverity.ERROR
    message: str


class LoadTestResult(BaseModel):
    """Measured result of a workload-specific load test."""

    model_config = ConfigDict(extra="forbid")

    workload_name: str
    workload_type: WorkloadType
    iterations: int = Field(ge=1)
    concurrency: int = Field(ge=1)
    successful_requests: int = Field(ge=0)
    failed_requests: int = Field(ge=0)
    error_rate: float = Field(ge=0.0, le=1.0)
    total_duration_ms: float = Field(ge=0.0)
    throughput_rps: float = Field(ge=0.0)
    latency: LatencyPercentiles
    peak_memory_kb: float = Field(ge=0.0)
    cpu_time_ms: float = Field(ge=0.0)
    passed: bool
    violations: list[BudgetViolation] = Field(default_factory=list)


class ResourceProfileResult(BaseModel):
    """Measured memory and CPU resource utilization."""

    model_config = ConfigDict(extra="forbid")

    peak_memory_kb: float = Field(ge=0.0)
    memory_delta_kb: float
    cpu_time_ms: float = Field(ge=0.0)
    wall_time_ms: float = Field(ge=0.0)
    cpu_utilization_pct: float = Field(ge=0.0)
    passed: bool
    violations: list[BudgetViolation] = Field(default_factory=list)


class DatabaseQueryRecord(BaseModel):
    """Single profiled SQL query execution."""

    model_config = ConfigDict(extra="forbid")

    sql: str
    normalized_sql: str
    duration_ms: float = Field(ge=0.0)
    full_table_scan: bool = False


class DatabaseProfileResult(BaseModel):
    """Aggregated database query profiling results."""

    model_config = ConfigDict(extra="forbid")

    query_count: int = Field(ge=0)
    total_query_time_ms: float = Field(ge=0.0)
    latency: LatencyPercentiles
    slow_queries: list[DatabaseQueryRecord] = Field(default_factory=list)
    n_plus_one_patterns: dict[str, int] = Field(default_factory=dict)
    full_table_scan_queries: list[str] = Field(default_factory=list)
    passed: bool
    violations: list[BudgetViolation] = Field(default_factory=list)


class FrontendMetricsSample(BaseModel):
    """Measured frontend timing and payload sample for a route."""

    model_config = ConfigDict(extra="forbid")

    route: str = Field(min_length=1)
    ttfb_ms: float = Field(ge=0.0)
    dom_content_loaded_ms: float | None = Field(default=None, ge=0.0)
    lcp_ms: float | None = Field(default=None, ge=0.0)
    cls: float | None = Field(default=None, ge=0.0)
    bundle_size_kb: float = Field(ge=0.0)
    asset_count: int = Field(ge=0)


class FrontendPerformanceResult(BaseModel):
    """Frontend performance check result across one or more routes."""

    model_config = ConfigDict(extra="forbid")

    samples: list[FrontendMetricsSample] = Field(default_factory=list)
    passed: bool
    violations: list[BudgetViolation] = Field(default_factory=list)


class ConcurrencyLevelResult(BaseModel):
    """Performance and shedding behavior at a single concurrency level."""

    model_config = ConfigDict(extra="forbid")

    concurrency: int = Field(ge=1)
    total_requests: int = Field(ge=1)
    succeeded: int = Field(ge=0)
    rejected_backpressure: int = Field(ge=0)
    errored: int = Field(ge=0)
    rejection_rate: float = Field(ge=0.0, le=1.0)
    error_rate: float = Field(ge=0.0, le=1.0)
    max_observed_in_flight: int = Field(ge=0)
    throughput_rps: float = Field(ge=0.0)
    latency: LatencyPercentiles


class ConcurrencyBackpressureResult(BaseModel):
    """Result of stepped concurrency and backpressure testing."""

    model_config = ConfigDict(extra="forbid")

    levels: list[ConcurrencyLevelResult] = Field(default_factory=list)
    latency_degradation_ratio: float = Field(ge=0.0)
    backpressure_triggered: bool = False
    graceful_shedding_verified: bool = True
    passed: bool
    violations: list[BudgetViolation] = Field(default_factory=list)


class PerformancePlanValidationIssue(BaseModel):
    """Validation issue found in a performance verification plan."""

    model_config = ConfigDict(extra="forbid")

    field: str
    message: str


class PerformancePlanValidationResult(BaseModel):
    """Validation result for a PerformanceVerificationPlan."""

    model_config = ConfigDict(extra="forbid")

    valid: bool
    issues: list[PerformancePlanValidationIssue] = Field(default_factory=list)


class PerformanceVerificationPlan(BaseModel):
    """Full P4-04 verification plan tying assumptions to budgets and seed."""

    model_config = ConfigDict(extra="forbid")

    assumptions: WorkloadAssumptions
    load_budget: LatencyThroughputBudget = Field(default_factory=LatencyThroughputBudget)
    resource_budget: ResourceLimitBudget = Field(default_factory=ResourceLimitBudget)
    database_budget: DatabaseQueryBudget | None = None
    frontend_budget: FrontendPerformanceBudget | None = None
    concurrency_budget: ConcurrencyBackpressureBudget | None = None
    deterministic_seed: int = Field(default=42, ge=0)
    reused_capabilities: list[str] = Field(default_factory=list)


class PerformanceVerificationReport(BaseModel):
    """Reproducible, commit/build-tied P4-04 performance and resource report."""

    model_config = ConfigDict(extra="forbid")

    report_id: str
    project_slug: str
    commit_sha: str
    build_id: str
    reproducibility_fingerprint: str
    deterministic_seed: int
    assumptions: WorkloadAssumptions
    environment: dict[str, Any]
    load_results: list[LoadTestResult] = Field(default_factory=list)
    resource_result: ResourceProfileResult | None = None
    database_result: DatabaseProfileResult | None = None
    frontend_result: FrontendPerformanceResult | None = None
    concurrency_result: ConcurrencyBackpressureResult | None = None
    failed_gates: list[str] = Field(default_factory=list)
    violations: list[BudgetViolation] = Field(default_factory=list)
    passed: bool
    reused_capabilities: list[str] = Field(default_factory=list)
    executed_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
