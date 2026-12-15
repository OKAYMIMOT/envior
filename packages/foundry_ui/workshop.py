"""UI-10 — Workshop Engine & Server-Rendered View.

Coordinates implementation work inside a project workspace:
- Requirement/task plan with deterministic dependency ordering
- Agent assignments & truthful active-run invariants (never fakes active agents)
- Affected files/modules and explicit code diff availability
- Build & test run controls (NOT_RUN is never collapsed into PASS)
- Execution status, blockers, and legal start/pause/resume/cancel/rerun controls
- Mode-aware progressive disclosure (Guided / Builder / Expert)
- Cost/budget telemetry and human approval queue
"""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime
from html import escape
from typing import Any
from uuid import uuid4

from packages.common_models.workshop import (
    AgentAssignment,
    ApprovalDecision,
    ApprovalDecisionRequest,
    BuildTestRunRecord,
    BuildTestRunStatus,
    CreateWorkshopTaskRequest,
    TaskControlRequest,
    TriggerBuildTestRequest,
    WorkshopApprovalItem,
    WorkshopBlocker,
    WorkshopBudgetSummary,
    WorkshopControlAction,
    WorkshopDependencyEdge,
    WorkshopExperienceMode,
    WorkshopTask,
    WorkshopTaskStatus,
    WorkshopWorkspace,
)

# L3-verified ENVIOR capabilities reused by UI-10 (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized execution blueprint backing Workshop build/test sandboxes",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 contracts for Workshop tasks, diffs, approvals, and runs",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem serving /api/v1/ux/workshop",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification delivery blueprint for Workshop approval queue & failure alerts",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent assignment, role description, and handoff schemas in Workshop",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Affected-module and capability retrieval metadata for Workshop tasks",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Mode-aware progressive disclosure gating for Guided/Builder/Expert views",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Cost/budget limit, spend tracking, and per-task cost attribution",
    },
}

_ALLOWED_CONTROLS_BY_STATUS: dict[WorkshopTaskStatus, list[WorkshopControlAction]] = {
    WorkshopTaskStatus.QUEUED: [WorkshopControlAction.START, WorkshopControlAction.CANCEL],
    WorkshopTaskStatus.RUNNING: [WorkshopControlAction.PAUSE, WorkshopControlAction.CANCEL],
    WorkshopTaskStatus.WAITING_FOR_APPROVAL: [WorkshopControlAction.CANCEL],
    WorkshopTaskStatus.PAUSED: [WorkshopControlAction.RESUME, WorkshopControlAction.CANCEL],
    WorkshopTaskStatus.FAILED: [WorkshopControlAction.RERUN],
    WorkshopTaskStatus.CANCELLED: [WorkshopControlAction.RERUN],
    WorkshopTaskStatus.COMPLETED: [WorkshopControlAction.RERUN],
}

_STATUS_BADGE_TONE: dict[WorkshopTaskStatus, tuple[str, str]] = {
    WorkshopTaskStatus.QUEUED: ("Queued", "#06b6d4"),
    WorkshopTaskStatus.RUNNING: ("Running", "#10b981"),
    WorkshopTaskStatus.WAITING_FOR_APPROVAL: ("Waiting for Approval", "#d97706"),
    WorkshopTaskStatus.PAUSED: ("Paused", "#d97706"),
    WorkshopTaskStatus.FAILED: ("Failed", "#f43f5e"),
    WorkshopTaskStatus.CANCELLED: ("Cancelled", "#6b7280"),
    WorkshopTaskStatus.COMPLETED: ("Completed", "#10b981"),
}


class WorkshopError(Exception):
    """Base error for Workshop operations."""


class WorkshopNotFoundError(WorkshopError):
    """Raised when a project, task, or approval item does not exist."""


class WorkshopValidationError(WorkshopError):
    """Raised on illegal state transitions, unmet dependencies, or cycles."""


