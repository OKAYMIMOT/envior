"""Data models for PR IA-17 — Independent Agent Evaluation Framework.

Measures agent performance independently of agent self-reporting, reusing
L3-verified ENVIOR capabilities for structured schemas, agent traces,
evidence payloads, and API contracts.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured output & schema compliance validation models",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Structured evaluation request/response API contracts",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated evaluation runner container blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent handoff and tool execution trace data models",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Evidence citation and benchmark payload schemas",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flagged evaluation gate blueprint",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Regression alert notification container blueprint",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Metered evaluation quota and billing contract",
    },
}


class EvaluationCategory(StrEnum):
    """Supported agent benchmark categories."""

    CODING = "coding"
    STRUCTURED_EXTRACTION = "structured_extraction"
    TOOL_USAGE = "tool_usage"
    RESEARCH_SYNTHESIS = "research_synthesis"
    REASONING = "reasoning"


class CheckStatus(StrEnum):
    """Independent verification outcome for a single check."""

    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"


class CheckResult(BaseModel):
    """Result of an individual independent verification check."""

    check_name: str
    status: CheckStatus
    score: float = Field(ge=0.0, le=1.0)
    details: str = ""
    findings: list[str] = Field(default_factory=list)


class ToolExecutionTrace(BaseModel):
    """Observed tool execution record from the centralized tool broker (IA-13)."""

    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    status: str = "ok"
    output: Any = None
    duration_ms: float = Field(default=0.0, ge=0.0)


class EvidenceItem(BaseModel):
    """Traceable evidence backing a claim in an agent output."""

    claim: str
    source_id: str
    excerpt: str = ""
    verified: bool = False


class AgentSubmission(BaseModel):
    """Agent output submitted for independent evaluation.

    Note: ``self_reported_success`` is recorded for mismatch auditing only
    and is NEVER trusted as proof of task completion.
    """

    case_id: str
    agent_id: str
    model_id: str = "qwen2.5-coder:14b"
    output: Any
    self_reported_success: bool = False
    self_reported_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    claims: list[str] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    tool_traces: list[ToolExecutionTrace] = Field(default_factory=list)
    claimed_tools: list[str] = Field(default_factory=list)


class RequirementSpec(BaseModel):
    """Explicit requirement that an agent output must satisfy."""

    requirement_id: str
    description: str
    must_include: list[str] = Field(default_factory=list)
    must_exclude: list[str] = Field(default_factory=list)
    min_length: int | None = Field(default=None, ge=0)
    max_length: int | None = Field(default=None, ge=0)


class EvaluationCase(BaseModel):
    """A single benchmark evaluation case with explicit independent criteria."""

    case_id: str
    title: str
    category: EvaluationCategory
    prompt: str
    evaluator_type: str = "exact_match"
    expected_output: Any = None
    numeric_tolerance: float = Field(default=1e-6, ge=0.0)
    expected_schema: dict[str, Any] | None = None
    required_tools: list[str] = Field(default_factory=list)
    allowed_evidence_sources: list[str] = Field(default_factory=list)
    require_evidence_for_claims: bool = False
    requirements: list[RequirementSpec] = Field(default_factory=list)
    pass_threshold: float = Field(default=0.8, ge=0.0, le=1.0)


class BenchmarkDataset(BaseModel):
    """Versioned collection of agent benchmark evaluation cases."""

    dataset_id: str
    version: str = "1.0.0"
    description: str = ""
    cases: list[EvaluationCase] = Field(default_factory=list)


class CaseEvaluationResult(BaseModel):
    """Independent evaluation outcome for a single benchmark case."""

    case_id: str
    agent_id: str
    model_id: str
    category: EvaluationCategory
    passed: bool
    overall_score: float = Field(ge=0.0, le=1.0)
    self_reported_success: bool
    self_report_mismatch: bool = False
    unsupported_claims: list[str] = Field(default_factory=list)
    checks: list[CheckResult] = Field(default_factory=list)
    fingerprint: str


class EvaluationRunRequest(BaseModel):
    """API request to execute an independent agent evaluation run."""

    dataset_id: str = "envior-core-agent-v1"
    submissions: list[AgentSubmission]
    custom_cases: list[EvaluationCase] = Field(default_factory=list)
    persist: bool = True
    baseline_run_id: str | None = None


class EvaluationRunRecord(BaseModel):
    """Persisted, reproducible record of an independent evaluation run."""

    run_id: str
    dataset_id: str
    dataset_version: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    total_cases: int = Field(ge=0)
    passed_cases: int = Field(ge=0)
    failed_cases: int = Field(ge=0)
    pass_rate: float = Field(ge=0.0, le=1.0)
    mean_score: float = Field(ge=0.0, le=1.0)
    self_report_mismatches: int = Field(default=0, ge=0)
    results: list[CaseEvaluationResult] = Field(default_factory=list)
    run_fingerprint: str
    reused_l3_capabilities: list[str] = Field(
        default_factory=lambda: sorted(L3_VERIFIED_CAPABILITIES.keys())
    )


class RegressionDelta(BaseModel):
    """Per-case score and pass/fail delta against a baseline run."""

    case_id: str
    baseline_passed: bool
    candidate_passed: bool
    baseline_score: float
    candidate_score: float
    score_delta: float
    regressed: bool


class RegressionReport(BaseModel):
    """Regression comparison between a baseline run and a candidate run."""

    baseline_run_id: str
    candidate_run_id: str
    regressed: bool
    regressed_cases: list[str] = Field(default_factory=list)
    improved_cases: list[str] = Field(default_factory=list)
    mean_score_delta: float
    pass_rate_delta: float
    deltas: list[RegressionDelta] = Field(default_factory=list)
