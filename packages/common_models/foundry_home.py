"""Foundry Home and Project Command Center models and event-driven projection (P6-03).

Reuses ENVIOR's canonical ProjectStateStore (P1-05), ProjectContract enums (P1-01),
and command_orchestration lifecycle primitives so Foundry Home is strictly driven
by canonical append-only project events with zero fake live progress.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator

from packages.common_models.project_contract import ApprovalStatus, RequirementStatus
from packages.common_models.project_state import (
    CanonicalProjectStateStore,
    EventSource,
    InvalidProjectTransitionError,
    ProjectEvent,
    ProjectEventType,
    ProjectLifecycleState,
    ProjectNotFoundError,
    ProjectState,
    build_ui_read_model,
    verify_event_chain,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class WorkItemStatus(StrEnum):
    """Canonical execution status for a project work item."""

    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    BLOCKED = "blocked"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_WORK_STATUSES: frozenset[WorkItemStatus] = frozenset(
    {WorkItemStatus.COMPLETED, WorkItemStatus.FAILED, WorkItemStatus.CANCELLED}
)


class BlockerCategory(StrEnum):
    """Category describing why a project or work item is blocked."""

    APPROVAL = "approval"
    VERIFICATION = "verification"
    DEPENDENCY = "dependency"
    BUDGET = "budget"
    FAILURE = "failure"
    POLICY = "policy"


class RecoveryState(StrEnum):
    """Recovery lifecycle for a recorded failure."""

    UNRECOVERED = "unrecovered"
    RETRYING = "retrying"
    RECOVERED = "recovered"
    MANUAL_ACTION_REQUIRED = "manual_action_required"


class ControlAction(StrEnum):
    """User-invocable control actions supported by the command center."""

    PAUSE_WORK = "pause_work"
    RESUME_WORK = "resume_work"
    CANCEL_WORK = "cancel_work"
    PAUSE_PROJECT = "pause_project"
    RESUME_PROJECT = "resume_project"
    APPROVE = "approve"
    REJECT = "reject"
    RETRY = "retry"


class WorkItemSummary(BaseModel):
    """Truthful work item state derived from canonical project events."""

    work_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    work_type: str = Field(default="build", min_length=1)
    status: WorkItemStatus = WorkItemStatus.QUEUED
    progress_pct: float | None = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Explicit milestone progress recorded by an event; None when unknown (never fabricated).",
    )
    progress_source: str = Field(
        default="canonical_event",
        description="Provenance of progress data; always 'canonical_event' or 'unreported'.",
    )
    is_simulated: bool = False
    supports_pause: bool = True
    supports_cancel: bool = True
    can_pause: bool = False
    can_resume: bool = False
    can_cancel: bool = False
    blocker_reason: str | None = None
    resolution_hint: str | None = None
    last_event_seq: int = Field(default=0, ge=0)
    updated_at: datetime = Field(default_factory=_utcnow)

    @model_validator(mode="after")
    def _validate_blocked_explanation(self) -> WorkItemSummary:
        if self.status == WorkItemStatus.BLOCKED:
            if not (self.blocker_reason and self.blocker_reason.strip()):
                raise ValueError("Blocked work items must include a non-empty blocker_reason.")
            if not (self.resolution_hint and self.resolution_hint.strip()):
                raise ValueError("Blocked work items must include a non-empty resolution_hint.")
        self.can_pause = self.supports_pause and self.status in {
            WorkItemStatus.RUNNING,
            WorkItemStatus.QUEUED,
        }
        self.can_resume = self.supports_pause and self.status == WorkItemStatus.PAUSED
        self.can_cancel = self.supports_cancel and self.status not in TERMINAL_WORK_STATUSES
        if self.progress_pct is None:
            self.progress_source = "unreported"
        return self


class BlockerItem(BaseModel):
    """Explains why work or the project is blocked and what resolves it."""

    blocker_id: str = Field(default_factory=lambda: f"blk-{uuid4().hex[:10]}")
    title: str = Field(min_length=1)
    category: BlockerCategory = BlockerCategory.DEPENDENCY
    severity: str = Field(default="high")
    reason: str = Field(min_length=1)
    resolution_steps: list[str] = Field(min_length=1)
    related_work_id: str | None = None
    since_event_seq: int = Field(default=0, ge=0)
    resolved: bool = False


class ApprovalItem(BaseModel):
    """Pending or resolved human approval gate."""

    approval_id: str = Field(default_factory=lambda: f"apr-{uuid4().hex[:10]}")
    title: str = Field(min_length=1)
    approval_type: str = Field(default="architecture")
    status: ApprovalStatus = ApprovalStatus.PENDING
    requested_by: str = Field(default="system")
    reason: str = Field(default="")
    related_work_id: str | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    event_seq: int = Field(default=0, ge=0)


class VerifiedMilestone(BaseModel):
    """Last evidence-backed verified milestone recorded for the project."""

    milestone_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    verified_at: datetime = Field(default_factory=_utcnow)
    evidence_ref: str = Field(min_length=1)
    gate_summary: str = Field(default="")
    event_seq: int = Field(default=0, ge=0)


class RequirementSummary(BaseModel):
    """Requirement tracking summary derived from canonical project events."""

    requirement_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    priority: str = Field(default="must")
    status: RequirementStatus = RequirementStatus.APPROVED

    @property
    def is_remaining(self) -> bool:
        return self.status not in {
            RequirementStatus.VERIFIED,
            RequirementStatus.DEFERRED,
            RequirementStatus.REJECTED,
        }


class BudgetSnapshot(BaseModel):
    """Cost and time budget telemetry for the project."""

    cost_spent_usd: float = Field(default=0.0, ge=0.0)
    cost_budget_usd: float = Field(default=0.0, ge=0.0)
    cost_utilization_pct: float | None = None
    elapsed_seconds: float = Field(default=0.0, ge=0.0)
    time_budget_seconds: float = Field(default=0.0, ge=0.0)
    time_utilization_pct: float | None = None
    over_budget: bool = False
    currency: str = Field(default="USD")

    @model_validator(mode="after")
    def _compute_utilization(self) -> BudgetSnapshot:
        cost_over = False
        time_over = False
        if self.cost_budget_usd > 0:
            self.cost_utilization_pct = round(
                (self.cost_spent_usd / self.cost_budget_usd) * 100.0, 2
            )
            cost_over = self.cost_spent_usd > self.cost_budget_usd
        else:
            self.cost_utilization_pct = None
        if self.time_budget_seconds > 0:
            self.time_utilization_pct = round(
                (self.elapsed_seconds / self.time_budget_seconds) * 100.0, 2
            )
            time_over = self.elapsed_seconds > self.time_budget_seconds
        else:
            self.time_utilization_pct = None
        self.over_budget = cost_over or time_over
        return self


class FailureRecoveryItem(BaseModel):
    """Recent failure record and its current recovery state."""

    failure_id: str = Field(default_factory=lambda: f"fail-{uuid4().hex[:10]}")
    work_id: str | None = None
    summary: str = Field(min_length=1)
    error_detail: str = Field(default="")
    failed_at: datetime = Field(default_factory=_utcnow)
    event_seq: int = Field(default=0, ge=0)
    recovery_state: RecoveryState = RecoveryState.UNRECOVERED
    recovery_action_hint: str = Field(default="Inspect failure logs and retry or adjust scope.")


class RecommendedAction(BaseModel):
    """Single obvious next useful action for the user."""

    action_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    priority: str = Field(default="normal")  # urgent | high | normal
    action_type: str = Field(min_length=1)
    target_id: str | None = None
    api_endpoint: str | None = None
    requires_approval: bool = False


class FoundryHomeSnapshot(BaseModel):
    """Event-driven Foundry Home & Project Command Center read model (P6-03)."""

    project_id: str
    project_name: str
    lifecycle_state: ProjectLifecycleState
    health_status: str
    version: int
    event_count: int
    event_chain_valid: bool
    last_event_seq: int
    last_updated_at: datetime
    allowed_next_states: list[ProjectLifecycleState]

    active_work: list[WorkItemSummary] = Field(default_factory=list)
    queued_work: list[WorkItemSummary] = Field(default_factory=list)
    all_work: list[WorkItemSummary] = Field(default_factory=list)
    blockers: list[BlockerItem] = Field(default_factory=list)
    pending_approvals: list[ApprovalItem] = Field(default_factory=list)
    last_verified_milestone: VerifiedMilestone | None = None
    remaining_requirements: list[RequirementSummary] = Field(default_factory=list)
    total_requirements: int = 0
    completed_requirements: int = 0
    budget: BudgetSnapshot = Field(default_factory=BudgetSnapshot)
    next_recommended_action: RecommendedAction
    recent_failures: list[FailureRecoveryItem] = Field(default_factory=list)
    supported_controls: list[ControlAction] = Field(default_factory=list)

    canonical_event_driven: bool = True
    has_simulated_progress: bool = False


class WorkControlError(ValueError):
    """Raised when a pause, resume, or cancel control is not supported for a work item."""


def _compute_next_action(
    *,
    project_id: str,
    state: ProjectState,
    active_work: list[WorkItemSummary],
    queued_work: list[WorkItemSummary],
    blockers: list[BlockerItem],
    pending_approvals: list[ApprovalItem],
    remaining_requirements: list[RequirementSummary],
    budget: BudgetSnapshot,
    recent_failures: list[FailureRecoveryItem],
) -> RecommendedAction:
    """Deterministically compute the single most useful next action."""
    unrecovered = [
        f
        for f in recent_failures
        if f.recovery_state in {RecoveryState.UNRECOVERED, RecoveryState.MANUAL_ACTION_REQUIRED}
    ]
    if unrecovered:
        latest = unrecovered[-1]
        return RecommendedAction(
            action_id=f"recover-{latest.failure_id}",
            title=f"Recover from failure: {latest.summary}",
            rationale=latest.recovery_action_hint,
            priority="urgent",
            action_type="recover_failure",
            target_id=latest.work_id or latest.failure_id,
            api_endpoint=f"/api/v1/foundry-home/projects/{project_id}",
        )

    if pending_approvals:
        first = pending_approvals[0]
        return RecommendedAction(
            action_id=f"approve-{first.approval_id}",
            title=f"Review approval: {first.title}",
            rationale=first.reason or f"Pending {first.approval_type} approval is gating progress.",
            priority="urgent",
            action_type="resolve_approval",
            target_id=first.approval_id,
            api_endpoint=f"/api/v1/foundry-home/projects/{project_id}/approvals/{first.approval_id}/resolve",
            requires_approval=True,
        )

    if blockers:
        top = blockers[0]
        hint = top.resolution_steps[0] if top.resolution_steps else "Resolve blocking condition."
        return RecommendedAction(
            action_id=f"unblock-{top.blocker_id}",
            title=f"Resolve blocker: {top.title}",
            rationale=f"Blocked because: {top.reason}. Next step: {hint}",
            priority="urgent",
            action_type="resolve_blocker",
            target_id=top.related_work_id or top.blocker_id,
            api_endpoint=f"/api/v1/foundry-home/projects/{project_id}",
        )

    if budget.over_budget:
        return RecommendedAction(
            action_id=f"budget-{project_id}",
            title="Review exceeded project budget",
            rationale=(
                f"Cost spent ${budget.cost_spent_usd:.2f} / ${budget.cost_budget_usd:.2f} "
                f"or elapsed {budget.elapsed_seconds:.0f}s / {budget.time_budget_seconds:.0f}s."
            ),
            priority="high",
            action_type="review_budget",
            target_id=project_id,
            api_endpoint=f"/api/v1/foundry-home/projects/{project_id}/pause",
        )

    if state.lifecycle_state == ProjectLifecycleState.PAUSED:
        return RecommendedAction(
            action_id=f"resume-project-{project_id}",
            title="Resume paused project",
            rationale="Project is currently paused; resume execution when ready.",
            priority="high",
            action_type="resume_project",
            target_id=project_id,
            api_endpoint=f"/api/v1/foundry-home/projects/{project_id}",
        )

    if active_work:
        running = active_work[0]
        return RecommendedAction(
            action_id=f"monitor-{running.work_id}",
            title=f"Monitor active work: {running.title}",
            rationale="Work is actively running; pause or cancel if intervention is required.",
            priority="normal",
            action_type="monitor_work",
            target_id=running.work_id,
            api_endpoint=f"/api/v1/foundry-home/projects/{project_id}/work/{running.work_id}/pause",
        )

    if queued_work:
        nxt = queued_work[0]
        return RecommendedAction(
            action_id=f"start-{nxt.work_id}",
            title=f"Start queued work: {nxt.title}",
            rationale=f"{len(queued_work)} queued item(s) ready for execution.",
            priority="normal",
            action_type="start_work",
            target_id=nxt.work_id,
            api_endpoint=f"/api/v1/foundry-home/projects/{project_id}",
        )

    if remaining_requirements:
        req = remaining_requirements[0]
        return RecommendedAction(
            action_id=f"plan-{req.requirement_id}",
            title=f"Plan remaining requirement: {req.title}",
            rationale=f"{len(remaining_requirements)} requirement(s) remain unverified.",
            priority="normal",
            action_type="plan_requirement",
            target_id=req.requirement_id,
            api_endpoint=f"/api/v1/foundry-home/projects/{project_id}/work",
        )

    if state.lifecycle_state == ProjectLifecycleState.READY:
        return RecommendedAction(
            action_id=f"deploy-{project_id}",
            title="Review release dossier and deploy",
            rationale="All tracked requirements are verified and project is ready.",
            priority="normal",
            action_type="deploy_project",
            target_id=project_id,
            api_endpoint=f"/api/v1/foundry-home/projects/{project_id}",
        )

    return RecommendedAction(
        action_id=f"advance-{project_id}",
        title=f"Advance project from {state.lifecycle_state.value}",
        rationale="No blockers or active work; queue the next vertical slice or transition state.",
        priority="normal",
        action_type="advance_lifecycle",
        target_id=project_id,
        api_endpoint=f"/api/v1/foundry-home/projects/{project_id}/work",
    )


def project_foundry_home(
    state: ProjectState,
    events: list[ProjectEvent],
) -> FoundryHomeSnapshot:
    """Deterministically project FoundryHomeSnapshot from canonical ProjectState + events."""
    ui_model = build_ui_read_model(state, events)
    chain_ok = verify_event_chain(events)

    work_by_id: dict[str, WorkItemSummary] = {}
    blockers_by_id: dict[str, BlockerItem] = {}
    approvals_by_id: dict[str, ApprovalItem] = {}
    requirements_by_id: dict[str, RequirementSummary] = {}
    failures_by_id: dict[str, FailureRecoveryItem] = {}
    last_milestone: VerifiedMilestone | None = None
    budget_data: dict[str, Any] = {}

    for ev in events:
        meta = ev.payload.get("metadata")
        if not isinstance(meta, dict):
            continue
        op = meta.get("foundry_op")
        data = meta.get("foundry_data")
        if not isinstance(op, str) or not isinstance(data, dict):
            continue

        if op == "work_upsert":
            item = WorkItemSummary(
                work_id=str(data["work_id"]),
                title=str(data["title"]),
                work_type=str(data.get("work_type", "build")),
                status=WorkItemStatus(data.get("status", WorkItemStatus.QUEUED.value)),
                progress_pct=data.get("progress_pct"),
                progress_source="canonical_event"
                if data.get("progress_pct") is not None
                else "unreported",
                is_simulated=False,
                supports_pause=bool(data.get("supports_pause", True)),
                supports_cancel=bool(data.get("supports_cancel", True)),
                blocker_reason=data.get("blocker_reason"),
                resolution_hint=data.get("resolution_hint"),
                last_event_seq=ev.seq,
                updated_at=ev.timestamp,
            )
            work_by_id[item.work_id] = item
            # Keep an explicit blocker entry synchronized for blocked work items
            auto_blk_id = f"work-blk-{item.work_id}"
            if item.status == WorkItemStatus.BLOCKED:
                blockers_by_id[auto_blk_id] = BlockerItem(
                    blocker_id=auto_blk_id,
                    title=f"Blocked work: {item.title}",
                    category=BlockerCategory(
                        data.get("blocker_category", BlockerCategory.DEPENDENCY.value)
                    ),
                    severity=str(data.get("severity", "high")),
                    reason=item.blocker_reason or "",
                    resolution_steps=[item.resolution_hint or "Resolve blocking dependency."],
                    related_work_id=item.work_id,
                    since_event_seq=ev.seq,
                    resolved=False,
                )
            elif auto_blk_id in blockers_by_id:
                blockers_by_id[auto_blk_id] = blockers_by_id[auto_blk_id].model_copy(
                    update={"resolved": True}
                )

        elif op == "blocker_upsert":
            blk = BlockerItem(
                blocker_id=str(data.get("blocker_id") or f"blk-{ev.seq}"),
                title=str(data["title"]),
                category=BlockerCategory(data.get("category", BlockerCategory.DEPENDENCY.value)),
                severity=str(data.get("severity", "high")),
                reason=str(data["reason"]),
                resolution_steps=list(data["resolution_steps"]),
                related_work_id=data.get("related_work_id"),
                since_event_seq=ev.seq,
                resolved=bool(data.get("resolved", False)),
            )
            blockers_by_id[blk.blocker_id] = blk

        elif op == "approval_upsert":
            apr = ApprovalItem(
                approval_id=str(data.get("approval_id") or f"apr-{ev.seq}"),
                title=str(data["title"]),
                approval_type=str(data.get("approval_type", "architecture")),
                status=ApprovalStatus(data.get("status", ApprovalStatus.PENDING.value)),
                requested_by=str(data.get("requested_by", ev.actor)),
                reason=str(data.get("reason", "")),
                related_work_id=data.get("related_work_id"),
                decided_by=data.get("decided_by"),
                decided_at=ev.timestamp if data.get("decided_by") else None,
                event_seq=ev.seq,
            )
            approvals_by_id[apr.approval_id] = apr

        elif op == "milestone_verified":
            last_milestone = VerifiedMilestone(
                milestone_id=str(data["milestone_id"]),
                label=str(data["label"]),
                verified_at=ev.timestamp,
                evidence_ref=str(data["evidence_ref"]),
                gate_summary=str(data.get("gate_summary", "")),
                event_seq=ev.seq,
            )

        elif op == "requirements_upsert":
            for raw_req in data.get("requirements", []):
                req = RequirementSummary(
                    requirement_id=str(raw_req["requirement_id"]),
                    title=str(raw_req["title"]),
                    priority=str(raw_req.get("priority", "must")),
                    status=RequirementStatus(
                        raw_req.get("status", RequirementStatus.APPROVED.value)
                    ),
                )
                requirements_by_id[req.requirement_id] = req

        elif op == "budget_update":
            budget_data.update(data)

        elif op == "failure_recorded":
            fail = FailureRecoveryItem(
                failure_id=str(data.get("failure_id") or f"fail-{ev.seq}"),
                work_id=data.get("work_id"),
                summary=str(data["summary"]),
                error_detail=str(data.get("error_detail", "")),
                failed_at=ev.timestamp,
                event_seq=ev.seq,
                recovery_state=RecoveryState(
                    data.get("recovery_state", RecoveryState.UNRECOVERED.value)
                ),
                recovery_action_hint=str(
                    data.get(
                        "recovery_action_hint",
                        "Inspect failure logs and retry or adjust scope.",
                    )
                ),
            )
            failures_by_id[fail.failure_id] = fail

        elif op == "failure_recovery_updated":
            fid = str(data["failure_id"])
            if fid in failures_by_id:
                failures_by_id[fid] = failures_by_id[fid].model_copy(
                    update={
                        "recovery_state": RecoveryState(data["recovery_state"]),
                        "recovery_action_hint": str(
                            data.get(
                                "recovery_action_hint", failures_by_id[fid].recovery_action_hint
                            )
                        ),
                    }
                )

    all_work = list(work_by_id.values())
    active_work = [
        w
        for w in all_work
        if w.status
        in {
            WorkItemStatus.RUNNING,
            WorkItemStatus.PAUSED,
            WorkItemStatus.BLOCKED,
            WorkItemStatus.AWAITING_APPROVAL,
        }
    ]
    queued_work = [w for w in all_work if w.status == WorkItemStatus.QUEUED]
    active_blockers = [b for b in blockers_by_id.values() if not b.resolved]
    pending_approvals = [a for a in approvals_by_id.values() if a.status == ApprovalStatus.PENDING]

    all_reqs = list(requirements_by_id.values())
    remaining_reqs = [r for r in all_reqs if r.is_remaining]
    completed_reqs = sum(1 for r in all_reqs if r.status == RequirementStatus.VERIFIED)
    budget = BudgetSnapshot(**budget_data) if budget_data else BudgetSnapshot()
    recent_failures = list(failures_by_id.values())

    controls: list[ControlAction] = []
    if any(w.can_pause for w in all_work):
        controls.append(ControlAction.PAUSE_WORK)
    if any(w.can_resume for w in all_work):
        controls.append(ControlAction.RESUME_WORK)
    if any(w.can_cancel for w in all_work):
        controls.append(ControlAction.CANCEL_WORK)
    if ProjectLifecycleState.PAUSED in ui_model.allowed_next_states:
        controls.append(ControlAction.PAUSE_PROJECT)
    if state.lifecycle_state == ProjectLifecycleState.PAUSED:
        controls.append(ControlAction.RESUME_PROJECT)
    if pending_approvals:
        controls.extend([ControlAction.APPROVE, ControlAction.REJECT])

    next_action = _compute_next_action(
        project_id=state.project_id,
        state=state,
        active_work=active_work,
        queued_work=queued_work,
        blockers=active_blockers,
        pending_approvals=pending_approvals,
        remaining_requirements=remaining_reqs,
        budget=budget,
        recent_failures=recent_failures,
    )

    return FoundryHomeSnapshot(
        project_id=ui_model.project_id,
        project_name=ui_model.name,
        lifecycle_state=ui_model.lifecycle_state,
        health_status=ui_model.health_status,
        version=ui_model.version,
        event_count=ui_model.event_count,
        event_chain_valid=chain_ok,
        last_event_seq=state.last_event_seq,
        last_updated_at=ui_model.last_updated_at,
        allowed_next_states=ui_model.allowed_next_states,
        active_work=active_work,
        queued_work=queued_work,
        all_work=all_work,
        blockers=active_blockers,
        pending_approvals=pending_approvals,
        last_verified_milestone=last_milestone,
        remaining_requirements=remaining_reqs,
        total_requirements=len(all_reqs),
        completed_requirements=completed_reqs,
        budget=budget,
        next_recommended_action=next_action,
        recent_failures=recent_failures,
        supported_controls=controls,
        canonical_event_driven=True,
        has_simulated_progress=False,
    )


class FoundryCommandCenter:
    """Canonical event-driven Foundry Home & Project Command Center service."""

    def __init__(
        self,
        state_store: CanonicalProjectStateStore | None = None,
        storage_dir: Path | str | None = None,
    ) -> None:
        self._store = state_store or CanonicalProjectStateStore(storage_dir=storage_dir)

    @property
    def state_store(self) -> CanonicalProjectStateStore:
        return self._store

    def _append_foundry_op(
        self,
        *,
        project_id: str,
        op: str,
        data: dict[str, Any],
        actor: str = "system",
        source: EventSource = EventSource.UI,
        idempotency_key: str | None = None,
    ) -> ProjectEvent:
        state = self._store.get_state(project_id)
        result = self._store.record_event(
            project_id=project_id,
            event_type=ProjectEventType.METADATA_UPDATED,
            expected_version=state.version,
            actor=actor,
            source=source,
            payload={"metadata": {"foundry_op": op, "foundry_data": data}},
            idempotency_key=idempotency_key,
        )
        return result.event

    def create_project(
        self,
        *,
        project_id: str,
        name: str,
        actor: str = "system",
        source: EventSource = EventSource.UI,
        initial_state: ProjectLifecycleState = ProjectLifecycleState.DRAFT,
        cost_budget_usd: float = 0.0,
        time_budget_seconds: float = 0.0,
    ) -> FoundryHomeSnapshot:
        self._store.create_project(
            project_id=project_id,
            name=name,
            actor=actor,
            source=source,
            initial_state=initial_state,
        )
        if cost_budget_usd > 0 or time_budget_seconds > 0:
            self.record_budget_usage(
                project_id=project_id,
                cost_budget_usd=cost_budget_usd,
                time_budget_seconds=time_budget_seconds,
                actor=actor,
                source=source,
            )
        return self.get_foundry_home(project_id)

    def transition_project(
        self,
        *,
        project_id: str,
        target_state: ProjectLifecycleState,
        actor: str = "user",
        source: EventSource = EventSource.UI,
        reason: str = "",
    ) -> FoundryHomeSnapshot:
        state = self._store.get_state(project_id)
        self._store.transition_state(
            project_id=project_id,
            target_state=target_state,
            actor=actor,
            source=source,
            expected_version=state.version,
            reason=reason,
        )
        return self.get_foundry_home(project_id)

    def pause_project(
        self,
        *,
        project_id: str,
        actor: str = "user",
        reason: str = "Paused by user from Foundry Home",
    ) -> FoundryHomeSnapshot:
        return self.transition_project(
            project_id=project_id,
            target_state=ProjectLifecycleState.PAUSED,
            actor=actor,
            source=EventSource.UI,
            reason=reason,
        )

    def record_work_item(
        self,
        *,
        project_id: str,
        work_id: str,
        title: str,
        work_type: str = "build",
        status: WorkItemStatus = WorkItemStatus.QUEUED,
        progress_pct: float | None = None,
        supports_pause: bool = True,
        supports_cancel: bool = True,
        blocker_reason: str | None = None,
        resolution_hint: str | None = None,
        blocker_category: BlockerCategory = BlockerCategory.DEPENDENCY,
        actor: str = "system",
        source: EventSource = EventSource.WORKFLOW,
    ) -> FoundryHomeSnapshot:
        # Validate via model before writing event (enforces blocked reason + resolution hint)
        validated = WorkItemSummary(
            work_id=work_id,
            title=title,
            work_type=work_type,
            status=status,
            progress_pct=progress_pct,
            supports_pause=supports_pause,
            supports_cancel=supports_cancel,
            blocker_reason=blocker_reason,
            resolution_hint=resolution_hint,
        )
        self._append_foundry_op(
            project_id=project_id,
            op="work_upsert",
            data={
                "work_id": validated.work_id,
                "title": validated.title,
                "work_type": validated.work_type,
                "status": validated.status.value,
                "progress_pct": validated.progress_pct,
                "supports_pause": validated.supports_pause,
                "supports_cancel": validated.supports_cancel,
                "blocker_reason": validated.blocker_reason,
                "resolution_hint": validated.resolution_hint,
                "blocker_category": blocker_category.value,
            },
            actor=actor,
            source=source,
        )
        return self.get_foundry_home(project_id)

    def _find_work_item(self, project_id: str, work_id: str) -> WorkItemSummary:
        snap = self.get_foundry_home(project_id)
        for item in snap.all_work:
            if item.work_id == work_id:
                return item
        raise KeyError(f"Work item '{work_id}' not found in project '{project_id}'.")

    def pause_work(
        self,
        *,
        project_id: str,
        work_id: str,
        actor: str = "user",
        reason: str = "Paused by user",
    ) -> FoundryHomeSnapshot:
        item = self._find_work_item(project_id, work_id)
        if not item.can_pause:
            raise WorkControlError(
                f"Work item '{work_id}' (status={item.status.value}, supports_pause={item.supports_pause}) cannot be paused."
            )
        self._append_foundry_op(
            project_id=project_id,
            op="work_upsert",
            data={
                "work_id": item.work_id,
                "title": item.title,
                "work_type": item.work_type,
                "status": WorkItemStatus.PAUSED.value,
                "progress_pct": item.progress_pct,
                "supports_pause": item.supports_pause,
                "supports_cancel": item.supports_cancel,
                "pause_reason": reason,
            },
            actor=actor,
            source=EventSource.UI,
        )
        return self.get_foundry_home(project_id)

    def resume_work(
        self,
        *,
        project_id: str,
        work_id: str,
        actor: str = "user",
        reason: str = "Resumed by user",
    ) -> FoundryHomeSnapshot:
        item = self._find_work_item(project_id, work_id)
        if not item.can_resume:
            raise WorkControlError(
                f"Work item '{work_id}' (status={item.status.value}) cannot be resumed."
            )
        self._append_foundry_op(
            project_id=project_id,
            op="work_upsert",
            data={
                "work_id": item.work_id,
                "title": item.title,
                "work_type": item.work_type,
                "status": WorkItemStatus.RUNNING.value,
                "progress_pct": item.progress_pct,
                "supports_pause": item.supports_pause,
                "supports_cancel": item.supports_cancel,
                "resume_reason": reason,
            },
            actor=actor,
            source=EventSource.UI,
        )
        return self.get_foundry_home(project_id)

    def cancel_work(
        self,
        *,
        project_id: str,
        work_id: str,
        actor: str = "user",
        reason: str = "Cancelled by user",
    ) -> FoundryHomeSnapshot:
        item = self._find_work_item(project_id, work_id)
        if not item.can_cancel:
            raise WorkControlError(
                f"Work item '{work_id}' (status={item.status.value}, supports_cancel={item.supports_cancel}) cannot be cancelled."
            )
        self._append_foundry_op(
            project_id=project_id,
            op="work_upsert",
            data={
                "work_id": item.work_id,
                "title": item.title,
                "work_type": item.work_type,
                "status": WorkItemStatus.CANCELLED.value,
                "progress_pct": item.progress_pct,
                "supports_pause": item.supports_pause,
                "supports_cancel": item.supports_cancel,
                "cancel_reason": reason,
            },
            actor=actor,
            source=EventSource.UI,
        )
        return self.get_foundry_home(project_id)

    def record_blocker(
        self,
        *,
        project_id: str,
        blocker_id: str,
        title: str,
        reason: str,
        resolution_steps: list[str],
        category: BlockerCategory = BlockerCategory.DEPENDENCY,
        severity: str = "high",
        related_work_id: str | None = None,
        resolved: bool = False,
        actor: str = "system",
    ) -> FoundryHomeSnapshot:
        validated = BlockerItem(
            blocker_id=blocker_id,
            title=title,
            category=category,
            severity=severity,
            reason=reason,
            resolution_steps=resolution_steps,
            related_work_id=related_work_id,
            resolved=resolved,
        )
        self._append_foundry_op(
            project_id=project_id,
            op="blocker_upsert",
            data=validated.model_dump(mode="json"),
            actor=actor,
            source=EventSource.SYSTEM,
        )
        return self.get_foundry_home(project_id)

    def record_approval(
        self,
        *,
        project_id: str,
        approval_id: str,
        title: str,
        approval_type: str = "architecture",
        reason: str = "",
        related_work_id: str | None = None,
        requested_by: str = "system",
    ) -> FoundryHomeSnapshot:
        self._append_foundry_op(
            project_id=project_id,
            op="approval_upsert",
            data={
                "approval_id": approval_id,
                "title": title,
                "approval_type": approval_type,
                "status": ApprovalStatus.PENDING.value,
                "requested_by": requested_by,
                "reason": reason,
                "related_work_id": related_work_id,
            },
            actor=requested_by,
            source=EventSource.WORKFLOW,
        )
        return self.get_foundry_home(project_id)

    def resolve_approval(
        self,
        *,
        project_id: str,
        approval_id: str,
        approved: bool,
        approver: str = "user",
        reason: str = "",
    ) -> FoundryHomeSnapshot:
        snap = self.get_foundry_home(project_id)
        target = next((a for a in snap.pending_approvals if a.approval_id == approval_id), None)
        if target is None:
            raise KeyError(f"Pending approval '{approval_id}' not found in project '{project_id}'.")
        new_status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
        self._append_foundry_op(
            project_id=project_id,
            op="approval_upsert",
            data={
                "approval_id": target.approval_id,
                "title": target.title,
                "approval_type": target.approval_type,
                "status": new_status.value,
                "requested_by": target.requested_by,
                "reason": reason or target.reason,
                "related_work_id": target.related_work_id,
                "decided_by": approver,
            },
            actor=approver,
            source=EventSource.UI,
        )
        return self.get_foundry_home(project_id)

    def record_verified_milestone(
        self,
        *,
        project_id: str,
        milestone_id: str,
        label: str,
        evidence_ref: str,
        gate_summary: str = "",
        actor: str = "verifier",
    ) -> FoundryHomeSnapshot:
        validated = VerifiedMilestone(
            milestone_id=milestone_id,
            label=label,
            evidence_ref=evidence_ref,
            gate_summary=gate_summary,
        )
        self._append_foundry_op(
            project_id=project_id,
            op="milestone_verified",
            data={
                "milestone_id": validated.milestone_id,
                "label": validated.label,
                "evidence_ref": validated.evidence_ref,
                "gate_summary": validated.gate_summary,
            },
            actor=actor,
            source=EventSource.WORKFLOW,
        )
        return self.get_foundry_home(project_id)

    def record_requirements(
        self,
        *,
        project_id: str,
        requirements: list[RequirementSummary],
        actor: str = "system",
    ) -> FoundryHomeSnapshot:
        self._append_foundry_op(
            project_id=project_id,
            op="requirements_upsert",
            data={"requirements": [r.model_dump(mode="json") for r in requirements]},
            actor=actor,
            source=EventSource.SYSTEM,
        )
        return self.get_foundry_home(project_id)

    def record_budget_usage(
        self,
        *,
        project_id: str,
        cost_spent_usd: float | None = None,
        cost_budget_usd: float | None = None,
        elapsed_seconds: float | None = None,
        time_budget_seconds: float | None = None,
        actor: str = "system",
        source: EventSource = EventSource.SYSTEM,
    ) -> FoundryHomeSnapshot:
        updates: dict[str, Any] = {}
        if cost_spent_usd is not None:
            updates["cost_spent_usd"] = cost_spent_usd
        if cost_budget_usd is not None:
            updates["cost_budget_usd"] = cost_budget_usd
        if elapsed_seconds is not None:
            updates["elapsed_seconds"] = elapsed_seconds
        if time_budget_seconds is not None:
            updates["time_budget_seconds"] = time_budget_seconds
        self._append_foundry_op(
            project_id=project_id,
            op="budget_update",
            data=updates,
            actor=actor,
            source=source,
        )
        return self.get_foundry_home(project_id)

    def record_failure(
        self,
        *,
        project_id: str,
        failure_id: str,
        summary: str,
        error_detail: str = "",
        work_id: str | None = None,
        recovery_state: RecoveryState = RecoveryState.UNRECOVERED,
        recovery_action_hint: str = "Inspect failure logs and retry or adjust scope.",
        actor: str = "worker",
    ) -> FoundryHomeSnapshot:
        self._append_foundry_op(
            project_id=project_id,
            op="failure_recorded",
            data={
                "failure_id": failure_id,
                "work_id": work_id,
                "summary": summary,
                "error_detail": error_detail,
                "recovery_state": recovery_state.value,
                "recovery_action_hint": recovery_action_hint,
            },
            actor=actor,
            source=EventSource.WORKFLOW,
        )
        return self.get_foundry_home(project_id)

    def update_failure_recovery(
        self,
        *,
        project_id: str,
        failure_id: str,
        recovery_state: RecoveryState,
        recovery_action_hint: str | None = None,
        actor: str = "system",
    ) -> FoundryHomeSnapshot:
        payload: dict[str, Any] = {
            "failure_id": failure_id,
            "recovery_state": recovery_state.value,
        }
        if recovery_action_hint is not None:
            payload["recovery_action_hint"] = recovery_action_hint
        self._append_foundry_op(
            project_id=project_id,
            op="failure_recovery_updated",
            data=payload,
            actor=actor,
            source=EventSource.WORKFLOW,
        )
        return self.get_foundry_home(project_id)

    def get_foundry_home(self, project_id: str) -> FoundryHomeSnapshot:
        state = self._store.get_state(project_id)
        events = self._store.get_events(project_id)
        return project_foundry_home(state, events)

    def get_events(self, project_id: str) -> list[ProjectEvent]:
        return self._store.get_events(project_id)

    def list_foundry_homes(self) -> list[FoundryHomeSnapshot]:
        project_ids = sorted(self._store._states.keys())
        return [self.get_foundry_home(pid) for pid in project_ids]


__all__ = [
    "ApprovalItem",
    "BlockerCategory",
    "BlockerItem",
    "BudgetSnapshot",
    "ControlAction",
    "FailureRecoveryItem",
    "FoundryCommandCenter",
    "FoundryHomeSnapshot",
    "InvalidProjectTransitionError",
    "ProjectNotFoundError",
    "RecommendedAction",
    "RecoveryState",
    "RequirementSummary",
    "TERMINAL_WORK_STATUSES",
    "VerifiedMilestone",
    "WorkControlError",
    "WorkItemStatus",
    "WorkItemSummary",
    "project_foundry_home",
]