class WorkshopEngine:
    """In-memory canonical Workshop state engine per project."""

    def __init__(self) -> None:
        self._workspaces: dict[str, WorkshopWorkspace] = {}

    def _ensure_workspace(
        self,
        project_id: str,
        project_name: str | None = None,
    ) -> WorkshopWorkspace:
        ws = self._workspaces.get(project_id)
        if ws is None:
            ws = WorkshopWorkspace(
                project_id=project_id,
                project_name=project_name or f"Project {project_id}",
                simulated=False,
            )
            self._workspaces[project_id] = ws
        elif project_name:
            ws.project_name = project_name
        return ws

    def _recompute(self, ws: WorkshopWorkspace) -> WorkshopWorkspace:
        task_map = {t.task_id: t for t in ws.tasks}
        order = self._compute_dependency_order(ws.tasks)
        ws.dependency_order = order

        edges: list[WorkshopDependencyEdge] = []
        active_agents = 0
        total_spent = 0.0

        for task in ws.tasks:
            # Truthful active agent invariant: never active unless backend run is running.
            if task.agent is not None:
                is_active = (
                    task.status == WorkshopTaskStatus.RUNNING
                    and bool(task.backend_run_id)
                )
                task.agent.backend_run_id = task.backend_run_id if is_active else None
                task.agent.is_backend_active = is_active
                if is_active:
                    active_agents += 1

            unmet: list[str] = []
            for dep_id in task.depends_on:
                dep_task = task_map.get(dep_id)
                satisfied = (
                    dep_task is not None
                    and dep_task.status == WorkshopTaskStatus.COMPLETED
                )
                edges.append(
                    WorkshopDependencyEdge(
                        source_task_id=dep_id,
                        target_task_id=task.task_id,
                        satisfied=satisfied,
                    )
                )
                if not satisfied:
                    unmet.append(dep_id)

            controls = list(_ALLOWED_CONTROLS_BY_STATUS.get(task.status, []))
            if unmet and WorkshopControlAction.START in controls:
                controls.remove(WorkshopControlAction.START)
            task.supported_controls = controls
            total_spent += task.actual_cost_usd

        ws.dependency_edges = edges
        ws.active_agent_count = active_agents
        ws.budget.spent_usd = round(total_spent, 4)
        ws.budget.remaining_usd = round(
            max(0.0, ws.budget.budget_limit_usd - ws.budget.spent_usd), 4
        )
        ws.budget.over_budget = ws.budget.spent_usd > ws.budget.budget_limit_usd
        ws.updated_at = datetime.now(UTC).isoformat()
        return ws

    @staticmethod
    def _compute_dependency_order(tasks: list[WorkshopTask]) -> list[str]:
        task_ids = [t.task_id for t in tasks]
        task_set = set(task_ids)
        in_degree: dict[str, int] = {tid: 0 for tid in task_ids}
        dependents: dict[str, list[str]] = {tid: [] for tid in task_ids}

        for task in tasks:
            for dep_id in task.depends_on:
                if dep_id in task_set:
                    in_degree[task.task_id] += 1
                    dependents[dep_id].append(task.task_id)

        queue: deque[str] = deque(tid for tid in task_ids if in_degree[tid] == 0)
        order: list[str] = []
        while queue:
            current = queue.popleft()
            order.append(current)
            for nxt in dependents[current]:
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    queue.append(nxt)

        if len(order) != len(tasks):
            raise WorkshopValidationError(
                "Dependency cycle detected in Workshop task graph."
            )
        return order

    def _project_for_mode(
        self,
        ws: WorkshopWorkspace,
        mode: WorkshopExperienceMode,
    ) -> WorkshopWorkspace:
        projected = ws.model_copy(deep=True)
        projected.experience_mode = mode
        if mode == WorkshopExperienceMode.GUIDED:
            for task in projected.tasks:
                if task.agent is not None:
                    task.agent.tools = []
                    task.agent.model_name = "managed-default"
                for diff in task.affected_files:
                    diff.diff_preview = None
        return projected

    def get_workspace(
        self,
        project_id: str,
        mode: WorkshopExperienceMode = WorkshopExperienceMode.BUILDER,
        project_name: str | None = None,
    ) -> WorkshopWorkspace:
        ws = self._ensure_workspace(project_id, project_name=project_name)
        self._recompute(ws)
        return self._project_for_mode(ws, mode)

    def add_task(
        self,
        project_id: str,
        req: CreateWorkshopTaskRequest,
    ) -> WorkshopTask:
        ws = self._ensure_workspace(project_id)
        if any(t.task_id == req.task_id for t in ws.tasks):
            raise WorkshopValidationError(
                f"Task '{req.task_id}' already exists in project '{project_id}'."
            )
        if req.task_id in req.depends_on:
            raise WorkshopValidationError(
                f"Task '{req.task_id}' cannot depend on itself."
            )

        agent: AgentAssignment | None = None
        if req.agent_id:
            agent = AgentAssignment(
                agent_id=req.agent_id,
                role=req.agent_role,
                description=req.agent_description,
                model_name=req.model_name,
                tools=list(req.tools),
                backend_run_id=None,
                is_backend_active=False,
            )

        status = (
            WorkshopTaskStatus.WAITING_FOR_APPROVAL
            if req.requires_approval
            else WorkshopTaskStatus.QUEUED
        )
        blockers: list[WorkshopBlocker] = []
        if req.requires_approval:
            approval = WorkshopApprovalItem(
                approval_id=f"apr-{uuid4().hex[:8]}",
                task_id=req.task_id,
                title=f"Approve execution of {req.title}",
                risk_level=req.approval_risk_level,
                requested_by=req.agent_id or "workshop",
                status=ApprovalDecision.PENDING,
            )
            ws.approvals.append(approval)
            blockers.append(
                WorkshopBlocker(
                    blocker_id=f"blk-{approval.approval_id}",
                    task_id=req.task_id,
                    reason=f"Awaiting human approval ({approval.approval_id}).",
                    severity="approval_required",
                    resolution_hint="Review and approve or reject in the Workshop Approval Queue.",
                )
            )

        task = WorkshopTask(
            task_id=req.task_id,
            requirement_id=req.requirement_id,
            title=req.title,
            description=req.description,
            status=status,
            depends_on=list(req.depends_on),
            agent=agent,
            affected_files=list(req.affected_files),
            blockers=blockers,
            estimated_cost_usd=req.estimated_cost_usd,
        )

        ws.tasks.append(task)
        try:
            self._recompute(ws)
        except WorkshopValidationError:
            ws.tasks.pop()
            if req.requires_approval and ws.approvals:
                ws.approvals.pop()
            raise
        return task

    def _find_task(self, ws: WorkshopWorkspace, task_id: str) -> WorkshopTask:
        for task in ws.tasks:
            if task.task_id == task_id:
                return task
        raise WorkshopNotFoundError(
            f"Task '{task_id}' not found in project '{ws.project_id}'."
        )

    def control_task(
        self,
        project_id: str,
        task_id: str,
        req: TaskControlRequest,
    ) -> WorkshopTask:
        ws = self._ensure_workspace(project_id)
        self._recompute(ws)
        task = self._find_task(ws, task_id)

        if req.action not in task.supported_controls:
            raise WorkshopValidationError(
                f"Action '{req.action.value}' is not supported when task '{task_id}' is '{task.status.value}'."
            )

        if req.action == WorkshopControlAction.START:
            run_id = req.backend_run_id or f"run-{uuid4().hex[:8]}"
            task.backend_run_id = run_id
            if req.fail_reason:
                task.status = WorkshopTaskStatus.FAILED
                task.blockers.append(
                    WorkshopBlocker(
                        blocker_id=f"blk-{uuid4().hex[:8]}",
                        task_id=task.task_id,
                        reason=req.fail_reason,
                        severity="error",
                        resolution_hint="Inspect failure logs and rerun once resolved.",
                    )
                )
            elif req.complete_immediately:
                task.status = WorkshopTaskStatus.COMPLETED
            else:
                task.status = WorkshopTaskStatus.RUNNING
        elif req.action == WorkshopControlAction.PAUSE:
            task.status = WorkshopTaskStatus.PAUSED
        elif req.action == WorkshopControlAction.RESUME:
            task.backend_run_id = req.backend_run_id or task.backend_run_id or f"run-{uuid4().hex[:8]}"
            task.status = WorkshopTaskStatus.RUNNING
        elif req.action == WorkshopControlAction.CANCEL:
            task.status = WorkshopTaskStatus.CANCELLED
            task.backend_run_id = None
        elif req.action == WorkshopControlAction.RERUN:
            task.status = WorkshopTaskStatus.QUEUED
            task.backend_run_id = None
            task.blockers = [b for b in task.blockers if b.severity != "error"]

        if req.actual_cost_usd is not None:
            task.actual_cost_usd = round(task.actual_cost_usd + req.actual_cost_usd, 4)
        if req.tokens_used > 0:
            ws.budget.token_count += req.tokens_used

        task.updated_at = datetime.now(UTC).isoformat()
        self._recompute(ws)
        return task

    def decide_approval(
        self,
        project_id: str,
        approval_id: str,
        req: ApprovalDecisionRequest,
    ) -> WorkshopApprovalItem:
        ws = self._ensure_workspace(project_id)
        if req.decision == ApprovalDecision.PENDING:
            raise WorkshopValidationError(
                "Approval decision must be 'approved' or 'rejected'."
            )

        approval = next(
            (a for a in ws.approvals if a.approval_id == approval_id),
            None,
        )
        if approval is None:
            raise WorkshopNotFoundError(
                f"Approval '{approval_id}' not found in project '{project_id}'."
            )
        if approval.status != ApprovalDecision.PENDING:
            raise WorkshopValidationError(
                f"Approval '{approval_id}' is already '{approval.status.value}'."
            )

        approval.status = req.decision
        approval.decided_by = req.actor
        approval.rationale = req.rationale
        approval.decided_at = datetime.now(UTC).isoformat()

        task = self._find_task(ws, approval.task_id)
        task.blockers = [
            b for b in task.blockers if b.blocker_id != f"blk-{approval.approval_id}"
        ]
        if req.decision == ApprovalDecision.APPROVED:
            if task.status == WorkshopTaskStatus.WAITING_FOR_APPROVAL:
                task.status = WorkshopTaskStatus.QUEUED
        else:
            task.status = WorkshopTaskStatus.FAILED
            task.blockers.append(
                WorkshopBlocker(
                    blocker_id=f"blk-rej-{approval.approval_id}",
                    task_id=task.task_id,
                    reason=f"Approval rejected by {req.actor}: {req.rationale or 'No rationale provided.'}",
                    severity="rejected",
                    resolution_hint="Revise task scope or re-submit for approval.",
                )
            )
        task.updated_at = datetime.now(UTC).isoformat()
        self._recompute(ws)
        return approval

    def trigger_build_test_run(
        self,
        project_id: str,
        req: TriggerBuildTestRequest,
    ) -> BuildTestRunRecord:
        ws = self._ensure_workspace(project_id)
        now = datetime.now(UTC).isoformat()
        finished_at = (
            now
            if req.status
            in {
                BuildTestRunStatus.PASS,
                BuildTestRunStatus.FAIL,
                BuildTestRunStatus.CANCELLED,
            }
            else None
        )
        record = BuildTestRunRecord(
            run_id=f"{req.kind.value}-{uuid4().hex[:8]}",
            kind=req.kind,
            status=req.status,
            command=req.command,
            exit_code=req.exit_code,
            started_at=now,
            finished_at=finished_at,
            summary=req.summary,
        )
        ws.build_test_runs.insert(0, record)
        self._recompute(ws)
        return record

    def get_task_diff(self, project_id: str, task_id: str) -> dict[str, Any]:
        ws = self._ensure_workspace(project_id)
        task = self._find_task(ws, task_id)
        files = [f.model_dump(mode="json") for f in task.affected_files]
        return {
            "project_id": project_id,
            "task_id": task_id,
            "file_count": len(files),
            "diff_available": any(f.diff_supported for f in task.affected_files),
            "files": files,
        }

    def update_budget(
        self,
        project_id: str,
        budget_limit_usd: float,
    ) -> WorkshopBudgetSummary:
        ws = self._ensure_workspace(project_id)
        ws.budget.budget_limit_usd = round(budget_limit_usd, 4)
        self._recompute(ws)
        return ws.budget


