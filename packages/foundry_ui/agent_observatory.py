"""Agent Observatory & Workflow Timeline models and service (PR 18.5 + P6-06).

Makes autonomous work legible and controllable using real workflow telemetry only:
- Agent/task ownership, current task, and dependency tracking
- Tool and model attribution per call and assignment
- Time, token, and USD budget consumption tracking
- Outputs and verifiable evidence artifacts
- Retry and failure state tracking
- Human approval requests and resolution audit trail
- Automatic secret and sensitive payload redaction on ingestion
- Causal "why agent acted" inspection across decisions, tool calls, and timeline events
- Pause, resume, and cancel controls strictly enforced where advertised
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.common_models.adapter_synthesis import _LITERAL_SECRET_PATTERNS

# L3-verified ENVIOR capabilities reused by P6-06 Agent Observatory & Workflow Timeline.
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent ownership, handoff, and task assignment telemetry structures.",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic telemetry, decision rationale, and timeline event contracts.",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Control-plane REST API patterns for observatory telemetry and workflow controls.",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Evidence artifact and semantic rationale reference indexing schema.",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Budget consumption and USD cost accounting telemetry patterns.",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Advertised pause/cancel control capability gating semantics.",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Human approval request notification contract alignment.",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated worker runtime metadata and execution attribution.",
    },
}

REDACTED_PLACEHOLDER = "[REDACTED]"

_EXTRA_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Bearer / Authorization header values
    re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}"),
    # JWT tokens (header.payload.signature)
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    # OpenAI / Anthropic / generic sk- keys
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    # Connection strings with embedded credentials (scheme://user:pass@host)
    re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^/\s:@]+:)([^/\s@]+)(@)"),
    # Key-value secret assignments (api_key=..., password: ..., token=..., secret=...)
    re.compile(
        r"(?i)\b(api[_-]?key|password|passwd|secret|access[_-]?token|refresh[_-]?token|"
        r"auth[_-]?token|token|private[_-]?key|client[_-]?secret|cookie|authorization)"
        r"(\s*[:=]\s*)(['\"]?)([^\s'\",;}{]+)\3"
    ),
)

_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "private_key",
    "credential",
    "cookie",
    "access_key",
    "session_id",
)


def redact_sensitive_text(value: str) -> tuple[str, bool]:
    """Redact literal secrets and sensitive tokens from a string.

    Returns ``(redacted_text, was_redacted)``.
    """
    if not value:
        return value, False

    redacted = value
    changed = False

    for pattern in _LITERAL_SECRET_PATTERNS:
        new_val, count = pattern.subn(REDACTED_PLACEHOLDER, redacted)
        if count > 0:
            redacted = new_val
            changed = True

    # Bearer tokens preserve prefix for readability
    new_val, count = _EXTRA_SECRET_PATTERNS[0].subn(rf"\1{REDACTED_PLACEHOLDER}", redacted)
    if count > 0:
        redacted = new_val
        changed = True

    # JWTs and sk- keys
    for pattern in _EXTRA_SECRET_PATTERNS[1:3]:
        new_val, count = pattern.subn(REDACTED_PLACEHOLDER, redacted)
        if count > 0:
            redacted = new_val
            changed = True

    # Connection string credentials
    new_val, count = _EXTRA_SECRET_PATTERNS[3].subn(rf"\1{REDACTED_PLACEHOLDER}\3", redacted)
    if count > 0:
        redacted = new_val
        changed = True

    # Key=value secret assignments
    new_val, count = _EXTRA_SECRET_PATTERNS[4].subn(rf"\1\2{REDACTED_PLACEHOLDER}", redacted)
    if count > 0:
        redacted = new_val
        changed = True

    return redacted, changed


def _is_sensitive_key(key: str) -> bool:
    normalized = key.strip().lower().replace("-", "_")
    return any(tok in normalized for tok in _SENSITIVE_KEY_TOKENS)


def redact_sensitive_payload(payload: Any) -> tuple[Any, bool]:
    """Recursively redact secrets and sensitive keys from arbitrary JSON-like payloads."""
    if isinstance(payload, str):
        return redact_sensitive_text(payload)
    if isinstance(payload, dict):
        out: dict[str, Any] = {}
        changed = False
        for k, v in payload.items():
            key_str = str(k)
            if _is_sensitive_key(key_str) and v not in (None, "", REDACTED_PLACEHOLDER):
                out[key_str] = REDACTED_PLACEHOLDER
                changed = True
            else:
                redacted_v, sub_changed = redact_sensitive_payload(v)
                out[key_str] = redacted_v
                changed = changed or sub_changed
        return out, changed
    if isinstance(payload, list):
        out_list: list[Any] = []
        changed = False
        for item in payload:
            redacted_item, sub_changed = redact_sensitive_payload(item)
            out_list.append(redacted_item)
            changed = changed or sub_changed
        return out_list, changed
    return payload, False


class ObservatoryControlError(ValueError):
    """Raised when a pause, resume, or cancel control is unsupported or invalid."""


class ApprovalState(StrEnum):
    """Approval gate state for an agent assignment or decision."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    NOT_REQUIRED = "not_required"


