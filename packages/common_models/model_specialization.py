"""Data models for PR 1.5 — Phase 1 — Model Specialization Foundations.

Implements versioned SpecialistProfile contracts, QualificationStatus lifecycle,
QualificationRecord audit entries, and SpecialistBenchmarkSuite definitions
reusing ENVIOR's existing QwenModelRegistry and LocalModelBenchmark models.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.local_model_benchmark import (
    L3_VERIFIED_CAPABILITIES,
    BenchmarkCategory,
    BenchmarkTask,
)

__all__ = [
    "L3_VERIFIED_CAPABILITIES",
    "QualificationStatus",
    "ResourceClass",
    "SpecialistProfile",
    "QualificationRecord",
    "SpecialistBenchmarkSuite",
    "SpecialistBenchmarkResult",
    "build_default_specialist_profiles",
]


class QualificationStatus(StrEnum):
    """Lifecycle states for model and specialist profile qualification."""

    DISCOVERED = "discovered"
    CONFIGURED = "configured"
    AVAILABLE = "available"
    BENCHMARKING = "benchmarking"
    QUALIFIED = "qualified"
    DEGRADED = "degraded"
    DISABLED = "disabled"
    RETIRED = "retired"


class ResourceClass(StrEnum):
    """Hardware resource tier for scheduling and memory headroom control."""

    LIGHTWEIGHT = "lightweight"
    STANDARD = "standard"
    HEAVY = "heavy"
    EMBEDDING = "embedding"


class SpecialistProfile(BaseModel):
    """Versioned, data-driven contract for a model specialist profile."""

    profile_id: str = Field(..., min_length=1)
    display_name: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    task_categories: list[BenchmarkCategory] = Field(..., min_length=1)
    required_capabilities: list[str] = Field(default_factory=list)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    evaluation_suite_id: str = Field(..., min_length=1)
    minimum_quality_threshold: float = Field(..., ge=0.0, le=1.0)
    maximum_unsupported_claim_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    maximum_latency_target: float | None = Field(
        default=None, gt=0.0, description="Maximum target latency in milliseconds."
    )
    maximum_context_requirement: int = Field(default=8192, gt=0)
    resource_class: ResourceClass = Field(default=ResourceClass.STANDARD)
    primary_model_id: str | None = Field(default=None)
    fallback_model_ids: list[str] = Field(default_factory=list)
    qualification_status: QualificationStatus = Field(
        default=QualificationStatus.CONFIGURED
    )
    qualification_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    last_evaluated_at: datetime | None = Field(default=None)
    known_limitations: list[str] = Field(default_factory=list)
    enabled: bool = Field(default=True)


class QualificationRecord(BaseModel):
    """Versioned, reversible record of a model's qualification for a profile."""

    record_id: str = Field(..., min_length=1)
    profile_id: str = Field(..., min_length=1)
    model_id: str = Field(..., min_length=1)
    benchmark_run_id: str = Field(..., min_length=1)
    suite_id: str = Field(..., min_length=1)
    dataset_version: str = Field(..., min_length=1)
    qualification_version: str = Field(..., pattern=r"^\d+\.\d+\.\d+$")
    quality_score: float = Field(..., ge=0.0, le=1.0)
    unsupported_claim_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    avg_latency_ms: float = Field(..., ge=0.0)
    passed: bool
    status: QualificationStatus
    previous_primary_model_id: str | None = Field(default=None)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    notes: str = Field(default="")


class SpecialistBenchmarkSuite(BaseModel):
    """Fixed, versioned evaluation suite for a specialist profile."""

    suite_id: str = Field(..., min_length=1)
    profile_id: str = Field(..., min_length=1)
    dataset_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    held_out: bool = Field(
        default=True,
        description="Qualification requires held-out evaluation cases.",
    )
    minimum_threshold: float = Field(..., ge=0.0, le=1.0)
    regression_threshold: float = Field(default=0.05, ge=0.0, le=1.0)
    tasks: list[BenchmarkTask] = Field(..., min_length=1)


