"""LM-11 — Independent Model and Specialist Evaluation data models.

Evaluates each (model_id, profile_id) combination against held-out tasks across
correctness, schema compliance, evidence fidelity, tool-use success, coding tests,
defect detection, latency, memory, and failure rates. Agent self-reports are
explicitly treated as untrusted and checked for discrepancies against independent
verification results.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator

from packages.common_models.specialist_profiles import SpecialistProfileId

__all__ = [
    "CandidateTaskSubmission",
    "EvaluationVerdict",
    "HeldOutSuiteRegistration",
    "HeldOutTaskSpec",
    "IndependentEvaluationRequest",
    "IndependentTaskVerdict",
    "ModelComparisonEntry",
    "ModelProfileEvaluationRun",
]


class EvaluationVerdict(StrEnum):
    """Independent evaluation verdict for a task or model/profile run."""

    PASSED = "passed"
    FAILED = "failed"
    DEGRADED = "degraded"
    ERROR = "error"
    UNVERIFIED = "unverified"


class HeldOutTaskSpec(BaseModel):
    """A single held-out evaluation task for a specialist profile."""

    task_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    profile_id: SpecialistProfileId
    prompt: str = Field(min_length=1)
    is_held_out: bool = True
    expected_keywords: list[str] = Field(default_factory=list)
    expected_schema_keys: list[str] = Field(default_factory=list)
    required_citations: list[str] = Field(default_factory=list)
    forbidden_claims: list[str] = Field(default_factory=list)
    expected_tool_calls: int = Field(default=0, ge=0)
    requires_coding_tests: bool = False
    expected_defects: list[str] = Field(default_factory=list)
    latency_budget_ms: float = Field(default=15000.0, gt=0.0)
    memory_budget_mb: float = Field(default=16384.0, gt=0.0)

    @field_validator("task_id", "title", "prompt")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must be a non-empty string.")
        return cleaned


class HeldOutSuiteRegistration(BaseModel):
    """Request payload to register a versioned held-out evaluation suite."""

    suite_id: str = Field(min_length=1)
    profile_id: SpecialistProfileId
    dataset_version: str = Field(default="1.0.0", min_length=1)
    description: str = Field(min_length=1)
    tasks: list[HeldOutTaskSpec] = Field(min_length=1)


class CandidateTaskSubmission(BaseModel):
    """Observed output and telemetry for one model/profile attempt on a held-out task."""

    task_id: str = Field(min_length=1)
    raw_output: str = ""
    parsed_json: dict[str, Any] | None = None
    citations: list[str] = Field(default_factory=list)
    tool_calls_executed: int = Field(default=0, ge=0)
    tool_calls_succeeded: int = Field(default=0, ge=0)
    coding_tests_passed: int = Field(default=0, ge=0)
    coding_tests_total: int = Field(default=0, ge=0)
    detected_defects: list[str] = Field(default_factory=list)
    latency_ms: float = Field(default=0.0, ge=0.0)
    memory_mb: float = Field(default=0.0, ge=0.0)
    failed: bool = False
    error_message: str | None = None
    agent_self_reported_pass: bool = False


class IndependentTaskVerdict(BaseModel):
    """Independent verification result for a single held-out task."""

    task_id: str
    model_id: str
    profile_id: SpecialistProfileId
    verdict: EvaluationVerdict
    correctness_score: float = Field(default=0.0, ge=0.0, le=1.0)
    schema_compliant: bool | None = None
    evidence_fidelity_score: float = Field(default=1.0, ge=0.0, le=1.0)
    unsupported_claims_found: list[str] = Field(default_factory=list)
    tool_use_success_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    coding_test_pass_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    defect_detection_score: float | None = Field(default=None, ge=0.0, le=1.0)
    false_positive_defects: list[str] = Field(default_factory=list)
    missed_critical_defects: list[str] = Field(default_factory=list)
    latency_ms: float = Field(default=0.0, ge=0.0)
    memory_mb: float = Field(default=0.0, ge=0.0)
    within_resource_budget: bool = True
    failed: bool = False
    agent_self_reported_pass: bool = False
    self_report_discrepancy: bool = False
    task_composite_score: float = Field(default=0.0, ge=0.0, le=1.0)
    notes: list[str] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class IndependentEvaluationRequest(BaseModel):
    """Request to independently evaluate a (model_id, profile_id) against a held-out suite."""

    model_id: str = Field(min_length=1)
    profile_id: SpecialistProfileId
    suite_id: str = Field(min_length=1)
    submissions: list[CandidateTaskSubmission] = Field(min_length=1)
    baseline_run_id: str | None = None
    pass_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    regression_threshold: float = Field(default=0.05, ge=0.0, le=1.0)


class ModelProfileEvaluationRun(BaseModel):
    """Aggregated independent evaluation report for a (model_id, profile_id) pair."""

    run_id: str
    model_id: str
    profile_id: SpecialistProfileId
    suite_id: str
    dataset_version: str
    verdict: EvaluationVerdict
    total_tasks: int = Field(ge=0)
    passed_tasks: int = Field(ge=0)
    failed_tasks: int = Field(ge=0)
    failure_rate: float = Field(ge=0.0, le=1.0)
    avg_correctness: float = Field(ge=0.0, le=1.0)
    schema_compliance_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    avg_evidence_fidelity: float = Field(ge=0.0, le=1.0)
    avg_tool_use_success: float | None = Field(default=None, ge=0.0, le=1.0)
    avg_coding_test_pass_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    avg_defect_detection: float | None = Field(default=None, ge=0.0, le=1.0)
    avg_latency_ms: float = Field(ge=0.0)
    p95_latency_ms: float = Field(ge=0.0)
    max_memory_mb: float = Field(ge=0.0)
    self_report_discrepancy_count: int = Field(default=0, ge=0)
    composite_score: float = Field(ge=0.0, le=1.0)
    pass_threshold: float = Field(ge=0.0, le=1.0)
    baseline_run_id: str | None = None
    score_delta: float | None = None
    regression_detected: bool = False
    task_verdicts: list[IndependentTaskVerdict] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ModelComparisonEntry(BaseModel):
    """Ranked comparison entry for a model evaluated on a specialist profile."""

    model_id: str
    latest_run_id: str
    verdict: EvaluationVerdict
    composite_score: float = Field(ge=0.0, le=1.0)
    failure_rate: float = Field(ge=0.0, le=1.0)
    avg_latency_ms: float = Field(ge=0.0)
    max_memory_mb: float = Field(ge=0.0)
    self_report_discrepancy_count: int = Field(ge=0)
    evaluated_at: datetime
