"""Agent Observatory models and service for PR 18.5.

Tracks actual agent assignments, tool calls, decisions, outputs, errors,
and approval states from persisted records without fabricated telemetry.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class ApprovalState(str, Enum):
    """Approval gate state for an agent assignment or decision."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    NOT_REQUIRED = "not_required"


class ToolCallStatus(str, Enum):
    """Execution status of a recorded tool call."""

    RUNNING = "running"
    SUCCESS = "success"
    ERROR = "error"


class AssignmentStatus(str, Enum):
    """Lifecycle status of an agent assignment."""

    ACTIVE = "active"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"


class ToolCallRecord(BaseModel):
    """Recorded tool invocation by an agent."""

    call_id: str
    tool_name: str
    arguments_summary: str = ""
    status: ToolCallStatus = ToolCallStatus.SUCCESS
    output_summary: Optional[str] = None
    error_message: Optional[str] = None
    duration_ms: int = 0
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AgentDecision(BaseModel):
    """Recorded decision made during an agent assignment."""

    decision_id: str
    summary: str
    rationale: str = ""
    approval_state: ApprovalState = ApprovalState.NOT_REQUIRED
    approved_by: Optional[str] = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AgentAssignment(BaseModel):
    """Full observatory record for a single agent assignment."""

    assignment_id: str
    agent_id: str
    role: str
    task_title: str
    status: AssignmentStatus = AssignmentStatus.ACTIVE
    tool_calls: List[ToolCallRecord] = Field(default_factory=list)
    decisions: List[AgentDecision] = Field(default_factory=list)
    outputs: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
    approval_state: ApprovalState = ApprovalState.NOT_REQUIRED
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AgentObservatorySnapshot(BaseModel):
    """Aggregated observatory view derived from persisted assignment records."""

    total_assignments: int
    active_count: int
    completed_count: int
    failed_count: int
    pending_approvals_count: int
    total_tool_calls: int
    total_errors: int
    assignments: List[AgentAssignment]


class AgentObservatoryService:
    """Service for recording and querying agent observatory telemetry."""

    def __init__(self) -> None:
        self._assignments: Dict[str, AgentAssignment] = {}

    def record_assignment(self, assignment: AgentAssignment) -> AgentAssignment:
        """Persist or update an agent assignment record."""
        self._assignments[assignment.assignment_id] = assignment
        return assignment

    def get_assignment(self, assignment_id: str) -> Optional[AgentAssignment]:
        """Return a single assignment by ID, or None if not found."""
        return self._assignments.get(assignment_id)

    def record_tool_call(self, assignment_id: str, tool_call: ToolCallRecord) -> AgentAssignment:
        """Append a tool call record to an existing assignment."""
        assignment = self._require_assignment(assignment_id)
        assignment.tool_calls.append(tool_call)
        if tool_call.status == ToolCallStatus.ERROR and tool_call.error_message:
            assignment.errors.append(tool_call.error_message)
        assignment.updated_at = datetime.now(timezone.utc)
        return assignment

    def record_decision(self, assignment_id: str, decision: AgentDecision) -> AgentAssignment:
        """Append a decision record to an existing assignment."""
        assignment = self._require_assignment(assignment_id)
        assignment.decisions.append(decision)
        if decision.approval_state == ApprovalState.PENDING:
            assignment.approval_state = ApprovalState.PENDING
        assignment.updated_at = datetime.now(timezone.utc)
        return assignment

    def record_output(self, assignment_id: str, output: str) -> AgentAssignment:
        """Append an output artifact/message to an existing assignment."""
        assignment = self._require_assignment(assignment_id)
        assignment.outputs.append(output)
        assignment.updated_at = datetime.now(timezone.utc)
        return assignment

    def record_error(self, assignment_id: str, error: str) -> AgentAssignment:
        """Append an error message to an existing assignment."""
        assignment = self._require_assignment(assignment_id)
        assignment.errors.append(error)
        assignment.updated_at = datetime.now(timezone.utc)
        return assignment

    def update_approval_state(
        self,
        assignment_id: str,
        approval_state: ApprovalState,
        approved_by: Optional[str] = None,
    ) -> AgentAssignment:
        """Update the approval state of an assignment."""
        assignment = self._require_assignment(assignment_id)
        assignment.approval_state = approval_state
        for decision in assignment.decisions:
            if decision.approval_state == ApprovalState.PENDING:
                decision.approval_state = approval_state
                decision.approved_by = approved_by
        assignment.updated_at = datetime.now(timezone.utc)
        return assignment

    def get_snapshot(
        self,
        status_filter: Optional[AssignmentStatus] = None,
        approval_filter: Optional[ApprovalState] = None,
    ) -> AgentObservatorySnapshot:
        """Build a snapshot from persisted assignments with optional filters."""
        all_items = list(self._assignments.values())
        filtered = [
            item
            for item in all_items
            if (status_filter is None or item.status == status_filter)
            and (approval_filter is None or item.approval_state == approval_filter)
        ]
        return AgentObservatorySnapshot(
            total_assignments=len(all_items),
            active_count=sum(1 for a in all_items if a.status == AssignmentStatus.ACTIVE),
            completed_count=sum(1 for a in all_items if a.status == AssignmentStatus.COMPLETED),
            failed_count=sum(1 for a in all_items if a.status == AssignmentStatus.FAILED),
            pending_approvals_count=sum(
                1 for a in all_items if a.approval_state == ApprovalState.PENDING
            ),
            total_tool_calls=sum(len(a.tool_calls) for a in all_items),
            total_errors=sum(len(a.errors) for a in all_items),
            assignments=filtered,
        )

    def _require_assignment(self, assignment_id: str) -> AgentAssignment:
        assignment = self._assignments.get(assignment_id)
        if assignment is None:
            raise KeyError(f"Assignment '{assignment_id}' not found")
        return assignment