def render_workshop_html(workspace: WorkshopWorkspace) -> str:
    """Render accessible, dark-first ENVIOR Workshop HTML for Google Stitch Canvas."""
    task_cards: list[str] = []
    for task in workspace.tasks:
        label, color = _STATUS_BADGE_TONE[task.status]
        agent_txt = (
            f"{escape(task.agent.role)} ({escape(task.agent.model_name)}) — "
            f"{'ACTIVE' if task.agent.is_backend_active else 'IDLE'}"
            if task.agent
            else "Unassigned"
        )
        deps_txt = ", ".join(escape(d) for d in task.depends_on) or "None"
        controls_txt = ", ".join(c.value for c in task.supported_controls) or "None"
        files_txt = ", ".join(escape(f.path) for f in task.affected_files) or "No files linked"
        task_cards.append(
            f"""
            <article class="card task-card" data-status="{escape(task.status.value)}">
              <div class="row-between">
                <h3>{escape(task.title)}</h3>
                <span class="pill" style="border-color:{color};color:{color};">{escape(label)}</span>
              </div>
              <p class="muted mono">{escape(task.task_id)} · {escape(task.requirement_id)}</p>
              <p>{escape(task.description or 'Implementation task')}</p>
              <dl class="meta-grid">
                <div><dt>Agent</dt><dd>{agent_txt}</dd></div>
                <div><dt>Dependencies</dt><dd class="mono">{deps_txt}</dd></div>
                <div><dt>Files</dt><dd class="mono">{files_txt}</dd></div>
                <div><dt>Controls</dt><dd class="mono">{escape(controls_txt)}</dd></div>
              </dl>
            </article>
            """
        )

    tasks_html = "".join(task_cards) or (
        '<p class="muted">No tasks scheduled in this Workshop yet.</p>'
    )

    approval_rows = "".join(
        f"""
        <li class="list-row">
          <span><strong>{escape(a.title)}</strong> <span class="mono muted">({escape(a.approval_id)})</span></span>
          <span class="pill">{escape(a.status.value.upper())}</span>
        </li>
        """
        for a in workspace.approvals
    ) or '<li class="muted">No pending approvals.</li>'

    run_rows = "".join(
        f"""
        <li class="list-row">
          <span class="mono">{escape(r.kind.value.upper())}: {escape(r.command)}</span>
          <span class="pill">{escape(r.status.value.upper())}</span>
        </li>
        """
        for r in workspace.build_test_runs
    ) or '<li class="muted">NOT_RUN — No build or test runs recorded yet.</li>'

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR Workshop — {escape(workspace.project_name)}</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      padding: 24px;
    }}
    .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }}
    .muted {{ color: var(--text-secondary); }}
    .shell {{ max-width: 1280px; margin: 0 auto; display: grid; gap: 16px; }}
    header {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; }}
    .card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }}
    .row-between {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; }}
    .pill {{
      display: inline-block;
      padding: 2px 10px;
      border-radius: 999px;
      border: 1px solid var(--border-subtle);
      background: var(--bg-elevated);
      font-size: 12px;
      font-weight: 600;
    }}
    .meta-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin: 12px 0 0; }}
    dt {{ font-size: 11px; color: var(--text-muted); text-transform: uppercase; }}
    dd {{ margin: 2px 0 0; font-size: 13px; }}
    ul {{ list-style: none; padding: 0; margin: 0; display: grid; gap: 8px; }}
    .list-row {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 10px 12px;
      border-radius: 8px;
      background: var(--bg-elevated);
    }}
  </style>
</head>
<body>
  <main class="shell" aria-label="ENVIOR Workshop">
    <header>
      <div>
        <h1>Workshop · {escape(workspace.project_name)}</h1>
        <p class="muted mono">project={escape(workspace.project_id)} · mode={escape(workspace.experience_mode.value)} · active_agents={workspace.active_agent_count}</p>
      </div>
      <div class="mono">
        Budget: ${workspace.budget.spent_usd:.2f} / ${workspace.budget.budget_limit_usd:.2f} {escape(workspace.budget.currency)}
        {' · OVER BUDGET' if workspace.budget.over_budget else ''}
      </div>
    </header>

    <section aria-label="Dependency-Ordered Task Board">
      <h2>Dependency-Ordered Task Board</h2>
      <div class="grid">{tasks_html}</div>
    </section>

    <section class="grid" aria-label="Approvals and Build Runs">
      <div class="card">
        <h2>Human Approval Queue</h2>
        <ul>{approval_rows}</ul>
      </div>
      <div class="card">
        <h2>Build &amp; Test Runs</h2>
        <ul>{run_rows}</ul>
      </div>
    </section>
  </main>
</body>
</html>
"""
