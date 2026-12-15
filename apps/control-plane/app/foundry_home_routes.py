"""Foundry Home and Project Command Center API & UI routes (P6-03)."""

from __future__ import annotations

from typing import Annotated, Any

from app.auth import require_permission
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from packages.common_models.foundry_home import (
    BlockerCategory,
    FoundryCommandCenter,
    InvalidProjectTransitionError,
    ProjectNotFoundError,
    RecoveryState,
    RequirementSummary,
    WorkControlError,
    WorkItemStatus,
)
from packages.common_models.project_state import (
    ProjectAlreadyExistsError,
    ProjectLifecycleState,
)
from packages.common_models.rbac import Permission, Role

router = APIRouter(tags=["foundry-home"])

_command_center = FoundryCommandCenter()

ReadRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_READ))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]
DeployRole = Annotated[Role, Depends(require_permission(Permission.ENV_DEPLOY))]


def get_foundry_command_center() -> FoundryCommandCenter:
    return _command_center


def reset_foundry_command_center() -> FoundryCommandCenter:
    global _command_center
    _command_center = FoundryCommandCenter()
    return _command_center


class FoundryProjectCreateRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    actor: str = Field(default="user", min_length=1, max_length=128)
    initial_state: ProjectLifecycleState = ProjectLifecycleState.DRAFT
    cost_budget_usd: float = Field(default=0.0, ge=0.0)
    time_budget_seconds: float = Field(default=0.0, ge=0.0)


class WorkItemUpsertRequest(BaseModel):
    work_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=255)
    work_type: str = Field(default="build", min_length=1, max_length=64)
    status: WorkItemStatus = WorkItemStatus.QUEUED
    progress_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    supports_pause: bool = True
    supports_cancel: bool = True
    blocker_reason: str | None = None
    resolution_hint: str | None = None
    blocker_category: BlockerCategory = BlockerCategory.DEPENDENCY
    actor: str = Field(default="worker", min_length=1, max_length=128)


class ControlReasonRequest(BaseModel):
    actor: str = Field(default="user", min_length=1, max_length=128)
    reason: str = Field(default="", max_length=512)


class ProjectTransitionRequest(BaseModel):
    target_state: ProjectLifecycleState
    actor: str = Field(default="user", min_length=1, max_length=128)
    reason: str = Field(default="", max_length=512)


class ApprovalCreateRequest(BaseModel):
    approval_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=255)
    approval_type: str = Field(default="architecture", max_length=64)
    reason: str = Field(default="", max_length=512)
    related_work_id: str | None = None
    requested_by: str = Field(default="system", min_length=1, max_length=128)


class ApprovalResolveRequest(BaseModel):
    approved: bool
    approver: str = Field(default="user", min_length=1, max_length=128)
    reason: str = Field(default="", max_length=512)


class MilestoneRecordRequest(BaseModel):
    milestone_id: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=255)
    evidence_ref: str = Field(min_length=1, max_length=512)
    gate_summary: str = Field(default="", max_length=512)
    actor: str = Field(default="verifier", min_length=1, max_length=128)


class RequirementsRecordRequest(BaseModel):
    requirements: list[RequirementSummary]
    actor: str = Field(default="system", min_length=1, max_length=128)


class BudgetUpdateRequest(BaseModel):
    cost_spent_usd: float | None = Field(default=None, ge=0.0)
    cost_budget_usd: float | None = Field(default=None, ge=0.0)
    elapsed_seconds: float | None = Field(default=None, ge=0.0)
    time_budget_seconds: float | None = Field(default=None, ge=0.0)
    actor: str = Field(default="system", min_length=1, max_length=128)


class FailureRecordRequest(BaseModel):
    failure_id: str = Field(min_length=1, max_length=128)
    summary: str = Field(min_length=1, max_length=255)
    error_detail: str = Field(default="", max_length=2048)
    work_id: str | None = None
    recovery_state: RecoveryState = RecoveryState.UNRECOVERED
    recovery_action_hint: str = Field(
        default="Inspect failure logs and retry or adjust scope.", max_length=512
    )
    actor: str = Field(default="worker", min_length=1, max_length=128)


