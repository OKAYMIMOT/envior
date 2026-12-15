"""PR 1.8 (LM-04) — Qwen Benchmark and Qualification Harness data models.

Reuses existing ENVIOR L3-verified data models from:
- `packages.common_models.local_model_benchmark` (ModelBenchmarkConfig, QualitySummary, SpeedSummary)
- `packages.common_models.specialist_profiles` (ModelQualificationRecord, QualificationStatus, SpecialistProfileId)
- `packages.common_models.qwen_model_registry` (HardwareProfile, L3_VERIFIED_CAPABILITIES)
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from packages.common_models.local_model_benchmark import (
    ModelBenchmarkConfig,
    QualitySummary,
    SpeedSummary,
)
from packages.common_models.qwen_model_registry import (
    L3_VERIFIED_CAPABILITIES,
    HardwareProfile,
)
from packages.common_models.specialist_profiles import (
    ModelQualificationRecord,
    QualificationStatus,
    SpecialistProfileId,
)

__all__ = [
    "L3_VERIFIED_CAPABILITIES",
    "CandidateQualificationOutcome",
    "CaseEvaluationResult",
    "QualificationCase",
    "QualificationRunReport",
    "RegressionReport",
    "SpecialistEvaluationSuite",
]


class QualificationCase(BaseModel):
    """A single reproducible evaluation case within a specialist suite."""

    case_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    input_payload: dict[str, Any] = Field(default_factory=dict)
    expected_keywords: list[str] = Field(default_factory=list)
    expected_schema_keys: list[str] = Field(default_factory=list)
    forbidden_claims: list[str] = Field(default_factory=list)
    ground_truth_reference: str | None = None
    is_adversarial: bool = False
    is_held_out: bool = True
    max_tokens: int = Field(default=512, gt=0)

    @field_validator("case_id", "title", "prompt")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must be a non-empty string.")
        return cleaned


class SpecialistEvaluationSuite(BaseModel):
    """Fixed, versioned evaluation suite for a single specialist profile."""

    suite_id: str = Field(min_length=1)
    profile_id: SpecialistProfileId
    dataset_version: str = Field(default="1.0.0", min_length=1)
    description: str = Field(min_length=1)
    minimum_threshold: float = Field(ge=0.0, le=1.0)
    regression_threshold: float = Field(default=0.05, ge=0.0, le=1.0)
    cases: list[QualificationCase] = Field(min_length=2)

    @field_validator("suite_id", "dataset_version", "description")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must be a non-empty string.")
        return cleaned


class CaseEvaluationResult(BaseModel):
    """Raw evaluation result for one candidate model on one QualificationCase."""

    case_id: str
    is_adversarial: bool = False
    raw_output: str = ""
    correctness_score: float = Field(default=0.0, ge=0.0, le=1.0)
    schema_valid: bool | None = None
    unsupported_claim_detected: bool = False
    task_completed: bool = False
    latency_ms: float = Field(default=0.0, ge=0.0)
    time_to_first_token_ms: float = Field(default=0.0, ge=0.0)
    tokens_per_second: float = Field(default=0.0, ge=0.0)
    output_tokens: int = Field(default=0, ge=0)
    memory_mb: float = Field(default=0.0, ge=0.0)
    failed: bool = False
    error_message: str | None = None
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RegressionReport(BaseModel):
    """Comparison of a candidate's current quality against a prior baseline run."""

    baseline_run_id: str
    baseline_quality_score: float = Field(ge=0.0, le=1.0)
    current_quality_score: float = Field(ge=0.0, le=1.0)
    quality_delta: float
    regression_threshold: float = Field(ge=0.0, le=1.0)
    regression_detected: bool = False


class CandidateQualificationOutcome(BaseModel):
    """Aggregated quality, speed, and qualification verdict for one candidate."""

    config: ModelBenchmarkConfig
    profile_id: str
    suite_id: str
    dataset_version: str
    cases_evaluated: int = Field(ge=0)
    quality: QualitySummary
    speed: SpeedSummary
    unsupported_claim_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    adversarial_pass_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    passed_thresholds: bool = False
    failure_reasons: list[str] = Field(default_factory=list)
    qualification_status: QualificationStatus = QualificationStatus.DEGRADED
    qualification_record: ModelQualificationRecord | None = None
    regression: RegressionReport | None = None
    case_results: list[CaseEvaluationResult] = Field(default_factory=list)


class QualificationRunReport(BaseModel):
    """Full persisted report for a specialist profile qualification run."""

    run_id: str
    profile_id: str
    suite_id: str
    dataset_version: str
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    hardware_profile: HardwareProfile
    independent_evaluator: bool = True
    candidates: list[CandidateQualificationOutcome] = Field(default_factory=list)
    recommended_primary_model_id: str | None = None
    recommended_fallback_model_ids: list[str] = Field(default_factory=list)
    has_tested_fallback: bool = False
    no_fallback_reason: str | None = None
