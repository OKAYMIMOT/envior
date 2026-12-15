"""P7-01 — Engineering Task Benchmark Suite data models.

Defines versioned benchmark datasets, public/held-out task splits, model/version/
prompt/tool/hardware metadata, quality/latency/cost/intervention metrics, and
pre-promotion regression gate reports.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class EngineeringTaskCategory(StrEnum):
    """All 10 engineering task categories required by P7-01."""

    REPOSITORY_ANALYSIS = "repository_analysis"
    REQUIREMENTS = "requirements"
    ARCHITECTURE = "architecture"
    CODE_GENERATION = "code_generation"
    DEBUGGING = "debugging"
    TESTS = "tests"
    SECURITY_REVIEW = "security_review"
    UI = "ui"
    RESEARCH = "research"
    LONG_HORIZON_WORKFLOW = "long_horizon_workflow"


class DatasetSplit(StrEnum):
    """Dataset partition separating visible dev tasks from hidden held-out tasks."""

    PUBLIC_DEV = "public_dev"
    HELD_OUT = "held_out"


class PromotionVerdict(StrEnum):
    """Outcome of the pre-promotion regression gate."""

    APPROVED = "approved"
    BLOCKED = "blocked"
    NEEDS_REVIEW = "needs_review"


class HardwareProfile(BaseModel):
    """Hardware and runtime environment metadata for reproducible benchmarking."""

    cpu: str = Field(default="unknown", min_length=1)
    gpu: str = Field(default="none", min_length=1)
    ram_gb: float = Field(default=0.0, ge=0.0)
    os_name: str = Field(default="unknown", min_length=1)
    runtime_env: str = Field(default="python-3.13", min_length=1)


class BenchmarkRunMetadata(BaseModel):
    """Model, version, prompt, tool, workflow, and hardware provenance for a run."""

    model_id: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    prompt_template_id: str = Field(default="default-v1", min_length=1)
    tools_enabled: list[str] = Field(default_factory=list)
    hardware: HardwareProfile = Field(default_factory=HardwareProfile)
    context_window_tokens: int = Field(default=32768, ge=1)
    workflow_name: str = Field(default="envior-standard", min_length=1)
    workflow_version: str = Field(default="1.0.0", min_length=1)


class EngineeringTaskItem(BaseModel):
    """A single versioned benchmark task belonging to a category and split."""

    task_id: str = Field(min_length=2)
    category: EngineeringTaskCategory
    split: DatasetSplit
    title: str = Field(min_length=3)
    prompt: str = Field(min_length=10)
    expected_signals: list[str] = Field(min_length=1)
    forbidden_signals: list[str] = Field(default_factory=list)
    weight: float = Field(default=1.0, gt=0.0)
    max_latency_ms: float = Field(default=15000.0, gt=0.0)
    max_cost_usd: float = Field(default=0.25, ge=0.0)
    is_hard_negative: bool = False


class VersionedBenchmarkDataset(BaseModel):
    """Fixed, versioned evaluation dataset with checksum and dev/held-out splits."""

    dataset_id: str = Field(min_length=2)
    dataset_version: str = Field(min_length=1)
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    checksum_sha256: str = Field(min_length=64, max_length=64)
    tasks: list[EngineeringTaskItem] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_unique_task_ids(self) -> VersionedBenchmarkDataset:
        ids = [t.task_id for t in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate task_id values in VersionedBenchmarkDataset.")
        return self

    @property
    def public_dev_tasks(self) -> list[EngineeringTaskItem]:
        return [t for t in self.tasks if t.split == DatasetSplit.PUBLIC_DEV]

    @property
    def held_out_tasks(self) -> list[EngineeringTaskItem]:
        return [t for t in self.tasks if t.split == DatasetSplit.HELD_OUT]


class TaskExecutionSubmission(BaseModel):
    """Observed model/workflow execution output and telemetry for a single task."""

    task_id: str = Field(min_length=2)
    output_text: str = Field(default="")
    latency_ms: float = Field(default=0.0, ge=0.0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    human_interventions: int = Field(default=0, ge=0)
    tests_passed: bool | None = None
    tool_calls: int = Field(default=0, ge=0)
    error: str | None = None


class BenchmarkSuiteSubmission(BaseModel):
    """Submission of a model/workflow run against a fixed versioned dataset."""

    run_id: str = Field(min_length=2)
    dataset_id: str = Field(default="envior-eng-tasks-v1", min_length=2)
    dataset_version: str = Field(default="1.0.0", min_length=1)
    metadata: BenchmarkRunMetadata
    executions: list[TaskExecutionSubmission] = Field(default_factory=list)
    include_held_out: bool = True

    @model_validator(mode="after")
    def _validate_unique_executions(self) -> BenchmarkSuiteSubmission:
        ids = [e.task_id for e in self.executions]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate task_id values in BenchmarkSuiteSubmission executions.")
        return self


class TaskEvaluationResult(BaseModel):
    """Deterministic evaluation result for a single engineering benchmark task."""

    task_id: str
    category: EngineeringTaskCategory
    split: DatasetSplit
    passed: bool
    quality_score: float = Field(ge=0.0, le=1.0)
    latency_ms: float = Field(ge=0.0)
    cost_usd: float = Field(ge=0.0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    human_interventions: int = Field(ge=0)
    matched_signals: list[str] = Field(default_factory=list)
    missing_signals: list[str] = Field(default_factory=list)
    forbidden_hits: list[str] = Field(default_factory=list)
    latency_exceeded: bool = False
    cost_exceeded: bool = False
    tests_failed: bool = False
    error: str | None = None


class CategoryMetricSummary(BaseModel):
    """Aggregated quality, latency, cost, and intervention metrics per task category."""

    category: EngineeringTaskCategory
    task_count: int = Field(ge=0)
    passed_count: int = Field(ge=0)
    pass_rate: float = Field(ge=0.0, le=1.0)
    avg_quality_score: float = Field(ge=0.0, le=1.0)
    avg_latency_ms: float = Field(ge=0.0)
    total_cost_usd: float = Field(ge=0.0)
    total_interventions: int = Field(ge=0)
    intervention_rate: float = Field(ge=0.0)


class SplitMetricSummary(BaseModel):
    """Aggregated metrics per dataset split (public_dev vs held_out)."""

    split: DatasetSplit
    task_count: int = Field(ge=0)
    passed_count: int = Field(ge=0)
    pass_rate: float = Field(ge=0.0, le=1.0)
    avg_quality_score: float = Field(ge=0.0, le=1.0)
    avg_latency_ms: float = Field(ge=0.0)
    total_cost_usd: float = Field(ge=0.0)
    intervention_rate: float = Field(ge=0.0)


class EngineeringBenchmarkReport(BaseModel):
    """Complete P7-01 benchmark evaluation report for a model/workflow run."""

    report_id: str
    run_id: str
    dataset_id: str
    dataset_version: str
    dataset_checksum_sha256: str
    metadata: BenchmarkRunMetadata
    overall_quality_score: float = Field(ge=0.0, le=1.0)
    public_dev_quality_score: float = Field(ge=0.0, le=1.0)
    held_out_quality_score: float | None = Field(default=None, ge=0.0, le=1.0)
    pass_rate: float = Field(ge=0.0, le=1.0)
    avg_latency_ms: float = Field(ge=0.0)
    p95_latency_ms: float = Field(ge=0.0)
    total_cost_usd: float = Field(ge=0.0)
    total_interventions: int = Field(ge=0)
    intervention_rate: float = Field(ge=0.0)
    quality_per_dollar: float | None = None
    passed: bool
    category_summaries: list[CategoryMetricSummary]
    split_summaries: list[SplitMetricSummary]
    task_results: list[TaskEvaluationResult]
    harness_run_id: str
    evaluated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class PromotionThresholds(BaseModel):
    """Configurable guardrail thresholds for pre-promotion regression checks."""

    min_overall_quality: float = Field(default=0.75, ge=0.0, le=1.0)
    min_held_out_quality: float = Field(default=0.75, ge=0.0, le=1.0)
    max_quality_drop: float = Field(default=0.02, ge=0.0, le=1.0)
    max_held_out_drop: float = Field(default=0.02, ge=0.0, le=1.0)
    max_category_drop: float = Field(default=0.05, ge=0.0, le=1.0)
    max_latency_increase_ratio: float = Field(default=1.25, gt=0.0)
    max_cost_increase_ratio: float = Field(default=1.25, gt=0.0)
    max_intervention_rate: float = Field(default=0.25, ge=0.0)
    max_intervention_increase: float = Field(default=0.05, ge=0.0)
    require_held_out_coverage: bool = True
    enforce_model_policy: bool = True


class CategoryRegressionDelta(BaseModel):
    """Per-category comparison between baseline and candidate reports."""

    category: EngineeringTaskCategory
    baseline_quality: float = Field(ge=0.0, le=1.0)
    candidate_quality: float = Field(ge=0.0, le=1.0)
    delta_quality: float
    regressed: bool


class ModelPromotionRegressionReport(BaseModel):
    """Pre-promotion regression report gating model/workflow promotion."""

    gate_id: str
    baseline_report_id: str
    candidate_report_id: str
    dataset_id: str
    dataset_version: str
    verdict: PromotionVerdict
    approved: bool
    overall_quality_delta: float
    held_out_quality_delta: float | None = None
    latency_ratio: float
    cost_ratio: float
    intervention_rate_delta: float
    category_deltas: list[CategoryRegressionDelta]
    blocking_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    model_policy_compliant: bool = True
    evaluated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class PromotionGateRequest(BaseModel):
    """API request payload for running a pre-promotion regression report."""

    baseline_report_id: str | None = None
    baseline_submission: BenchmarkSuiteSubmission | None = None
    candidate_report_id: str | None = None
    candidate_submission: BenchmarkSuiteSubmission | None = None
    thresholds: PromotionThresholds = Field(default_factory=PromotionThresholds)