class FailureRecoveryUpdateRequest(BaseModel):
    recovery_state: RecoveryState
    recovery_action_hint: str | None = Field(default=None, max_length=512)
    actor: str = Field(default="user", min_length=1, max_length=128)


@router.get("/api/v1/foundry-home")
def list_foundry_homes(_role: ReadRole) -> dict[str, Any]:
    """List canonical event-driven Foundry Home snapshots for all projects."""
    snapshots = _command_center.list_foundry_homes()
    return {
        "count": len(snapshots),
        "canonical_event_driven": True,
        "has_simulated_progress": False,
        "projects": [s.model_dump(mode="json") for s in snapshots],
    }


@router.post("/api/v1/foundry-home/projects", status_code=status.HTTP_201_CREATED)
def create_foundry_project(
    payload: FoundryProjectCreateRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Create a canonical project in the Foundry Command Center."""
    try:
        snap = _command_center.create_project(
            project_id=payload.project_id,
            name=payload.name,
            actor=payload.actor,
            initial_state=payload.initial_state,
            cost_budget_usd=payload.cost_budget_usd,
            time_budget_seconds=payload.time_budget_seconds,
        )
        return snap.model_dump(mode="json")
    except ProjectAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/api/v1/foundry-home/projects/{project_id}")
def get_foundry_home(project_id: str, _role: ReadRole) -> dict[str, Any]:
    """Get the canonical event-driven Foundry Home snapshot for a project."""
    try:
        return _command_center.get_foundry_home(project_id).model_dump(mode="json")
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/api/v1/foundry-home/projects/{project_id}/events")
def get_foundry_project_events(project_id: str, _role: ReadRole) -> dict[str, Any]:
    """Return the canonical append-only event log driving this project's Foundry Home."""
    try:
        events = _command_center.get_events(project_id)
        return {
            "project_id": project_id,
            "count": len(events),
            "events": [e.model_dump(mode="json") for e in events],
        }
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/transition")
def transition_foundry_project(
    project_id: str,
    payload: ProjectTransitionRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Transition a project's canonical lifecycle state."""
    try:
        snap = _command_center.transition_project(
            project_id=project_id,
            target_state=payload.target_state,
            actor=payload.actor,
            reason=payload.reason,
        )
        return snap.model_dump(mode="json")
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidProjectTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/pause")
def pause_foundry_project(
    project_id: str,
    payload: ControlReasonRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Pause a project via canonical lifecycle transition."""
    try:
        snap = _command_center.pause_project(
            project_id=project_id,
            actor=payload.actor,
            reason=payload.reason or "Paused by user from Foundry Home",
        )
        return snap.model_dump(mode="json")
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidProjectTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/work")
def upsert_foundry_work(
    project_id: str,
    payload: WorkItemUpsertRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Record or update a work item via canonical project event."""
    try:
        snap = _command_center.record_work_item(
            project_id=project_id,
            work_id=payload.work_id,
            title=payload.title,
            work_type=payload.work_type,
            status=payload.status,
            progress_pct=payload.progress_pct,
            supports_pause=payload.supports_pause,
            supports_cancel=payload.supports_cancel,
            blocker_reason=payload.blocker_reason,
            resolution_hint=payload.resolution_hint,
            blocker_category=payload.blocker_category,
            actor=payload.actor,
        )
        return snap.model_dump(mode="json")
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/work/{work_id}/pause")
def pause_foundry_work(
    project_id: str,
    work_id: str,
    payload: ControlReasonRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Pause a running or queued work item where supported."""
    try:
        snap = _command_center.pause_work(
            project_id=project_id,
            work_id=work_id,
            actor=payload.actor,
            reason=payload.reason or "Paused by user",
        )
        return snap.model_dump(mode="json")
    except (ProjectNotFoundError, KeyError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WorkControlError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/work/{work_id}/resume")
def resume_foundry_work(
    project_id: str,
    work_id: str,
    payload: ControlReasonRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Resume a paused work item."""
    try:
        snap = _command_center.resume_work(
            project_id=project_id,
            work_id=work_id,
            actor=payload.actor,
            reason=payload.reason or "Resumed by user",
        )
        return snap.model_dump(mode="json")
    except (ProjectNotFoundError, KeyError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WorkControlError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/work/{work_id}/cancel")
def cancel_foundry_work(
    project_id: str,
    work_id: str,
    payload: ControlReasonRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Cancel a non-terminal work item where supported."""
    try:
        snap = _command_center.cancel_work(
            project_id=project_id,
            work_id=work_id,
            actor=payload.actor,
            reason=payload.reason or "Cancelled by user",
        )
        return snap.model_dump(mode="json")
    except (ProjectNotFoundError, KeyError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WorkControlError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/approvals")
def create_foundry_approval(
    project_id: str,
    payload: ApprovalCreateRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Record a pending approval gate on a project."""
    try:
        snap = _command_center.record_approval(
            project_id=project_id,
            approval_id=payload.approval_id,
            title=payload.title,
            approval_type=payload.approval_type,
            reason=payload.reason,
            related_work_id=payload.related_work_id,
            requested_by=payload.requested_by,
        )
        return snap.model_dump(mode="json")
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/approvals/{approval_id}/resolve")
def resolve_foundry_approval(
    project_id: str,
    approval_id: str,
    payload: ApprovalResolveRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Approve or reject a pending approval gate."""
    try:
        snap = _command_center.resolve_approval(
            project_id=project_id,
            approval_id=approval_id,
            approved=payload.approved,
            approver=payload.approver,
            reason=payload.reason,
        )
        return snap.model_dump(mode="json")
    except (ProjectNotFoundError, KeyError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/milestones")
def record_foundry_milestone(
    project_id: str,
    payload: MilestoneRecordRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Record an evidence-backed verified milestone."""
    try:
        snap = _command_center.record_verified_milestone(
            project_id=project_id,
            milestone_id=payload.milestone_id,
            label=payload.label,
            evidence_ref=payload.evidence_ref,
            gate_summary=payload.gate_summary,
            actor=payload.actor,
        )
        return snap.model_dump(mode="json")
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/requirements")
def record_foundry_requirements(
    project_id: str,
    payload: RequirementsRecordRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Record or update tracked project requirements."""
    try:
        snap = _command_center.record_requirements(
            project_id=project_id,
            requirements=payload.requirements,
            actor=payload.actor,
        )
        return snap.model_dump(mode="json")
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/budget")
def update_foundry_budget(
    project_id: str,
    payload: BudgetUpdateRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Record cost and time budget usage."""
    try:
        snap = _command_center.record_budget_usage(
            project_id=project_id,
            cost_spent_usd=payload.cost_spent_usd,
            cost_budget_usd=payload.cost_budget_usd,
            elapsed_seconds=payload.elapsed_seconds,
            time_budget_seconds=payload.time_budget_seconds,
            actor=payload.actor,
        )
        return snap.model_dump(mode="json")
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/failures")
def record_foundry_failure(
    project_id: str,
    payload: FailureRecordRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Record a failure and its initial recovery state."""
    try:
        snap = _command_center.record_failure(
            project_id=project_id,
            failure_id=payload.failure_id,
            summary=payload.summary,
            error_detail=payload.error_detail,
            work_id=payload.work_id,
            recovery_state=payload.recovery_state,
            recovery_action_hint=payload.recovery_action_hint,
            actor=payload.actor,
        )
        return snap.model_dump(mode="json")
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/api/v1/foundry-home/projects/{project_id}/failures/{failure_id}/recovery")
def update_foundry_failure_recovery(
    project_id: str,
    failure_id: str,
    payload: FailureRecoveryUpdateRequest,
    _role: DeployRole,
) -> dict[str, Any]:
    """Update recovery state for a recorded failure."""
    try:
        snap = _command_center.update_failure_recovery(
            project_id=project_id,
            failure_id=failure_id,
            recovery_state=payload.recovery_state,
            recovery_action_hint=payload.recovery_action_hint,
            actor=payload.actor,
        )
        return snap.model_dump(mode="json")
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/ui/foundry-home", include_in_schema=False)
def foundry_home_ui() -> HTMLResponse:
    """Serve the canonical event-driven Foundry Home & Project Command Center UI (P6-03)."""
    html = """<!doctype html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ENVIOR — Foundry Home &amp; Project Command Center</title>
  <style>
    :root {
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --accent-hover: #3d725d;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      background: var(--bg-canvas); color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      min-height: 100vh; line-height: 1.45;
    }
    .topbar {
      height: 58px; background: var(--bg-surface); border-bottom: 1px solid var(--border-subtle);
      display: flex; align-items: center; justify-content: space-between; padding: 0 24px;
      position: sticky; top: 0; z-index: 10;
    }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 14px; letter-spacing: 0.04em; }
    .logo {
      width: 28px; height: 28px; border-radius: 8px; background: var(--accent);
      display: inline-flex; align-items: center; justify-content: center; color: #fff; font-weight: 800;
    }
    .nav-links { display: flex; align-items: center; gap: 12px; }
    .nav-links a {
      color: var(--text-secondary); text-decoration: none; font-size: 13px; padding: 6px 10px;
      border-radius: 8px; border: 1px solid var(--border-subtle);
    }
    .nav-links a:hover { color: var(--text-primary); border-color: var(--border-strong); }
    main { max-width: 1280px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }
    .hero-bar {
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px;
      background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: 12px; padding: 18px;
    }
    .pill {
      display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px;
      font-size: 12px; font-weight: 600; background: var(--bg-elevated); border: 1px solid var(--border-subtle);
    }
    .pill.emerald { color: var(--emerald); border-color: rgba(16,185,129,0.35); }
    .pill.amber { color: var(--amber); border-color: rgba(217,119,6,0.35); }
    .pill.rose { color: var(--rose); border-color: rgba(244,63,94,0.35); }
    .pill.sky { color: var(--sky); border-color: rgba(6,182,212,0.35); }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px; }
    .card {
      background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: 12px;
      padding: 18px; display: flex; flex-direction: column; gap: 10px;
    }
    .card h2 { font-size: 13px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-secondary); }
    .mono { font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
    .btn {
      background: var(--accent); color: #fff; border: 1px solid var(--accent); border-radius: 8px;
      padding: 7px 12px; font-size: 12.5px; font-weight: 600; cursor: pointer;
    }
    .btn:hover { background: var(--accent-hover); }
    .btn.secondary { background: var(--bg-elevated); color: var(--text-primary); border-color: var(--border-strong); }
    .btn.danger { background: rgba(244,63,94,0.16); color: var(--rose); border-color: rgba(244,63,94,0.35); }
    select {
      background: var(--bg-elevated); color: var(--text-primary); border: 1px solid var(--border-strong);
      border-radius: 8px; padding: 7px 10px; font-size: 13px;
    }
    .item-row {
      background: var(--bg-elevated); border: 1px solid var(--border-subtle); border-radius: 8px;
      padding: 10px 12px; display: flex; flex-direction: column; gap: 6px;
    }
    .muted { color: var(--text-muted); font-size: 12.5px; }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <span class="logo">E</span>
      <span>ENVIOR · FOUNDRY HOME</span>
      <span class="pill sky">Canonical Event-Driven</span>
    </div>
    <nav class="nav-links">
      <a href="/overview">Overview</a>
      <a href="/docs">API Docs</a>
    </nav>
  </header>
  <main>
    <section class="hero-bar">
      <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
        <label for="project-select" class="muted">Project:</label>
        <select id="project-select" onchange="loadSelectedProject()"></select>
        <span id="project-state-pill" class="pill">No project selected</span>
        <span id="event-chain-pill" class="pill mono">events: 0</span>
      </div>
      <div style="display:flex;gap:8px;">
        <button class="btn secondary" onclick="refreshAll()">Refresh from Events</button>
        <button class="btn danger" id="pause-project-btn" onclick="pauseCurrentProject()">Pause Project</button>
      </div>
    </section>

    <section class="card" id="next-action-card">
      <h2>Next Recommended Action</h2>
      <div id="next-action-body" class="muted">Loading canonical project state...</div>
    </section>

    <section class="grid">
      <div class="card">
        <h2>Active &amp; Queued Work</h2>
        <div id="work-list" class="muted">No active or queued work recorded.</div>
      </div>
      <div class="card">
        <h2>Blockers &amp; Approvals</h2>
        <div id="blockers-list" class="muted">No active blockers or pending approvals.</div>
      </div>
      <div class="card">
        <h2>Last Verified Milestone &amp; Requirements</h2>
        <div id="milestone-reqs" class="muted">No verified milestones yet.</div>
      </div>
      <div class="card">
        <h2>Cost / Time Budget &amp; Failures</h2>
        <div id="budget-failures" class="muted">No budget or failure events recorded.</div>
      </div>
    </section>
  </main>
  <script>
    let currentProjectId = null;

    async function refreshAll() {
      const res = await fetch("/api/v1/foundry-home");
      if (!res.ok) return;
      const data = await res.json();
      const sel = document.getElementById("project-select");
      sel.innerHTML = "";
      if (!data.projects || data.projects.length === 0) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "No canonical projects yet";
        sel.appendChild(opt);
        renderEmpty();
        return;
      }
      for (const p of data.projects) {
        const opt = document.createElement("option");
        opt.value = p.project_id;
        opt.textContent = `${p.project_name} (${p.lifecycle_state})`;
        sel.appendChild(opt);
      }
      if (!currentProjectId || !data.projects.some(p => p.project_id === currentProjectId)) {
        currentProjectId = data.projects[0].project_id;
      }
      sel.value = currentProjectId;
      await loadSelectedProject();
    }

    function renderEmpty() {
      document.getElementById("project-state-pill").textContent = "No project";
      document.getElementById("event-chain-pill").textContent = "events: 0";
      document.getElementById("next-action-body").textContent =
        "Create a project via POST /api/v1/foundry-home/projects to populate Foundry Home.";
    }

    async function loadSelectedProject() {
      const sel = document.getElementById("project-select");
      currentProjectId = sel.value;
      if (!currentProjectId) { renderEmpty(); return; }
      const res = await fetch(`/api/v1/foundry-home/projects/${encodeURIComponent(currentProjectId)}`);
      if (!res.ok) return;
      const snap = await res.json();
      renderSnapshot(snap);
    }

    async function pauseCurrentProject() {
      if (!currentProjectId) return;
      await fetch(`/api/v1/foundry-home/projects/${encodeURIComponent(currentProjectId)}/pause`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ actor: "ui-user", reason: "Paused from Foundry Home" })
      });
      await loadSelectedProject();
    }

    async function workAction(workId, action) {
      if (!currentProjectId) return;
      await fetch(`/api/v1/foundry-home/projects/${encodeURIComponent(currentProjectId)}/work/${encodeURIComponent(workId)}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ actor: "ui-user", reason: `Triggered ${action} from Foundry Home` })
      });
      await loadSelectedProject();
    }

    function renderSnapshot(snap) {
      const statePill = document.getElementById("project-state-pill");
      statePill.textContent = `${snap.lifecycle_state.toUpperCase()} · ${snap.health_status}`;
      statePill.className = "pill " + (snap.health_status === "error" ? "rose" : snap.health_status === "paused" ? "amber" : "emerald");
      document.getElementById("event-chain-pill").textContent =
        `events: ${snap.event_count} · chain: ${snap.event_chain_valid ? "valid" : "invalid"}`;

      const na = snap.next_recommended_action;
      document.getElementById("next-action-body").innerHTML =
        `<div><strong>${na.title}</strong> <span class="pill ${na.priority === 'urgent' ? 'rose' : 'sky'}">${na.priority}</span></div>` +
        `<div class="muted" style="margin-top:4px;">${na.rationale}</div>`;

      const workItems = [...(snap.active_work || []), ...(snap.queued_work || [])];
      document.getElementById("work-list").innerHTML = workItems.length
        ? workItems.map(w => `
          <div class="item-row">
            <div><strong>${w.title}</strong> <span class="pill">${w.status}</span></div>
            <div class="muted mono">progress: ${w.progress_pct !== null ? w.progress_pct + '%' : 'unreported (no fake progress)'}</div>
            ${w.blocker_reason ? `<div class="muted" style="color:var(--rose);">Why blocked: ${w.blocker_reason} · Resolve: ${w.resolution_hint}</div>` : ""}
            <div style="display:flex;gap:6px;margin-top:4px;">
              ${w.can_pause ? `<button class="btn secondary" onclick="workAction('${w.work_id}','pause')">Pause</button>` : ""}
              ${w.can_resume ? `<button class="btn" onclick="workAction('${w.work_id}','resume')">Resume</button>` : ""}
              ${w.can_cancel ? `<button class="btn danger" onclick="workAction('${w.work_id}','cancel')">Cancel</button>` : ""}
            </div>
          </div>`).join("")
        : `<div class="muted">No active or queued work recorded.</div>`;

      const blkHtml = [
        ...(snap.blockers || []).map(b => `<div class="item-row"><strong>Blocker: ${b.title}</strong><div class="muted">Why: ${b.reason}</div><div class="muted">Resolve: ${(b.resolution_steps || []).join("; ")}</div></div>`),
        ...(snap.pending_approvals || []).map(a => `<div class="item-row"><strong>Approval: ${a.title}</strong><div class="muted">${a.reason || a.approval_type}</div></div>`)
      ].join("");
      document.getElementById("blockers-list").innerHTML = blkHtml || `<div class="muted">No active blockers or pending approvals.</div>`;

      const ms = snap.last_verified_milestone;
      document.getElementById("milestone-reqs").innerHTML =
        `<div class="item-row"><strong>Last Verified Milestone</strong><div class="muted">${ms ? `${ms.label} (${ms.evidence_ref})` : "None recorded yet"}</div></div>` +
        `<div class="item-row"><strong>Remaining Requirements (${(snap.remaining_requirements || []).length}/${snap.total_requirements})</strong>` +
        ((snap.remaining_requirements || []).map(r => `<div class="muted mono">[${r.priority}] ${r.title} (${r.status})</div>`).join("") || `<div class="muted">No remaining requirements.</div>`) +
        `</div>`;

      const b = snap.budget;
      const fails = (snap.recent_failures || []).map(f => `<div class="item-row"><strong>${f.summary}</strong><div class="muted">Recovery: ${f.recovery_state} · ${f.recovery_action_hint}</div></div>`).join("");
      document.getElementById("budget-failures").innerHTML =
        `<div class="item-row"><strong>Budget</strong><div class="muted mono">Cost: $${b.cost_spent_usd.toFixed(2)} / $${b.cost_budget_usd.toFixed(2)} · Time: ${b.elapsed_seconds}s / ${b.time_budget_seconds}s${b.over_budget ? " (OVER BUDGET)" : ""}</div></div>` +
        (fails || `<div class="muted">No recent failures recorded.</div>`);
    }

    refreshAll();
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)
