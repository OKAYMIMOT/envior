"""Common Pydantic v2 data models for PR IA-24: Performance, Reliability, and Regression Hardening."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class HardeningCategory(str, Enum):
    """Categories of reliability, resilience, and regression hardening checks."""

    REPEATED_WORKFLOW = "repeated_workflow"
    MODEL_RESTART = "model_restart"
    INTERRUPTED_INFERENCE = "interrupted_inference"
    TASK_CANCELLATION = "task_cancellation"
    RESOURCE_EXHAUSTION = "resource_exhaustion"
    CONCURRENT_REQUESTS = "concurrent_requests"
    PROVIDER_UNAVAILABILITY = "provider_unavailability"
    CORRUPTED_OUTPUT = "corrupted_output"
    PERMISSION_VIOLATION = "permission_violation"
    MEMORY_REGRESSION = "memory_regression"
    WORKFLOW_RECOVERY = "workflow_recovery"
    LONG_RUNNING = "long_running"


class ScenarioOutcome(BaseModel):
    """Structured result of a single hardening or fault-injection scenario."""

    scenario_id: str
    category: HardeningCategory
    passed: bool
    duration_ms: float = Field(ge=0.0)
    error_trace: str | None = None
    recovery_verified: bool = True
    resource_limit_respected: bool = True
    details: dict[str, Any] = Field(default_factory=dict)


class BenchmarkMetric(BaseModel):
    """Measured latency, throughput, and efficiency metrics for a runtime subsystem."""

    name: str
    iterations: int = Field(ge=1)
    total_ms: float = Field(ge=0.0)
    avg_ms: float = Field(ge=0.0)
    p95_ms: float = Field(ge=0.0)
    throughput_ops_per_sec: float = Field(ge=0.0)
    session_reuse_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    token_efficiency_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    baseline_target_ms: float | None = Field(default=None, ge=0.0)
    within_baseline: bool = True


class PerformanceBaseline(BaseModel):
    """Documented performance baseline entry for regression tracking."""

    metric_name: str
    target_value: float
    measured_value: float
    unit: str
    within_target: bool


class KnownLimitation(BaseModel):
    """Explicitly reported remaining limitation after hardening verification."""

    limitation_id: str
    component: str
    description: str
    mitigation: str
    severity: str = "medium"


class HardeningReport(BaseModel):
    """Complete evidence-backed hardening and regression report for PR IA-24."""

    run_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    scenarios: list[ScenarioOutcome] = Field(default_factory=list)
    benchmarks: list[BenchmarkMetric] = Field(default_factory=list)
    baselines: list[PerformanceBaseline] = Field(default_factory=list)
    limitations: list[KnownLimitation] = Field(default_factory=list)
    critical_regressions: int = Field(default=0, ge=0)
    overall_passed: bool = True
    summary: str = ""
