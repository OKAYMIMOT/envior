"""Data models for PR IA-23: Autonomous Research-to-Build Acceptance Workflow."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AcceptanceStage(str, Enum):
    """The 20 ordered stages of the PR IA-23 acceptance scenario."""

    INTERPRET_OBJECTIVE = "01_interpret_objective"
    DECOMPOSE_TASKS = "02_decompose_tasks"
    ASSIGN_QWEN_AGENTS = "03_assign_qwen_agents"
    RESEARCH_SOURCES = "04_research_sources"
    VALIDATE_EVIDENCE = "05_validate_evidence"
    COMPARE_IMPLEMENTATIONS = "06_compare_implementations"
    ASSESS_COMPATIBILITY_RISKS = "07_assess_compatibility_risks"
    PRODUCE_FINDINGS = "08_produce_findings"
    TRANSFER_HANDOFF = "09_transfer_handoff"
    ASSESS_INTEGRATION = "10_assess_integration"
    GENERATE_PLAN = "11_generate_plan"
    DELEGATE_IMPLEMENTATION = "12_delegate_implementation"
    EXECUTE_ISOLATED_WORKSPACE = "13_execute_isolated_workspace"
    RUN_TESTS = "14_run_tests"
    SECURITY_QUALITY_EVAL = "15_security_quality_eval"
    REPAIR_FAILURES = "16_repair_failures"
    INDEPENDENT_VERIFICATION = "17_independent_verification"
    RECORD_KNOWLEDGE = "18_record_knowledge"
    PRESERVE_TRACE = "19_preserve_trace"
    SUBSEQUENT_TASK_IMPROVEMENT = "20_subsequent_task_improvement"


class SourceEvidence(BaseModel):
    """Traceable technical source evidence collected during DscvrySrch research."""

    evidence_id: str
    source_uri: str
    title: str
    excerpt: str
    content_sha256: str
    verified: bool = True
    collected_at: datetime = Field(default_factory=_utc_now)


class ImplementationComparison(BaseModel):
    """Structured comparison of candidate implementations for the target capability."""

    candidate_name: str
    license: str
    compatibility_score: float = Field(ge=0.0, le=1.0)
    risk_level: str  # low | medium | high
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    recommended: bool = False


class AgentSessionAssignment(BaseModel):
    """Specialist agent assignment with Qwen model routing and shared session tracking."""

    task_id: str
    role: str
    agent_id: str
    qwen_model: str
    session_id: str
    shared_session: bool = False
    depends_on: list[str] = Field(default_factory=list)


class ToolPermissionAudit(BaseModel):
    """Audit record of tool broker permission enforcement."""

    tool_name: str
    agent_id: str
    action: str
    allowed: bool
    reason: str
    timestamp: datetime = Field(default_factory=_utc_now)


class WorkspaceTestExecution(BaseModel):
    """Record of an actual test run executed inside the isolated workspace."""

    workspace_dir: str
    command: list[str]
    exit_code: int
    passed: bool
    stdout_excerpt: str = ""
    stderr_excerpt: str = ""
    duration_ms: float = 0.0
    repair_attempt: int = 0


class SecurityQualityEvaluation(BaseModel):
    """Independent security and code quality evaluation of generated workspace code."""

    passed: bool
    security_findings: list[str] = Field(default_factory=list)
    quality_score: float = Field(ge=0.0, le=1.0)
    sandbox_enforced: bool = True
    audited_files: list[str] = Field(default_factory=list)


class IndependentVerificationItem(BaseModel):
    """Single independently verified acceptance criterion."""

    criterion: str
    verified: bool
    evidence_ref: str
    notes: str = ""


class WorkflowCheckpoint(BaseModel):
    """Persisted checkpoint enabling workflow recovery after interruption."""

    workflow_id: str
    last_completed_stage: AcceptanceStage
    completed_stages: list[AcceptanceStage] = Field(default_factory=list)
    state_snapshot: dict[str, Any] = Field(default_factory=dict)
    updated_at: datetime = Field(default_factory=_utc_now)


class ExecutionTraceEntry(BaseModel):
    """Structured trace event for observability and auditability."""

    stage: AcceptanceStage
    actor: str
    model_session_id: str | None = None
    status: str = "completed"
    detail: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=_utc_now)


class SubsequentTaskBenchmark(BaseModel):
    """Proof that recorded verified knowledge improves a subsequent related task."""

    task_description: str
    baseline_steps: int
    assisted_steps: int
    baseline_tokens: int
    assisted_tokens: int
    retrieved_memory_ids: list[str] = Field(default_factory=list)
    improvement_ratio: float = Field(ge=0.0)
    improved: bool


class AcceptanceCompletionReport(BaseModel):
    """Evidence-backed final report for PR IA-23 Autonomous Research-to-Build Acceptance."""

    workflow_id: str
    objective: str
    capability_name: str
    status: str  # passed | failed
    stages_completed: list[AcceptanceStage] = Field(default_factory=list)
    evidence_sources: list[SourceEvidence] = Field(default_factory=list)
    comparisons: list[ImplementationComparison] = Field(default_factory=list)
    agent_assignments: list[AgentSessionAssignment] = Field(default_factory=list)
    shared_session_ids: list[str] = Field(default_factory=list)
    handoff_id: str = ""
    tool_audits: list[ToolPermissionAudit] = Field(default_factory=list)
    test_executions: list[WorkspaceTestExecution] = Field(default_factory=list)
    repair_performed: bool = False
    security_evaluation: SecurityQualityEvaluation | None = None
    independent_verification: list[IndependentVerificationItem] = Field(default_factory=list)
    recorded_memory_ids: list[str] = Field(default_factory=list)
    trace: list[ExecutionTraceEntry] = Field(default_factory=list)
    checkpoint: WorkflowCheckpoint | None = None
    subsequent_task_benchmark: SubsequentTaskBenchmark | None = None
    acceptance_criteria_met: dict[str, bool] = Field(default_factory=dict)
    completed_at: datetime = Field(default_factory=_utc_now)
