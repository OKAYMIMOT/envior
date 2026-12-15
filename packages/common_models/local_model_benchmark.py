"""Data models for PR IA-07 — Local Model Benchmark Harness.

Reuses L3-verified ENVIOR capabilities and existing QwenModelRegistry models
to define repeatable local model benchmarks with separate quality and speed
measurement, hardware limitation documentation, and evidence-based model
recommendations.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.qwen_model_registry import HardwareProfile

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic benchmark task, metric, and report schemas",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI benchmark run and recommendation API routes",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Repeatable container-ready benchmark execution layout",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Tool-selection and multi-step planning evaluation contracts",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Persisted benchmark result metadata and retrieval schemas",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated runtime execution conventions",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-gated quantization and context-size sweep configuration",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Typed REST error handling and response envelopes",
    },
}


class BenchmarkCategory(StrEnum):
    """The 10 required workload categories for PR IA-07."""

    CLASSIFICATION = "classification"
    STRUCTURED_EXTRACTION = "structured_extraction"
    SUMMARIZATION = "summarization"
    TOOL_SELECTION = "tool_selection"
    REPOSITORY_ANALYSIS = "repository_analysis"
    CODE_GENERATION = "code_generation"
    DEBUGGING = "debugging"
    ARCHITECTURE_REASONING = "architecture_reasoning"
    MULTI_STEP_PLANNING = "multi_step_planning"
    JSON_SCHEMA_COMPLIANCE = "json_schema_compliance"


class BenchmarkTask(BaseModel):
    """A single repeatable benchmark task given identically to every model."""

    task_id: str = Field(..., min_length=1)
    category: BenchmarkCategory
    title: str = Field(..., min_length=1)
    prompt: str = Field(..., min_length=1)
    expected_keywords: list[str] = Field(default_factory=list)
    expected_schema_keys: list[str] = Field(default_factory=list)
    expected_tool: str | None = None
    difficulty: str = Field(default="standard")
    max_tokens: int = Field(default=512, gt=0)


class ModelBenchmarkConfig(BaseModel):
    """A specific local model variant configuration to benchmark."""

    model_id: str = Field(..., min_length=1)
    quantization: str = Field(default="Q4_K_M", min_length=1)
    context_size: int = Field(default=8192, gt=0)
    runtime: str = Field(default="ollama", min_length=1)
    tags: list[str] = Field(default_factory=list)

    @property
    def config_key(self) -> str:
        return f"{self.model_id}@{self.quantization}@{self.context_size}"


class TaskExecutionMetrics(BaseModel):
    """Per-task metrics keeping quality and speed measurements distinct."""

    # Quality metrics
    correctness_score: float = Field(default=0.0, ge=0.0, le=1.0)
    task_completed: bool = False
    schema_valid: bool | None = None
    tool_call_accurate: bool | None = None

    # Speed & resource metrics
    latency_ms: float = Field(default=0.0, ge=0.0)
    time_to_first_token_ms: float = Field(default=0.0, ge=0.0)
    tokens_per_second: float = Field(default=0.0, ge=0.0)
    output_tokens: int = Field(default=0, ge=0)
    memory_mb: float = Field(default=0.0, ge=0.0)

    # Failure tracking
    failed: bool = False
    error_message: str | None = None


class TaskBenchmarkResult(BaseModel):
    """Result of running a single BenchmarkTask on one ModelBenchmarkConfig."""

    task_id: str
    category: BenchmarkCategory
    model_id: str
    quantization: str
    context_size: int
    raw_output: str = ""
    metrics: TaskExecutionMetrics
    executed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class QualitySummary(BaseModel):
    """Aggregated quality metrics for a model configuration (separate from speed)."""

    avg_correctness: float = Field(default=0.0, ge=0.0, le=1.0)
    task_completion_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    schema_validity_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    tool_call_accuracy_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    overall_quality_score: float = Field(default=0.0, ge=0.0, le=1.0)
    category_scores: dict[str, float] = Field(default_factory=dict)


class SpeedSummary(BaseModel):
    """Aggregated speed and resource metrics for a model configuration."""

    avg_latency_ms: float = Field(default=0.0, ge=0.0)
    avg_ttft_ms: float = Field(default=0.0, ge=0.0)
    avg_tokens_per_second: float = Field(default=0.0, ge=0.0)
    peak_memory_mb: float = Field(default=0.0, ge=0.0)
    overall_speed_score: float = Field(default=0.0, ge=0.0, le=1.0)


class ModelBenchmarkSummary(BaseModel):
    """Aggregated summary for one ModelBenchmarkConfig across the suite."""

    config_key: str
    model_id: str
    quantization: str
    context_size: int
    total_tasks: int = Field(default=0, ge=0)
    quality: QualitySummary
    speed: SpeedSummary
    hardware_compatible: bool = True
    hardware_notes: list[str] = Field(default_factory=list)


class HardwareLimitation(BaseModel):
    """Documented hardware constraint affecting local Qwen model execution."""

    component: str
    constraint: str
    impact: str
    mitigation: str


class ModelRecommendation(BaseModel):
    """Evidence-based recommended starting Qwen configuration."""

    recommended_model_id: str
    quantization: str
    context_size: int
    rationale: str
    quality_score: float = Field(ge=0.0, le=1.0)
    speed_score: float = Field(ge=0.0, le=1.0)
    evidence_run_id: str
    fallback_model_id: str | None = None


class BenchmarkRunReport(BaseModel):
    """Full persisted report for a repeatable local model benchmark run."""

    run_id: str
    suite_version: str = "1.0.0"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    hardware_profile: HardwareProfile
    hardware_limitations: list[HardwareLimitation] = Field(default_factory=list)
    models_tested: list[ModelBenchmarkConfig] = Field(default_factory=list)
    task_count: int = 0
    results: list[TaskBenchmarkResult] = Field(default_factory=list)
    model_summaries: list[ModelBenchmarkSummary] = Field(default_factory=list)
    recommendation: ModelRecommendation | None = None


class BenchmarkRunRequest(BaseModel):
    """API request payload for triggering a local model benchmark run."""

    models: list[ModelBenchmarkConfig] = Field(..., min_length=1)
    categories: list[BenchmarkCategory] | None = None
    hardware_profile: HardwareProfile | None = None
    persist: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)