class SpecialistBenchmarkResult(BaseModel):
    """Measured outcome of running a SpecialistBenchmarkSuite on a candidate model."""

    run_id: str = Field(..., min_length=1)
    suite_id: str = Field(..., min_length=1)
    profile_id: str = Field(..., min_length=1)
    model_id: str = Field(..., min_length=1)
    dataset_version: str = Field(..., min_length=1)
    tasks_total: int = Field(..., ge=1)
    tasks_passed: int = Field(..., ge=0)
    quality_score: float = Field(..., ge=0.0, le=1.0)
    unsupported_claim_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    avg_latency_ms: float = Field(..., ge=0.0)
    passed_thresholds: bool
    failure_reasons: list[str] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def build_default_specialist_profiles() -> list[SpecialistProfile]:
    """Return the 8 required initial specialist profiles (unqualified until benchmarked)."""
    return [
        SpecialistProfile(
            profile_id="coordinator_planning",
            display_name="Coordinator / Task Planning",
            description=(
                "Classify user intent, propose task decomposition, identify dependencies, "
                "and produce structured routing hints."
            ),
            task_categories=[
                BenchmarkCategory.CLASSIFICATION,
                BenchmarkCategory.MULTI_STEP_PLANNING,
            ],
            required_capabilities=["structured_output"],
            evaluation_suite_id="suite-coordinator-planning-v1",
            minimum_quality_threshold=0.80,
            maximum_latency_target=5000.0,
            maximum_context_requirement=8192,
            resource_class=ResourceClass.LIGHTWEIGHT,
            known_limitations=[
                "Must not independently authorize sensitive actions or replace deterministic validation."
            ],
        ),
        SpecialistProfile(
            profile_id="research_synthesis",
            display_name="Research and Synthesis",
            description=(
                "Summarize retrieved research, compare sources, detect contradictions, "
                "and extract evidence-backed findings with attribution."
            ),
            task_categories=[BenchmarkCategory.SUMMARIZATION],
            required_capabilities=["structured_output"],
            evaluation_suite_id="suite-research-synthesis-v1",
            minimum_quality_threshold=0.82,
            maximum_unsupported_claim_rate=0.05,
            maximum_latency_target=12000.0,
            maximum_context_requirement=16384,
            resource_class=ResourceClass.STANDARD,
            known_limitations=[
                "Must not invent sources or treat search snippets as verified facts."
            ],
        ),
        SpecialistProfile(
            profile_id="coding_implementation",
            display_name="Coding and Implementation",
            description=(
                "Generate code changes, implement defined requirements, refactor within "
                "assigned scope, and suggest tests."
            ),
            task_categories=[BenchmarkCategory.CODE_GENERATION],
            required_capabilities=["tool_use"],
            evaluation_suite_id="suite-coding-implementation-v1",
            minimum_quality_threshold=0.85,
            maximum_latency_target=20000.0,
            maximum_context_requirement=16384,
            resource_class=ResourceClass.STANDARD,
            known_limitations=[
                "Generation alone is not verification; requires independent test execution."
            ],
        ),
        SpecialistProfile(
            profile_id="repo_architecture_analysis",
            display_name="Repository and Architecture Analysis",
            description=(
                "Explain repository structure, map dependencies and interfaces, "
                "and extract architecture and integration points."
            ),
            task_categories=[
                BenchmarkCategory.REPOSITORY_ANALYSIS,
                BenchmarkCategory.ARCHITECTURE_REASONING,
            ],
            required_capabilities=["structured_output"],
            evaluation_suite_id="suite-repo-architecture-v1",
            minimum_quality_threshold=0.82,
            maximum_unsupported_claim_rate=0.05,
            maximum_latency_target=15000.0,
            maximum_context_requirement=32768,
            resource_class=ResourceClass.HEAVY,
        ),
        SpecialistProfile(
            profile_id="debugging_repair",
            display_name="Debugging and Repair",
            description=(
                "Interpret logs and stack traces, localize defects, analyze failed tests, "
                "and propose minimal repairs."
            ),
            task_categories=[BenchmarkCategory.DEBUGGING],
            required_capabilities=["tool_use"],
            evaluation_suite_id="suite-debugging-repair-v1",
            minimum_quality_threshold=0.82,
            maximum_latency_target=15000.0,
            maximum_context_requirement=16384,
            resource_class=ResourceClass.STANDARD,
        ),
        SpecialistProfile(
            profile_id="structured_extraction",
            display_name="Structured Extraction and Classification",
            description=(
                "Extract entities and metadata, normalize fields, classify records, "
                "and produce strict JSON/schema outputs."
            ),
            task_categories=[
                BenchmarkCategory.STRUCTURED_EXTRACTION,
                BenchmarkCategory.JSON_SCHEMA_COMPLIANCE,
            ],
            required_capabilities=["structured_output"],
            evaluation_suite_id="suite-structured-extraction-v1",
            minimum_quality_threshold=0.90,
            maximum_unsupported_claim_rate=0.02,
            maximum_latency_target=4000.0,
            maximum_context_requirement=8192,
            resource_class=ResourceClass.LIGHTWEIGHT,
        ),
        SpecialistProfile(
            profile_id="review_critique",
            display_name="Review and Critique",
            description=(
                "Review implementations against requirements, identify defects and "
                "security boundary issues, and produce prioritized evidence-backed findings."
            ),
            task_categories=[
                BenchmarkCategory.ARCHITECTURE_REASONING,
                BenchmarkCategory.DEBUGGING,
            ],
            required_capabilities=["structured_output"],
            evaluation_suite_id="suite-review-critique-v1",
            minimum_quality_threshold=0.85,
            maximum_unsupported_claim_rate=0.05,
            maximum_latency_target=15000.0,
            maximum_context_requirement=16384,
            resource_class=ResourceClass.STANDARD,
            known_limitations=[
                "Should be evaluated independently from the implementation model where practical."
            ],
        ),
        SpecialistProfile(
            profile_id="embedding_retrieval",
            display_name="Embedding and Retrieval",
            description=(
                "Generate semantic embeddings and support retrieval ranking and similarity search."
            ),
            task_categories=[BenchmarkCategory.REPOSITORY_ANALYSIS],
            required_capabilities=["embeddings"],
            evaluation_suite_id="suite-embedding-retrieval-v1",
            minimum_quality_threshold=0.85,
            maximum_latency_target=2000.0,
            maximum_context_requirement=4096,
            resource_class=ResourceClass.EMBEDDING,
            known_limitations=[
                "Distinct inference task; generative chat models must not be mislabeled as embedding specialists."
            ],
        ),
    ]
