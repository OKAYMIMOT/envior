"""Pydantic contracts for LM-10 — Dynamic Subagent Coordination.

Extends ENVIOR's subagent delegation layer with:
- Agent-to-specialist-profile policy bindings (without altering agent permissions)
- Traceable profile switching across subtasks
- Shared model session usage accounting across concurrent logical subagents
- Coordinated execution reports and API request/response contracts
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.agent_contracts import AgentRole, ConflictPolicy
from packages.common_models.subagent_delegation import (
    AggregatedDelegationResult,
    WorkspaceIsolationMode,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class AgentProfilePolicy(BaseModel):
    """Declares which specialist profiles an agent role is permitted to use."""

    role: AgentRole
    allowed_profiles: list[str] = Field(min_length=1)
    default_profile: str
    preserve_permissions: bool = True
    notes: str = ""


class ProfileSwitchTrace(BaseModel):
    """Immutable trace record when a logical agent uses or switches specialist profiles."""

    trace_id: str
    plan_id: str
    subtask_id: str
    subagent_id: str
    role: AgentRole
    from_profile_id: str | None = None
    to_profile_id: str
    model_id: str
    session_id: str | None = None
    reused_session: bool = False
    routing_reason: str = ""
    timestamp: datetime = Field(default_factory=_utc_now)


class SharedModelUsageSummary(BaseModel):
    """Quantifies shared model infrastructure reuse across coordinated subagents."""

    total_subtasks: int = 0
    distinct_agents: int = 0
    distinct_models_used: int = 0
    distinct_sessions_used: int = 0
    session_reuse_count: int = 0
    duplicate_loads_prevented: int = 0
    session_reuse_ratio: float = 0.0
    sessions_by_model: dict[str, list[str]] = Field(default_factory=dict)
    agents_by_session: dict[str, list[str]] = Field(default_factory=dict)


class CoordinatedSubtaskSpec(BaseModel):
    """Subtask specification for LM-10 coordinated specialist execution."""

    subtask_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=256)
    objective: str = Field(min_length=1)
    role: AgentRole
    specialist_profile_id: str | None = None
    task_category: str = "engineering"
    required_capabilities: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    owned_paths: list[str] = Field(default_factory=list)
    workspace_mode: WorkspaceIsolationMode = WorkspaceIsolationMode.SHARED_SERIALIZED
    conflict_policy: ConflictPolicy = ConflictPolicy.FAIL_FAST
    input_payload: dict[str, Any] = Field(default_factory=dict)
    scoped_context: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: float = Field(default=60.0, gt=0)
    priority: int = Field(default=50, ge=1, le=100)
    model_id_override: str | None = None


class CreateCoordinationPlanRequest(BaseModel):
    """API request to create an LM-10 dynamic subagent coordination plan."""

    parent_task_id: str = Field(min_length=1)
    parent_workflow_id: str = Field(min_length=1)
    parent_objective: str = Field(min_length=1)
    parent_context: dict[str, Any] = Field(default_factory=dict)
    subtasks: list[CoordinatedSubtaskSpec] = Field(min_length=1)
    max_parallel: int = Field(default=4, ge=1, le=16)


class CoordinationPlanRecord(BaseModel):
    """Stored metadata for a coordinated multi-agent plan."""

    plan_id: str
    parent_task_id: str
    parent_workflow_id: str
    parent_objective: str
    subtask_profiles: dict[str, str] = Field(default_factory=dict)
    subtask_models: dict[str, str] = Field(default_factory=dict)
    subtask_roles: dict[str, AgentRole] = Field(default_factory=dict)
    execution_order: list[str] = Field(default_factory=list)
    parallel_waves: list[list[str]] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utc_now)


class CoordinatedExecutionReport(BaseModel):
    """Aggregated structured result of an LM-10 coordinated plan execution."""

    plan_id: str
    parent_task_id: str
    parent_workflow_id: str
    status: str
    delegation_result: AggregatedDelegationResult
    profile_switches: list[ProfileSwitchTrace] = Field(default_factory=list)
    shared_model_usage: SharedModelUsageSummary = Field(default_factory=SharedModelUsageSummary)
    subtask_routing: dict[str, dict[str, Any]] = Field(default_factory=dict)
    recovery_actions: list[dict[str, Any]] = Field(default_factory=list)
    completed_at: datetime = Field(default_factory=_utc_now)
