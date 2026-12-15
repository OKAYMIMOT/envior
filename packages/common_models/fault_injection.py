"""P4-05 Reliability, Fault Injection, and Recovery Data Models.

Typed Pydantic schemas for isolated fault injection plans, bounded/idempotent
retry policies, visible/recoverable failed job records, data integrity proofs,
and machine-readable recovery reports.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class FaultScenarioType(StrEnum):
    """Canonical fault-injection scenarios required by P4-05."""

    DATABASE_UNAVAILABLE = "database_unavailable"
    QUEUE_DELAYED_OR_DUPLICATED = "queue_delayed_or_duplicated"
    EXTERNAL_API_TIMEOUT_RATE_LIMIT = "external_api_timeout_rate_limit"
    MODEL_PROVIDER_OUTAGE = "model_provider_outage"
    WORKER_CRASH_RESTART = "worker_crash_restart"
    PARTIAL_DEPLOYMENT = "partial_deployment"
    INTERRUPTED_WORKFLOW = "interrupted_workflow"
    DUPLICATE_EVENT_DELIVERY = "duplicate_event_delivery"
    DISK_RESOURCE_EXHAUSTION = "disk_resource_exhaustion"


ALL_FAULT_SCENARIOS: tuple[FaultScenarioType, ...] = tuple(FaultScenarioType)


class ExecutionEnvironmentTier(StrEnum):
    """Environment classification used to enforce isolated fault injection."""

    ISOLATED_TEST = "isolated_test"
    SANDBOX = "sandbox"
    EPHEMERAL_CI = "ephemeral_ci"
    STAGING = "staging"
    PRODUCTION = "production"


ALLOWED_ISOLATION_TIERS: frozenset[ExecutionEnvironmentTier] = frozenset(
    {
        ExecutionEnvironmentTier.ISOLATED_TEST,
        ExecutionEnvironmentTier.SANDBOX,
        ExecutionEnvironmentTier.EPHEMERAL_CI,
    }
)

# Safe upper bound for simulated disk/resource exhaustion tests (64 MiB).
MAX_SAFE_DISK_QUOTA_BYTES = 64 * 1024 * 1024


class IsolationContext(BaseModel):
    """Explicit isolation metadata required before any fault injection may run."""

    model_config = ConfigDict(frozen=True)

    environment_tier: ExecutionEnvironmentTier = ExecutionEnvironmentTier.ISOLATED_TEST
    isolated: bool = True
    sandbox_id: str = Field(min_length=1, default="local-isolated-sandbox")
    workspace_root: str | None = None
    max_disk_quota_bytes: int = Field(default=65_536, ge=256)
    allow_production_mutation: bool = False


class RetryPolicy(BaseModel):
    """Bounded, idempotent retry policy."""

    model_config = ConfigDict(frozen=True)

    max_attempts: int = Field(default=3, ge=1, le=20)
    base_backoff_ms: float = Field(default=1.0, ge=0.0, le=5_000.0)
    max_backoff_ms: float = Field(default=25.0, ge=0.0, le=30_000.0)
    require_idempotency_key: bool = True


class FailedJobRecord(BaseModel):
    """Visible and recoverable record of a job that failed under fault injection."""

    job_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    scenario: FaultScenarioType
    status: str = Field(pattern="^(failed|recovered|dead_letter)$")
    attempts: int = Field(ge=1)
    max_attempts: int = Field(ge=1)
    last_error: str = Field(min_length=1)
    payload_sha256: str = Field(min_length=64, max_length=64)
    visible_in_dlq: bool = True
    recoverable: bool = True
    recovered_at: str | None = None


class DataIntegrityReport(BaseModel):
    """Evidence proving no silent data loss occurred during fault and recovery."""

    expected_records: int = Field(ge=0)
    persisted_records: int = Field(ge=0)
    duplicate_writes_prevented: int = Field(ge=0, default=0)
    silent_data_loss_detected: bool = False
    checksum_before: str = Field(min_length=64, max_length=64)
    checksum_after: str = Field(min_length=64, max_length=64)
    integrity_verified: bool = True


class FaultScenarioResult(BaseModel):
    """Measured reliability, retry, visibility, and recovery result for one scenario."""

    scenario: FaultScenarioType
    passed: bool
    attempts_made: int = Field(ge=1)
    retry_bounded: bool
    idempotent: bool
    failed_jobs_visible: bool
    failed_jobs_recoverable: bool
    recovery_time_ms: float = Field(ge=0.0)
    data_integrity: DataIntegrityReport
    failed_jobs: list[FailedJobRecord] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class FaultInjectionPlan(BaseModel):
    """Request plan to execute one or more fault-injection and recovery tests."""

    project_slug: str = Field(min_length=1)
    build_revision: str = Field(min_length=1)
    isolation: IsolationContext = Field(default_factory=IsolationContext)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    scenarios: list[FaultScenarioType] = Field(default_factory=lambda: list(ALL_FAULT_SCENARIOS))


class FaultInjectionReport(BaseModel):
    """Machine-readable aggregate report for a P4-05 fault-injection suite run."""

    report_id: str = Field(min_length=1)
    project_slug: str = Field(min_length=1)
    build_revision: str = Field(min_length=1)
    passed: bool
    isolation: IsolationContext
    environment: dict[str, Any] = Field(default_factory=dict)
    scenarios_executed: int = Field(ge=0)
    scenarios_passed: int = Field(ge=0)
    scenarios_failed: int = Field(ge=0)
    total_recovery_time_ms: float = Field(ge=0.0)
    silent_data_loss_count: int = Field(ge=0)
    all_retries_bounded: bool
    all_idempotent: bool
    all_failed_jobs_visible_and_recoverable: bool
    results: list[FaultScenarioResult] = Field(default_factory=list)
    reused_capabilities: list[str] = Field(default_factory=list)
    artifact_sha256: str = Field(min_length=64, max_length=64)
    executed_at: str = Field(min_length=1)