class ToolCallStatus(StrEnum):
    """Execution status of a recorded tool call."""

    RUNNING = "running"
    SUCCESS = "success"
    ERROR = "error"


class AssignmentStatus(StrEnum):
    """Lifecycle status of an agent assignment."""

    ACTIVE = "active"
    PAUSED = "paused"
    RETRYING = "retrying"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


class ControlAction(StrEnum):
    """Workflow control actions supported by the Agent Observatory."""

    PAUSE = "pause"
    RESUME = "resume"
    CANCEL = "cancel"


class TimelineEventType(StrEnum):
    """Canonical real-telemetry event types in the workflow timeline."""

    TASK_ASSIGNED = "task_assigned"
    TASK_STARTED = "task_started"
    TOOL_CALLED = "tool_called"
    MODEL_INVOKED = "model_invoked"
    DECISION_RECORDED = "decision_recorded"
    OUTPUT_PRODUCED = "output_produced"
    EVIDENCE_ATTACHED = "evidence_attached"
    BUDGET_UPDATED = "budget_updated"
    RETRY_SCHEDULED = "retry_scheduled"
    FAILURE_RECORDED = "failure_recorded"
    APPROVAL_REQUESTED = "approval_requested"
    APPROVAL_RESOLVED = "approval_resolved"
    CONTROL_PAUSED = "control_paused"
    CONTROL_RESUMED = "control_resumed"
    CONTROL_CANCELLED = "control_cancelled"
    TASK_COMPLETED = "task_completed"


