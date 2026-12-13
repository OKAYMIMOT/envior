"""Investigation Workspace backend models and service (PR 19.5)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class DecisionStatus(str, Enum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    DEFERRED = "deferred"


class ControlAction(str, Enum):
    PAUSE = "pause"
    RESUME = "resume"
    CANCEL = "cancel"
    ESCALATE = "escalate"
    RESET = "reset"


class ResearchPlan(BaseModel):
    plan_id: str
    title: str
    objective: str
    problem_id: Optional[str] = None
    milestones: list[str] = Field(default_factory=list)
    uncertainty_notes: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SpecialistTask(BaseModel):
    task_id: str
    plan_id: str
    title: str
    specialist_role: str
    status: TaskStatus = TaskStatus.PENDING
    assigned_to: Optional[str] = None
    dependencies: list[str] = Field(default_factory=list)
    uncertainty_notes: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class JobActivity(BaseModel):
    job_id: str
    task_id: str
    job_type: str
    status: JobStatus = JobStatus.QUEUED
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    log_summary: str = ""
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None


class InvestigationOutput(BaseModel):
    output_id: str
    task_id: str
    summary: str
    artifact_uri: Optional[str] = None
    evidence_refs: list[str] = Field(default_factory=list)
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    is_verified: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class InvestigationDecision(BaseModel):
    decision_id: str
    plan_id: str
    title: str
    rationale: str = ""
    status: DecisionStatus = DecisionStatus.PROPOSED
    evidence_refs: list[str] = Field(default_factory=list)
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None


class WorkspaceControlEvent(BaseModel):
    event_id: str
    plan_id: str
    action: ControlAction
    actor: str
    reason: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class InvestigationWorkspaceSnapshot(BaseModel):
    plan: ResearchPlan
    tasks: list[SpecialistTask] = Field(default_factory=list)
    jobs: list[JobActivity] = Field(default_factory=list)
    outputs: list[InvestigationOutput] = Field(default_factory=list)
    decisions: list[InvestigationDecision] = Field(default_factory=list)
    controls: list[WorkspaceControlEvent] = Field(default_factory=list)


class InvestigationWorkspaceService:
    """In-memory service for managing investigation plans, tasks, jobs, outputs, decisions, and controls."""

    def __init__(self) -> None:
        self._plans: dict[str, ResearchPlan] = {}
        self._tasks: dict[str, SpecialistTask] = {}
        self._jobs: dict[str, JobActivity] = {}
        self._outputs: dict[str, InvestigationOutput] = {}
        self._decisions: dict[str, InvestigationDecision] = {}
        self._controls: list[WorkspaceControlEvent] = []

    def create_plan(self, plan: ResearchPlan) -> ResearchPlan:
        self._plans[plan.plan_id] = plan
        return plan

    def get_plan(self, plan_id: str) -> Optional[ResearchPlan]:
        return self._plans.get(plan_id)

    def list_plans(self) -> list[ResearchPlan]:
        return list(self._plans.values())

    def add_task(self, task: SpecialistTask) -> SpecialistTask:
        self._require_plan(task.plan_id)
        self._tasks[task.task_id] = task
        return task

    def update_task_status(self, task_id: str, status: TaskStatus) -> SpecialistTask:
        task = self._require_task(task_id)
        task.status = status
        task.updated_at = datetime.now(timezone.utc)
        return task

    def record_job(self, job: JobActivity) -> JobActivity:
        self._require_task(job.task_id)
        self._jobs[job.job_id] = job
        return job

    def update_job_status(
        self,
        job_id: str,
        status: JobStatus,
        progress: Optional[float] = None,
        log_summary: Optional[str] = None,
    ) -> JobActivity:
        job = self._require_job(job_id)
        job.status = status
        if progress is not None:
            job.progress = progress
        if log_summary is not None:
            job.log_summary = log_summary
        now = datetime.now(timezone.utc)
        if status == JobStatus.RUNNING and job.started_at is None:
            job.started_at = now
        if status in (JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED):
            job.finished_at = now
        return job

    def add_output(self, output: InvestigationOutput) -> InvestigationOutput:
        self._require_task(output.task_id)
        if output.is_verified and not output.evidence_refs:
            raise ValueError("Verified investigation outputs must include at least one evidence_ref.")
        self._outputs[output.output_id] = output
        return output

    def record_decision(self, decision: InvestigationDecision) -> InvestigationDecision:
        self._require_plan(decision.plan_id)
        self._decisions[decision.decision_id] = decision
        return decision

    def resolve_decision(
        self,
        decision_id: str,
        status: DecisionStatus,
        decided_by: str,
    ) -> InvestigationDecision:
        decision = self._require_decision(decision_id)
        decision.status = status
        decision.decided_by = decided_by
        decision.decided_at = datetime.now(timezone.utc)
        return decision

    def apply_control(self, event: WorkspaceControlEvent) -> WorkspaceControlEvent:
        self._require_plan(event.plan_id)
        self._controls.append(event)
        if event.action == ControlAction.CANCEL:
            task_ids = {t.task_id for t in self._tasks.values() if t.plan_id == event.plan_id}
            for task in self._tasks.values():
                if task.task_id in task_ids and task.status in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED):
                    task.status = TaskStatus.CANCELLED
                    task.updated_at = datetime.now(timezone.utc)
            for job in self._jobs.values():
                if job.task_id in task_ids and job.status in (JobStatus.QUEUED, JobStatus.RUNNING):
                    job.status = JobStatus.CANCELLED
                    job.finished_at = datetime.now(timezone.utc)
        return event

    def get_workspace_snapshot(self, plan_id: str) -> InvestigationWorkspaceSnapshot:
        plan = self._require_plan(plan_id)
        tasks = [t for t in self._tasks.values() if t.plan_id == plan_id]
        task_ids = {t.task_id for t in tasks}
        jobs = [j for j in self._jobs.values() if j.task_id in task_ids]
        outputs = [o for o in self._outputs.values() if o.task_id in task_ids]
        decisions = [d for d in self._decisions.values() if d.plan_id == plan_id]
        controls = [c for c in self._controls if c.plan_id == plan_id]
        return InvestigationWorkspaceSnapshot(
            plan=plan,
            tasks=tasks,
            jobs=jobs,
            outputs=outputs,
            decisions=decisions,
            controls=controls,
        )

    def _require_plan(self, plan_id: str) -> ResearchPlan:
        plan = self._plans.get(plan_id)
        if plan is None:
            raise KeyError(f"ResearchPlan '{plan_id}' not found.")
        return plan

    def _require_task(self, task_id: str) -> SpecialistTask:
        task = self._tasks.get(task_id)
        if task is None:
            raise KeyError(f"SpecialistTask '{task_id}' not found.")
        return task

    def _require_job(self, job_id: str) -> JobActivity:
        job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(f"JobActivity '{job_id}' not found.")
        return job

    def _require_decision(self, decision_id: str) -> InvestigationDecision:
        decision = self._decisions.get(decision_id)
        if decision is None:
            raise KeyError(f"InvestigationDecision '{decision_id}' not found.")
        return decision
