"""LM-09 — Task-Specific Context Engineering data models."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ContextSourceKind(StrEnum):
    USER_OBJECTIVE = "user_objective"
    PROJECT_REQUIREMENTS = "project_requirements"
    REPOSITORY_FILE = "repository_file"
    CODE_SYMBOL = "code_symbol"
    RESEARCH_FINDING = "research_finding"
    CAPABILITY_RECORD = "capability_record"
    ENGINEERING_MEMORY = "engineering_memory"
    PREVIOUS_TASK_RESULT = "previous_task_result"
    TEST_OUTPUT = "test_output"
    TOOL_OUTPUT = "tool_output"


class TaskContextProfile(StrEnum):
    PLANNING = "planning"
    CODING = "coding"
    REVIEW = "review"
    DEBUGGING = "debugging"
    RESEARCH = "research"
    VERIFICATION = "verification"


class CompressionStrategy(StrEnum):
    NONE = "none"
    HEAD_TAIL_V1 = "head_tail_v1"
    EXTRACTIVE_SUMMARY_V1 = "extractive_summary_v1"


class ExclusionReason(StrEnum):
    OVER_BUDGET = "over_budget"
    UNAUTHORIZED_SCOPE = "unauthorized_scope"
    RESTRICTED_DATA = "restricted_data"
    REPO_DUMP_BLOCKED = "repo_dump_blocked"
    LOW_RELEVANCE = "low_relevance"
    TRUNCATED = "truncated"


class AuthorizedContextSource(BaseModel):
    """Authoritative source record stored immutably in the context registry."""

    source_id: str
    project_id: str
    kind: ContextSourceKind
    title: str
    uri: str
    content: str
    authorized_scopes: list[str] = Field(default_factory=lambda: ["default"])
    restricted: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class IncludedContextChunk(BaseModel):
    """A ranked, budgeted, and optionally compressed chunk included in a context package."""

    source_id: str
    kind: ContextSourceKind
    title: str
    original_record_ref: str
    content: str
    relevance_score: float = Field(ge=0.0, le=1.0)
    token_estimate: int = Field(ge=0)
    compressed: bool = False
    compression_method: CompressionStrategy = CompressionStrategy.NONE
    truncated: bool = False
    secrets_redacted: int = Field(default=0, ge=0)


class ExcludedContextSection(BaseModel):
    """Record of a candidate source that was excluded or truncated."""

    source_id: str
    kind: ContextSourceKind
    original_record_ref: str
    reason: ExclusionReason
    relevance_score: float = Field(default=0.0, ge=0.0, le=1.0)
    detail: str = ""


class TaskContextRequest(BaseModel):
    """Request to assemble a task-specific context package."""

    task_id: str
    project_id: str
    query: str
    task_profile: TaskContextProfile = TaskContextProfile.CODING
    caller_scopes: list[str] = Field(default_factory=lambda: ["default"])
    max_tokens: int = Field(default=4096, ge=64, le=128000)
    max_repo_files: int = Field(default=8, ge=1, le=50)
    min_relevance: float = Field(default=0.05, ge=0.0, le=1.0)
    compression_strategy: CompressionStrategy = CompressionStrategy.EXTRACTIVE_SUMMARY_V1
    compression_version: str = "1.0"
    candidate_source_ids: list[str] | None = None


class TaskContextPackage(BaseModel):
    """Assembled task-specific context package with full provenance and budgeting metadata."""

    package_id: str
    task_id: str
    project_id: str
    task_profile: TaskContextProfile
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    included_sources: list[IncludedContextChunk] = Field(default_factory=list)
    excluded_sections: list[ExcludedContextSection] = Field(default_factory=list)
    token_budget: int = Field(ge=64)
    token_estimate: int = Field(default=0, ge=0)
    budget_utilization: float = Field(default=0.0, ge=0.0)
    average_relevance: float = Field(default=0.0, ge=0.0, le=1.0)
    compression_method: CompressionStrategy = CompressionStrategy.EXTRACTIVE_SUMMARY_V1
    compression_version: str = "1.0"
    redacted_secret_count: int = Field(default=0, ge=0)
    authoritative_links_preserved: bool = True


class ContextOutcomeRequest(BaseModel):
    """Evaluation input to measure retrieval relevance and context-induced errors."""

    expected_source_ids: list[str] = Field(default_factory=list)
    context_induced_error: bool = False
    error_reason: str | None = None


class ContextEvaluationSummary(BaseModel):
    """Evaluation result for a single assembled context package."""

    package_id: str
    task_id: str
    recall: float = Field(ge=0.0, le=1.0)
    precision: float = Field(ge=0.0, le=1.0)
    average_relevance: float = Field(ge=0.0, le=1.0)
    context_induced_error: bool = False
    error_reason: str | None = None
    missing_expected_ids: list[str] = Field(default_factory=list)


class ContextQualityMetrics(BaseModel):
    """Aggregate telemetry for task-specific context engineering."""

    total_packages: int = 0
    total_evaluations: int = 0
    mean_relevance: float = 0.0
    mean_recall: float = 0.0
    mean_precision: float = 0.0
    context_induced_error_rate: float = 0.0
    total_secrets_redacted: int = 0
    total_repo_dumps_blocked: int = 0