class ToolCallRecord(BaseModel):
    """Recorded tool invocation by an agent."""

    call_id: str
    tool_name: str
    arguments_summary: str = ""
    status: ToolCallStatus = ToolCallStatus.SUCCESS
    output_summary: str | None = None
    error_message: str | None = None
    duration_ms: int = 0
    model_used: str | None = None
    why_invoked: str = ""
    redaction_applied: bool = False
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AgentDecision(BaseModel):
    """Recorded decision made during an agent assignment."""

    decision_id: str
    summary: str
    rationale: str = ""
    trigger_context: str = ""
    alternatives_considered: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    approval_state: ApprovalState = ApprovalState.NOT_REQUIRED
    approved_by: str | None = None
    redaction_applied: bool = False
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class EvidenceArtifact(BaseModel):
    """Verifiable output or evidence item produced by an agent."""

    artifact_id: str
    label: str
    artifact_type: str = "other"
    uri: str = ""
    summary: str = ""
    verified: bool = False
    redaction_applied: bool = False
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class BudgetConsumption(BaseModel):
    """Real time, token, and cost budget telemetry for an assignment."""

    elapsed_seconds: float = Field(default=0.0, ge=0.0)
    time_budget_seconds: float | None = Field(default=None, ge=0.0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    cost_budget_usd: float | None = Field(default=None, ge=0.0)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class RetryFailureState(BaseModel):
    """Retry and failure telemetry for an assignment."""

    attempt: int = Field(default=1, ge=1)
    max_retries: int = Field(default=3, ge=0)
    is_retrying: bool = False
    last_error: str | None = None
    failure_category: str | None = None
    next_retry_at: datetime | None = None


class HumanApprovalRequest(BaseModel):
    """Explicit human approval request raised by an agent workflow."""

    request_id: str
    assignment_id: str
    title: str
    action_summary: str = ""
    reason: str = ""
    requested_by: str = "agent"
    state: ApprovalState = ApprovalState.PENDING
    resolved_by: str | None = None
    resolution_note: str | None = None
    redaction_applied: bool = False
    requested_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    resolved_at: datetime | None = None


class WorkflowTimelineEvent(BaseModel):
    """Ordered real workflow telemetry event for the Agent Observatory timeline."""

    event_id: str = Field(default_factory=lambda: f"evt-{uuid4().hex[:10]}")
    sequence: int = 0
    workflow_id: str | None = None
    assignment_id: str
    agent_id: str
    event_type: TimelineEventType
    summary: str
    why_acted: str = ""
    tool_name: str | None = None
    model_used: str | None = None
    duration_ms: int = 0
    cost_usd: float = 0.0
    details: dict[str, Any] = Field(default_factory=dict)
    redaction_applied: bool = False
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AgentAssignment(BaseModel):
    """Full observatory record for a single agent assignment."""

    assignment_id: str
    agent_id: str
    role: str
    task_title: str
    workflow_id: str | None = None
    current_task: str = ""
    dependencies: list[str] = Field(default_factory=list)
    model_used: str | None = None
    tools_used: list[str] = Field(default_factory=list)
    status: AssignmentStatus = AssignmentStatus.ACTIVE
    budget: BudgetConsumption = Field(default_factory=BudgetConsumption)
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    decisions: list[AgentDecision] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    evidence: list[EvidenceArtifact] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    retry_state: RetryFailureState = Field(default_factory=RetryFailureState)
    approval_state: ApprovalState = ApprovalState.NOT_REQUIRED
    approval_requests: list[HumanApprovalRequest] = Field(default_factory=list)
    supports_pause: bool = True
    supports_cancel: bool = True
    control_note: str | None = None
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AgentActionExplanation(BaseModel):
    """Causal inspection payload explaining why an agent acted."""

    assignment_id: str
    agent_id: str
    role: str
    task_title: str
    current_task: str
    model_used: str | None = None
    dependencies: list[str] = Field(default_factory=list)
    decisions: list[AgentDecision] = Field(default_factory=list)
    tool_call_reasons: list[dict[str, Any]] = Field(default_factory=list)
    timeline_reasons: list[WorkflowTimelineEvent] = Field(default_factory=list)
    evidence: list[EvidenceArtifact] = Field(default_factory=list)


class AgentObservatorySnapshot(BaseModel):
    """Aggregated observatory view derived strictly from real workflow telemetry."""

    total_assignments: int
    active_count: int
    completed_count: int
    failed_count: int
    paused_count: int = 0
    cancelled_count: int = 0
    retrying_count: int = 0
    pending_approvals_count: int
    total_tool_calls: int
    total_errors: int
    total_cost_usd: float = 0.0
    total_elapsed_seconds: float = 0.0
    total_tokens: int = 0
    total_evidence_items: int = 0
    telemetry_source: str = "real_workflow_telemetry"
    simulated_telemetry: bool = False
    assignments: list[AgentAssignment]
    timeline: list[WorkflowTimelineEvent] = Field(default_factory=list)
    pending_approvals: list[HumanApprovalRequest] = Field(default_factory=list)


class AgentObservatoryService:
    """Service for recording, redacting, inspecting, and controlling agent telemetry."""

    def __init__(self) -> None:
        self._assignments: dict[str, AgentAssignment] = {}
        self._timeline: list[WorkflowTimelineEvent] = []
        self._seq: int = 0

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _emit_event(
        self,
        assignment: AgentAssignment,
        event_type: TimelineEventType,
        summary: str,
        *,
        why_acted: str = "",
        tool_name: str | None = None,
        model_used: str | None = None,
        duration_ms: int = 0,
        cost_usd: float = 0.0,
        details: dict[str, Any] | None = None,
    ) -> WorkflowTimelineEvent:
        redacted_summary, c1 = redact_sensitive_text(summary)
        redacted_why, c2 = redact_sensitive_text(why_acted)
        redacted_details, c3 = redact_sensitive_payload(details or {})
        event = WorkflowTimelineEvent(
            sequence=self._next_seq(),
            workflow_id=assignment.workflow_id,
            assignment_id=assignment.assignment_id,
            agent_id=assignment.agent_id,
            event_type=event_type,
            summary=redacted_summary,
            why_acted=redacted_why,
            tool_name=tool_name,
            model_used=model_used or assignment.model_used,
            duration_ms=duration_ms,
            cost_usd=cost_usd,
            details=redacted_details,
            redaction_applied=(c1 or c2 or c3),
        )
        self._timeline.append(event)
        return event

    def record_assignment(self, assignment: AgentAssignment) -> AgentAssignment:
        """Persist or update an agent assignment record from real telemetry."""
        redacted_title, _ = redact_sensitive_text(assignment.task_title)
        assignment.task_title = redacted_title
        if not assignment.current_task:
            assignment.current_task = assignment.task_title
        else:
            assignment.current_task, _ = redact_sensitive_text(assignment.current_task)

        is_new = assignment.assignment_id not in self._assignments
        self._assignments[assignment.assignment_id] = assignment
        self._emit_event(
            assignment,
            TimelineEventType.TASK_ASSIGNED if is_new else TimelineEventType.TASK_STARTED,
            f"{assignment.agent_id} ({assignment.role}) assigned: {assignment.current_task}",
            why_acted=f"Workflow assigned task '{assignment.task_title}' to role '{assignment.role}'.",
            model_used=assignment.model_used,
            details={
                "status": assignment.status.value,
                "dependencies": list(assignment.dependencies),
                "supports_pause": assignment.supports_pause,
                "supports_cancel": assignment.supports_cancel,
            },
        )
        return assignment

    def get_assignment(self, assignment_id: str) -> AgentAssignment | None:
        """Return a single assignment by ID, or None if not found."""
        return self._assignments.get(assignment_id)

    def record_tool_call(self, assignment_id: str, tool_call: ToolCallRecord) -> AgentAssignment:
        """Append a redacted tool call record to an existing assignment."""
        assignment = self._require_assignment(assignment_id)

        args_red, c1 = redact_sensitive_text(tool_call.arguments_summary)
        out_red, c2 = (
            redact_sensitive_text(tool_call.output_summary)
            if tool_call.output_summary is not None
            else (None, False)
        )
        err_red, c3 = (
            redact_sensitive_text(tool_call.error_message)
            if tool_call.error_message is not None
            else (None, False)
        )
        why_red, c4 = redact_sensitive_text(tool_call.why_invoked)

        sanitized = tool_call.model_copy(
            update={
                "arguments_summary": args_red,
                "output_summary": out_red,
                "error_message": err_red,
                "why_invoked": why_red,
                "redaction_applied": tool_call.redaction_applied or c1 or c2 or c3 or c4,
            }
        )
        assignment.tool_calls.append(sanitized)
        if sanitized.tool_name and sanitized.tool_name not in assignment.tools_used:
            assignment.tools_used.append(sanitized.tool_name)
        if sanitized.model_used and not assignment.model_used:
            assignment.model_used = sanitized.model_used
        if sanitized.status == ToolCallStatus.ERROR and sanitized.error_message:
            assignment.errors.append(sanitized.error_message)
        assignment.updated_at = datetime.now(UTC)

        self._emit_event(
            assignment,
            TimelineEventType.TOOL_CALLED,
            f"Tool '{sanitized.tool_name}' ({sanitized.status.value})",
            why_acted=sanitized.why_invoked
            or f"Executed '{sanitized.tool_name}' for {assignment.current_task}.",
            tool_name=sanitized.tool_name,
            model_used=sanitized.model_used or assignment.model_used,
            duration_ms=sanitized.duration_ms,
            details={
                "call_id": sanitized.call_id,
                "arguments_summary": sanitized.arguments_summary,
                "output_summary": sanitized.output_summary,
                "error_message": sanitized.error_message,
                "redaction_applied": sanitized.redaction_applied,
            },
        )
        return assignment

    def record_decision(self, assignment_id: str, decision: AgentDecision) -> AgentAssignment:
        """Append a redacted decision record to an existing assignment."""
        assignment = self._require_assignment(assignment_id)

        sum_red, c1 = redact_sensitive_text(decision.summary)
        rat_red, c2 = redact_sensitive_text(decision.rationale)
        trig_red, c3 = redact_sensitive_text(decision.trigger_context)
        alts_red: list[str] = []
        c4 = False
        for alt in decision.alternatives_considered:
            alt_r, alt_c = redact_sensitive_text(alt)
            alts_red.append(alt_r)
            c4 = c4 or alt_c

        sanitized = decision.model_copy(
            update={
                "summary": sum_red,
                "rationale": rat_red,
                "trigger_context": trig_red,
                "alternatives_considered": alts_red,
                "redaction_applied": decision.redaction_applied or c1 or c2 or c3 or c4,
            }
        )
        assignment.decisions.append(sanitized)
        if sanitized.approval_state == ApprovalState.PENDING:
            assignment.approval_state = ApprovalState.PENDING
        assignment.updated_at = datetime.now(UTC)

        self._emit_event(
            assignment,
            TimelineEventType.DECISION_RECORDED,
            f"Decision: {sanitized.summary}",
            why_acted=sanitized.rationale or sanitized.trigger_context or sanitized.summary,
            details={
                "decision_id": sanitized.decision_id,
                "approval_state": sanitized.approval_state.value,
                "alternatives_considered": sanitized.alternatives_considered,
                "evidence_refs": sanitized.evidence_refs,
            },
        )
        return assignment

    def record_output(self, assignment_id: str, output: str) -> AgentAssignment:
        """Append a redacted output artifact/message to an existing assignment."""
        assignment = self._require_assignment(assignment_id)
        redacted_output, _ = redact_sensitive_text(output)
        assignment.outputs.append(redacted_output)
        assignment.updated_at = datetime.now(UTC)
        self._emit_event(
            assignment,
            TimelineEventType.OUTPUT_PRODUCED,
            f"Output produced: {redacted_output}",
            why_acted=f"Produced deliverable output for '{assignment.current_task}'.",
        )
        return assignment

    def record_evidence(self, assignment_id: str, artifact: EvidenceArtifact) -> AgentAssignment:
        """Attach a redacted output/evidence artifact to an existing assignment."""
        assignment = self._require_assignment(assignment_id)
        label_red, c1 = redact_sensitive_text(artifact.label)
        sum_red, c2 = redact_sensitive_text(artifact.summary)
        uri_red, c3 = redact_sensitive_text(artifact.uri)
        sanitized = artifact.model_copy(
            update={
                "label": label_red,
                "summary": sum_red,
                "uri": uri_red,
                "redaction_applied": artifact.redaction_applied or c1 or c2 or c3,
            }
        )
        assignment.evidence.append(sanitized)
        assignment.updated_at = datetime.now(UTC)
        self._emit_event(
            assignment,
            TimelineEventType.EVIDENCE_ATTACHED,
            f"Evidence attached: {sanitized.label} ({sanitized.artifact_type})",
            why_acted=sanitized.summary or f"Attached {sanitized.artifact_type} evidence.",
            details={
                "artifact_id": sanitized.artifact_id,
                "artifact_type": sanitized.artifact_type,
                "uri": sanitized.uri,
                "verified": sanitized.verified,
            },
        )
        return assignment

    def record_budget(
        self,
        assignment_id: str,
        *,
        elapsed_seconds: float | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        cost_usd: float | None = None,
        time_budget_seconds: float | None = None,
        cost_budget_usd: float | None = None,
        model_used: str | None = None,
    ) -> AgentAssignment:
        """Update time, token, and cost consumption telemetry for an assignment."""
        assignment = self._require_assignment(assignment_id)
        b = assignment.budget
        if elapsed_seconds is not None:
            b.elapsed_seconds = max(0.0, float(elapsed_seconds))
        if input_tokens is not None:
            b.input_tokens = max(0, int(input_tokens))
        if output_tokens is not None:
            b.output_tokens = max(0, int(output_tokens))
        if cost_usd is not None:
            b.cost_usd = max(0.0, float(cost_usd))
        if time_budget_seconds is not None:
            b.time_budget_seconds = max(0.0, float(time_budget_seconds))
        if cost_budget_usd is not None:
            b.cost_budget_usd = max(0.0, float(cost_budget_usd))
        if model_used:
            assignment.model_used = model_used
        assignment.updated_at = datetime.now(UTC)

        self._emit_event(
            assignment,
            TimelineEventType.BUDGET_UPDATED,
            f"Budget telemetry: {b.elapsed_seconds:.1f}s · {b.total_tokens} tokens · ${b.cost_usd:.4f}",
            why_acted="Recorded real workflow execution time, token, and cost telemetry.",
            model_used=assignment.model_used,
            cost_usd=b.cost_usd,
            details={
                "elapsed_seconds": b.elapsed_seconds,
                "time_budget_seconds": b.time_budget_seconds,
                "input_tokens": b.input_tokens,
                "output_tokens": b.output_tokens,
                "cost_usd": b.cost_usd,
                "cost_budget_usd": b.cost_budget_usd,
            },
        )
        return assignment

    def record_error(self, assignment_id: str, error: str) -> AgentAssignment:
        """Append a redacted error message to an existing assignment."""
        assignment = self._require_assignment(assignment_id)
        redacted_error, _ = redact_sensitive_text(error)
        assignment.errors.append(redacted_error)
        assignment.retry_state.last_error = redacted_error
        assignment.updated_at = datetime.now(UTC)
        self._emit_event(
            assignment,
            TimelineEventType.FAILURE_RECORDED,
            f"Error recorded: {redacted_error}",
            why_acted="Captured runtime error from workflow execution.",
        )
        return assignment

    def record_retry(
        self,
        assignment_id: str,
        error_message: str,
        *,
        failure_category: str | None = None,
        next_retry_at: datetime | None = None,
    ) -> AgentAssignment:
        """Record a retry attempt or terminal failure when max retries are exhausted."""
        assignment = self._require_assignment(assignment_id)
        redacted_err, _ = redact_sensitive_text(error_message)
        assignment.errors.append(redacted_err)

        rs = assignment.retry_state
        rs.last_error = redacted_err
        rs.failure_category = failure_category
        rs.next_retry_at = next_retry_at

        if rs.attempt <= rs.max_retries:
            rs.attempt += 1
            rs.is_retrying = True
            assignment.status = AssignmentStatus.RETRYING
            event_type = TimelineEventType.RETRY_SCHEDULED
            summary = f"Retry scheduled (attempt {rs.attempt}/{rs.max_retries + 1}): {redacted_err}"
            why = f"Transient failure ({failure_category or 'runtime'}) triggered retry policy."
        else:
            rs.is_retrying = False
            assignment.status = AssignmentStatus.FAILED
            event_type = TimelineEventType.FAILURE_RECORDED
            summary = f"Retries exhausted after {rs.attempt} attempts: {redacted_err}"
            why = "Maximum retry budget exhausted; assignment marked failed."

        assignment.updated_at = datetime.now(UTC)
        self._emit_event(
            assignment,
            event_type,
            summary,
            why_acted=why,
            details={
                "attempt": rs.attempt,
                "max_retries": rs.max_retries,
                "is_retrying": rs.is_retrying,
                "failure_category": failure_category,
            },
        )
        return assignment

    def request_approval(
        self,
        assignment_id: str,
        request: HumanApprovalRequest,
    ) -> AgentAssignment:
        """Register a human approval request for an assignment (redacting sensitive text)."""
        assignment = self._require_assignment(assignment_id)
        title_red, c1 = redact_sensitive_text(request.title)
        act_red, c2 = redact_sensitive_text(request.action_summary)
        reason_red, c3 = redact_sensitive_text(request.reason)
        sanitized = request.model_copy(
            update={
                "assignment_id": assignment_id,
                "title": title_red,
                "action_summary": act_red,
                "reason": reason_red,
                "redaction_applied": request.redaction_applied or c1 or c2 or c3,
            }
        )
        assignment.approval_requests.append(sanitized)
        if sanitized.state == ApprovalState.PENDING:
            assignment.approval_state = ApprovalState.PENDING
            if assignment.status == AssignmentStatus.ACTIVE:
                assignment.status = AssignmentStatus.BLOCKED
        assignment.updated_at = datetime.now(UTC)
        self._emit_event(
            assignment,
            TimelineEventType.APPROVAL_REQUESTED,
            f"Human approval requested: {sanitized.title}",
            why_acted=sanitized.reason
            or sanitized.action_summary
            or "Action requires human approval.",
            details={
                "request_id": sanitized.request_id,
                "requested_by": sanitized.requested_by,
                "state": sanitized.state.value,
            },
        )
        return assignment

    def resolve_approval_request(
        self,
        assignment_id: str,
        request_id: str,
        *,
        approved: bool,
        resolved_by: str,
        resolution_note: str = "",
    ) -> AgentAssignment:
        """Approve or reject a specific human approval request."""
        assignment = self._require_assignment(assignment_id)
        target: HumanApprovalRequest | None = None
        for req in assignment.approval_requests:
            if req.request_id == request_id:
                target = req
                break
        if target is None:
            raise KeyError(
                f"Approval request '{request_id}' not found on assignment '{assignment_id}'"
            )

        note_red, _ = redact_sensitive_text(resolution_note)
        new_state = ApprovalState.APPROVED if approved else ApprovalState.REJECTED
        target.state = new_state
        target.resolved_by = resolved_by
        target.resolution_note = note_red
        target.resolved_at = datetime.now(UTC)

        # Recompute aggregate approval state for the assignment
        if any(r.state == ApprovalState.PENDING for r in assignment.approval_requests):
            assignment.approval_state = ApprovalState.PENDING
        elif any(r.state == ApprovalState.REJECTED for r in assignment.approval_requests):
            assignment.approval_state = ApprovalState.REJECTED
        else:
            assignment.approval_state = ApprovalState.APPROVED
            if assignment.status == AssignmentStatus.BLOCKED:
                assignment.status = AssignmentStatus.ACTIVE

        assignment.updated_at = datetime.now(UTC)
        self._emit_event(
            assignment,
            TimelineEventType.APPROVAL_RESOLVED,
            f"Approval '{target.title}' {new_state.value} by {resolved_by}",
            why_acted=note_red
            or f"Human reviewer '{resolved_by}' marked request {new_state.value}.",
            details={
                "request_id": request_id,
                "state": new_state.value,
                "resolved_by": resolved_by,
            },
        )
        return assignment

    def update_approval_state(
        self,
        assignment_id: str,
        approval_state: ApprovalState,
        approved_by: str | None = None,
    ) -> AgentAssignment:
        """Update the approval state of an assignment and its pending decisions/requests."""
        assignment = self._require_assignment(assignment_id)
        assignment.approval_state = approval_state
        for decision in assignment.decisions:
            if decision.approval_state == ApprovalState.PENDING:
                decision.approval_state = approval_state
                decision.approved_by = approved_by
        for req in assignment.approval_requests:
            if req.state == ApprovalState.PENDING:
                req.state = approval_state
                req.resolved_by = approved_by
                req.resolved_at = datetime.now(UTC)
        assignment.updated_at = datetime.now(UTC)
        self._emit_event(
            assignment,
            TimelineEventType.APPROVAL_RESOLVED,
            f"Assignment approval updated to {approval_state.value}",
            why_acted=f"Approval state updated by {approved_by or 'operator'}.",
            details={"approval_state": approval_state.value, "approved_by": approved_by},
        )
        return assignment

    def pause_assignment(
        self,
        assignment_id: str,
        *,
        actor: str = "user",
        reason: str = "",
    ) -> AgentAssignment:
        """Pause an assignment if pause control is advertised and state allows it."""
        assignment = self._require_assignment(assignment_id)
        if not assignment.supports_pause:
            raise ObservatoryControlError(
                f"Assignment '{assignment_id}' does not support pause control."
            )
        if assignment.status in (AssignmentStatus.COMPLETED, AssignmentStatus.CANCELLED):
            raise ObservatoryControlError(
                f"Cannot pause assignment '{assignment_id}' in terminal state '{assignment.status.value}'."
            )
        reason_red, _ = redact_sensitive_text(reason)
        assignment.status = AssignmentStatus.PAUSED
        assignment.control_note = reason_red or f"Paused by {actor}"
        assignment.updated_at = datetime.now(UTC)
        self._emit_event(
            assignment,
            TimelineEventType.CONTROL_PAUSED,
            f"Assignment paused by {actor}",
            why_acted=reason_red or f"Operator '{actor}' requested workflow pause.",
            details={"actor": actor, "reason": reason_red},
        )
        return assignment

    def resume_assignment(
        self,
        assignment_id: str,
        *,
        actor: str = "user",
        reason: str = "",
    ) -> AgentAssignment:
        """Resume a paused assignment."""
        assignment = self._require_assignment(assignment_id)
        if not assignment.supports_pause:
            raise ObservatoryControlError(
                f"Assignment '{assignment_id}' does not support pause/resume control."
            )
        if assignment.status != AssignmentStatus.PAUSED:
            raise ObservatoryControlError(
                f"Cannot resume assignment '{assignment_id}' from state '{assignment.status.value}'."
            )
        reason_red, _ = redact_sensitive_text(reason)
        assignment.status = AssignmentStatus.ACTIVE
        assignment.control_note = reason_red or f"Resumed by {actor}"
        assignment.updated_at = datetime.now(UTC)
        self._emit_event(
            assignment,
            TimelineEventType.CONTROL_RESUMED,
            f"Assignment resumed by {actor}",
            why_acted=reason_red or f"Operator '{actor}' resumed paused workflow.",
            details={"actor": actor, "reason": reason_red},
        )
        return assignment

    def cancel_assignment(
        self,
        assignment_id: str,
        *,
        actor: str = "user",
        reason: str = "",
    ) -> AgentAssignment:
        """Cancel an assignment if cancel control is advertised and state allows it."""
        assignment = self._require_assignment(assignment_id)
        if not assignment.supports_cancel:
            raise ObservatoryControlError(
                f"Assignment '{assignment_id}' does not support cancel control."
            )
        if assignment.status in (AssignmentStatus.COMPLETED, AssignmentStatus.CANCELLED):
            raise ObservatoryControlError(
                f"Cannot cancel assignment '{assignment_id}' in terminal state '{assignment.status.value}'."
            )
        reason_red, _ = redact_sensitive_text(reason)
        assignment.status = AssignmentStatus.CANCELLED
        assignment.retry_state.is_retrying = False
        assignment.control_note = reason_red or f"Cancelled by {actor}"
        assignment.updated_at = datetime.now(UTC)
        self._emit_event(
            assignment,
            TimelineEventType.CONTROL_CANCELLED,
            f"Assignment cancelled by {actor}",
            why_acted=reason_red or f"Operator '{actor}' cancelled workflow execution.",
            details={"actor": actor, "reason": reason_red},
        )
        return assignment

    def inspect_why_acted(self, assignment_id: str) -> AgentActionExplanation:
        """Return a complete, redacted causal explanation of why an agent acted."""
        assignment = self._require_assignment(assignment_id)
        tool_reasons = [
            {
                "call_id": tc.call_id,
                "tool_name": tc.tool_name,
                "model_used": tc.model_used or assignment.model_used,
                "status": tc.status.value,
                "why_invoked": tc.why_invoked
                or f"Executed '{tc.tool_name}' during '{assignment.current_task}'.",
                "arguments_summary": tc.arguments_summary,
                "timestamp": tc.timestamp.isoformat(),
            }
            for tc in assignment.tool_calls
        ]
        timeline_reasons = self.get_timeline(assignment_id=assignment_id)
        return AgentActionExplanation(
            assignment_id=assignment.assignment_id,
            agent_id=assignment.agent_id,
            role=assignment.role,
            task_title=assignment.task_title,
            current_task=assignment.current_task or assignment.task_title,
            model_used=assignment.model_used,
            dependencies=list(assignment.dependencies),
            decisions=list(assignment.decisions),
            tool_call_reasons=tool_reasons,
            timeline_reasons=timeline_reasons,
            evidence=list(assignment.evidence),
        )

    def get_timeline(
        self,
        *,
        assignment_id: str | None = None,
        workflow_id: str | None = None,
        event_type: TimelineEventType | None = None,
        limit: int = 200,
    ) -> list[WorkflowTimelineEvent]:
        """Return ordered real workflow timeline events with optional filters."""
        items = [
            evt
            for evt in self._timeline
            if (assignment_id is None or evt.assignment_id == assignment_id)
            and (workflow_id is None or evt.workflow_id == workflow_id)
            and (event_type is None or evt.event_type == event_type)
        ]
        if limit > 0 and len(items) > limit:
            return items[-limit:]
        return items

    def get_snapshot(
        self,
        status_filter: AssignmentStatus | None = None,
        approval_filter: ApprovalState | None = None,
        workflow_id: str | None = None,
    ) -> AgentObservatorySnapshot:
        """Build a snapshot from persisted real workflow telemetry with optional filters."""
        all_items = [
            item
            for item in self._assignments.values()
            if workflow_id is None or item.workflow_id == workflow_id
        ]
        filtered = [
            item
            for item in all_items
            if (status_filter is None or item.status == status_filter)
            and (approval_filter is None or item.approval_state == approval_filter)
        ]
        pending_approvals = [
            req
            for item in all_items
            for req in item.approval_requests
            if req.state == ApprovalState.PENDING
        ]
        return AgentObservatorySnapshot(
            total_assignments=len(all_items),
            active_count=sum(1 for a in all_items if a.status == AssignmentStatus.ACTIVE),
            completed_count=sum(1 for a in all_items if a.status == AssignmentStatus.COMPLETED),
            failed_count=sum(1 for a in all_items if a.status == AssignmentStatus.FAILED),
            paused_count=sum(1 for a in all_items if a.status == AssignmentStatus.PAUSED),
            cancelled_count=sum(1 for a in all_items if a.status == AssignmentStatus.CANCELLED),
            retrying_count=sum(1 for a in all_items if a.status == AssignmentStatus.RETRYING),
            pending_approvals_count=sum(
                1 for a in all_items if a.approval_state == ApprovalState.PENDING
            ),
            total_tool_calls=sum(len(a.tool_calls) for a in all_items),
            total_errors=sum(len(a.errors) for a in all_items),
            total_cost_usd=round(sum(a.budget.cost_usd for a in all_items), 6),
            total_elapsed_seconds=round(sum(a.budget.elapsed_seconds for a in all_items), 3),
            total_tokens=sum(a.budget.total_tokens for a in all_items),
            total_evidence_items=sum(len(a.evidence) for a in all_items),
            telemetry_source="real_workflow_telemetry",
            simulated_telemetry=False,
            assignments=filtered,
            timeline=self.get_timeline(workflow_id=workflow_id),
            pending_approvals=pending_approvals,
        )

    def _require_assignment(self, assignment_id: str) -> AgentAssignment:
        assignment = self._assignments.get(assignment_id)
        if assignment is None:
            raise KeyError(f"Assignment '{assignment_id}' not found")
        return assignment
