"""FastAPI Control Plane API & UI routes for P6-06 Agent Observatory and Workflow Timeline."""

from __future__ import annotations

import contextlib
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.auth import require_permission
from app.durable_state import (
    delete_subsystem_snapshot,
    load_subsystem_snapshot,
    save_subsystem_snapshot,
)
from packages.common_models.rbac import Permission, Role
from packages.foundry_ui.agent_observatory import (
    L3_VERIFIED_CAPABILITIES,
    AgentAssignment,
    AgentDecision,
    AgentObservatoryService,
    ApprovalState,
    AssignmentStatus,
    BudgetConsumption,
    EvidenceArtifact,
    HumanApprovalRequest,
    ObservatoryControlError,
    RetryFailureState,
    TimelineEventType,
    ToolCallRecord,
    ToolCallStatus,
    WorkflowTimelineEvent,
)

router = APIRouter(tags=["agent-observatory"])

_SERVICE = AgentObservatoryService()
_OBSERVATORY_SUBSYSTEM_KEY = "agent_observatory"
_OBSERVATORY_HYDRATED_ID: int | None = None

ReadRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_READ))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def _checkpoint_observatory_service(svc: AgentObservatoryService) -> None:
    with contextlib.suppress(Exception):
        payload = {
            "seq": svc._seq,
            "assignments": {k: v.model_dump(mode="json") for k, v in svc._assignments.items()},
            "timeline": [ev.model_dump(mode="json") for ev in svc._timeline],
        }
        save_subsystem_snapshot(_OBSERVATORY_SUBSYSTEM_KEY, payload)


def _hydrate_observatory_service(svc: AgentObservatoryService) -> None:
    snap = load_subsystem_snapshot(_OBSERVATORY_SUBSYSTEM_KEY)
    if not snap:
        return
    with contextlib.suppress(Exception):
        raw_assignments = snap.get("assignments")
        if isinstance(raw_assignments, dict):
            for aid, raw_a in raw_assignments.items():
                svc._assignments[str(aid)] = AgentAssignment.model_validate(raw_a)
        raw_timeline = snap.get("timeline")
        if isinstance(raw_timeline, list):
            svc._timeline = [WorkflowTimelineEvent.model_validate(ev) for ev in raw_timeline]
        raw_seq = snap.get("seq")
        if isinstance(raw_seq, int):
            svc._seq = max(svc._seq, raw_seq)


def get_agent_observatory_service() -> AgentObservatoryService:
    """Return the active AgentObservatoryService, hydrating from durable storage on cold start."""
    global _OBSERVATORY_HYDRATED_ID
    if id(_SERVICE) != _OBSERVATORY_HYDRATED_ID:
        _OBSERVATORY_HYDRATED_ID = id(_SERVICE)
        if not _SERVICE._assignments and not _SERVICE._timeline:
            _hydrate_observatory_service(_SERVICE)
    return _SERVICE


def reset_agent_observatory_service() -> AgentObservatoryService:
    """Reset the AgentObservatoryService and clear durable checkpoint (used in tests)."""
    global _SERVICE, _OBSERVATORY_HYDRATED_ID
    _SERVICE = AgentObservatoryService()
    _OBSERVATORY_HYDRATED_ID = id(_SERVICE)
    with contextlib.suppress(Exception):
        delete_subsystem_snapshot(_OBSERVATORY_SUBSYSTEM_KEY)
    return _SERVICE


class AssignmentUpsertRequest(BaseModel):
    assignment_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    role: str = Field(min_length=1, max_length=128)
    task_title: str = Field(min_length=1, max_length=255)
    workflow_id: str | None = Field(default=None, max_length=128)
    current_task: str = Field(default="", max_length=255)
    dependencies: list[str] = Field(default_factory=list)
    model_used: str | None = Field(default=None, max_length=128)
    status: AssignmentStatus = AssignmentStatus.ACTIVE
    time_budget_seconds: float | None = Field(default=None, ge=0.0)
    cost_budget_usd: float | None = Field(default=None, ge=0.0)
    max_retries: int = Field(default=3, ge=0)
    supports_pause: bool = True
    supports_cancel: bool = True


class ToolCallCreateRequest(BaseModel):
    call_id: str = Field(min_length=1, max_length=128)
    tool_name: str = Field(min_length=1, max_length=128)
    arguments_summary: str = Field(default="", max_length=4096)
    status: ToolCallStatus = ToolCallStatus.SUCCESS
    output_summary: str | None = Field(default=None, max_length=4096)
    error_message: str | None = Field(default=None, max_length=2048)
    duration_ms: int = Field(default=0, ge=0)
    model_used: str | None = Field(default=None, max_length=128)
    why_invoked: str = Field(default="", max_length=1024)


class DecisionCreateRequest(BaseModel):
    decision_id: str = Field(min_length=1, max_length=128)
    summary: str = Field(min_length=1, max_length=512)
    rationale: str = Field(default="", max_length=2048)
    trigger_context: str = Field(default="", max_length=1024)
    alternatives_considered: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    approval_state: ApprovalState = ApprovalState.NOT_REQUIRED


class EvidenceCreateRequest(BaseModel):
    artifact_id: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=255)
    artifact_type: str = Field(default="other", max_length=64)
    uri: str = Field(default="", max_length=1024)
    summary: str = Field(default="", max_length=2048)
    verified: bool = False


class BudgetUpdateRequest(BaseModel):
    elapsed_seconds: float | None = Field(default=None, ge=0.0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0.0)
    time_budget_seconds: float | None = Field(default=None, ge=0.0)
    cost_budget_usd: float | None = Field(default=None, ge=0.0)
    model_used: str | None = Field(default=None, max_length=128)


class RetryRecordRequest(BaseModel):
    error_message: str = Field(min_length=1, max_length=2048)
    failure_category: str | None = Field(default=None, max_length=128)
    next_retry_at: datetime | None = None


class ApprovalRequestCreate(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=255)
    action_summary: str = Field(default="", max_length=1024)
    reason: str = Field(default="", max_length=1024)
    requested_by: str = Field(default="agent", min_length=1, max_length=128)


class ApprovalResolveRequest(BaseModel):
    approved: bool
    resolved_by: str = Field(default="user", min_length=1, max_length=128)
    resolution_note: str = Field(default="", max_length=1024)


class ControlActionRequest(BaseModel):
    actor: str = Field(default="user", min_length=1, max_length=128)
    reason: str = Field(default="", max_length=512)


@router.get("/api/v1/agent-observatory/capabilities/l3")
def list_observatory_l3_capabilities(_role: ReadRole) -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P6-06 Agent Observatory."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/api/v1/agent-observatory")
def get_agent_observatory_snapshot(
    _role: ReadRole,
    status_filter: AssignmentStatus | None = Query(default=None, alias="status"),
    approval_filter: ApprovalState | None = Query(default=None, alias="approval_state"),
    workflow_id: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return the real-telemetry Agent Observatory snapshot and workflow timeline."""
    snapshot = get_agent_observatory_service().get_snapshot(
        status_filter=status_filter,
        approval_filter=approval_filter,
        workflow_id=workflow_id,
    )
    return snapshot.model_dump(mode="json")


@router.get("/api/v1/agent-observatory/timeline")
def get_workflow_timeline(
    _role: ReadRole,
    assignment_id: str | None = Query(default=None),
    workflow_id: str | None = Query(default=None),
    event_type: TimelineEventType | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict[str, Any]:
    """Return ordered real workflow timeline events."""
    events = get_agent_observatory_service().get_timeline(
        assignment_id=assignment_id,
        workflow_id=workflow_id,
        event_type=event_type,
        limit=limit,
    )
    return {
        "count": len(events),
        "telemetry_source": "real_workflow_telemetry",
        "simulated_telemetry": False,
        "events": [e.model_dump(mode="json") for e in events],
    }


@router.post("/api/v1/agent-observatory/assignments", status_code=status.HTTP_201_CREATED)
def upsert_assignment(
    payload: AssignmentUpsertRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Record or update an agent task assignment from real workflow telemetry."""
    assignment = AgentAssignment(
        assignment_id=payload.assignment_id,
        agent_id=payload.agent_id,
        role=payload.role,
        task_title=payload.task_title,
        workflow_id=payload.workflow_id,
        current_task=payload.current_task or payload.task_title,
        dependencies=payload.dependencies,
        model_used=payload.model_used,
        status=payload.status,
        budget=BudgetConsumption(
            time_budget_seconds=payload.time_budget_seconds,
            cost_budget_usd=payload.cost_budget_usd,
        ),
        retry_state=RetryFailureState(max_retries=payload.max_retries),
        supports_pause=payload.supports_pause,
        supports_cancel=payload.supports_cancel,
    )
    svc = get_agent_observatory_service()
    stored = svc.record_assignment(assignment)
    _checkpoint_observatory_service(svc)
    return stored.model_dump(mode="json")


@router.get("/api/v1/agent-observatory/assignments/{assignment_id}")
def get_assignment(assignment_id: str, _role: ReadRole) -> dict[str, Any]:
    """Retrieve a single agent assignment record."""
    stored = get_agent_observatory_service().get_assignment(assignment_id)
    if stored is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Assignment '{assignment_id}' not found.",
        )
    return stored.model_dump(mode="json")


@router.get("/api/v1/agent-observatory/assignments/{assignment_id}/why")
def inspect_why_agent_acted(assignment_id: str, _role: ReadRole) -> dict[str, Any]:
    """Inspect why an agent acted: decisions, rationales, tool call reasons, and evidence."""
    try:
        explanation = get_agent_observatory_service().inspect_why_acted(assignment_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return explanation.model_dump(mode="json")


@router.post("/api/v1/agent-observatory/assignments/{assignment_id}/tool-calls")
def record_tool_call(
    assignment_id: str,
    payload: ToolCallCreateRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Record a tool call on an assignment (secrets and sensitive payloads auto-redacted)."""
    svc = get_agent_observatory_service()
    try:
        updated = svc.record_tool_call(
            assignment_id,
            ToolCallRecord(**payload.model_dump()),
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    _checkpoint_observatory_service(svc)
    return updated.model_dump(mode="json")


@router.post("/api/v1/agent-observatory/assignments/{assignment_id}/decisions")
def record_decision(
    assignment_id: str,
    payload: DecisionCreateRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Record a decision and rationale on an assignment (auto-redacted)."""
    svc = get_agent_observatory_service()
    try:
        updated = svc.record_decision(
            assignment_id,
            AgentDecision(**payload.model_dump()),
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    _checkpoint_observatory_service(svc)
    return updated.model_dump(mode="json")


@router.post("/api/v1/agent-observatory/assignments/{assignment_id}/evidence")
def record_evidence(
    assignment_id: str,
    payload: EvidenceCreateRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Attach an output or evidence artifact to an assignment (auto-redacted)."""
    svc = get_agent_observatory_service()
    try:
        updated = svc.record_evidence(
            assignment_id,
            EvidenceArtifact(**payload.model_dump()),
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    _checkpoint_observatory_service(svc)
    return updated.model_dump(mode="json")


@router.post("/api/v1/agent-observatory/assignments/{assignment_id}/budget")
def update_budget(
    assignment_id: str,
    payload: BudgetUpdateRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Update real time, token, and cost consumption telemetry for an assignment."""
    svc = get_agent_observatory_service()
    try:
        updated = svc.record_budget(
            assignment_id,
            **payload.model_dump(),
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    _checkpoint_observatory_service(svc)
    return updated.model_dump(mode="json")


@router.post("/api/v1/agent-observatory/assignments/{assignment_id}/retry")
def record_retry_or_failure(
    assignment_id: str,
    payload: RetryRecordRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Record a retry attempt or terminal failure state (auto-redacted)."""
    svc = get_agent_observatory_service()
    try:
        updated = svc.record_retry(
            assignment_id,
            payload.error_message,
            failure_category=payload.failure_category,
            next_retry_at=payload.next_retry_at,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    _checkpoint_observatory_service(svc)
    return updated.model_dump(mode="json")


@router.post("/api/v1/agent-observatory/assignments/{assignment_id}/approvals")
def create_approval_request(
    assignment_id: str,
    payload: ApprovalRequestCreate,
    _role: WriteRole,
) -> dict[str, Any]:
    """Create a human approval request for an assignment (auto-redacted)."""
    svc = get_agent_observatory_service()
    try:
        updated = svc.request_approval(
            assignment_id,
            HumanApprovalRequest(assignment_id=assignment_id, **payload.model_dump()),
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    _checkpoint_observatory_service(svc)
    return updated.model_dump(mode="json")


@router.post("/api/v1/agent-observatory/assignments/{assignment_id}/approvals/{request_id}/resolve")
def resolve_approval_request(
    assignment_id: str,
    request_id: str,
    payload: ApprovalResolveRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Approve or reject a pending human approval request."""
    svc = get_agent_observatory_service()
    try:
        updated = svc.resolve_approval_request(
            assignment_id,
            request_id,
            approved=payload.approved,
            resolved_by=payload.resolved_by,
            resolution_note=payload.resolution_note,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    _checkpoint_observatory_service(svc)
    return updated.model_dump(mode="json")


@router.post("/api/v1/agent-observatory/assignments/{assignment_id}/pause")
def pause_assignment(
    assignment_id: str,
    payload: ControlActionRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Pause an agent assignment when pause control is advertised."""
    svc = get_agent_observatory_service()
    try:
        updated = svc.pause_assignment(
            assignment_id,
            actor=payload.actor,
            reason=payload.reason,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ObservatoryControlError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    _checkpoint_observatory_service(svc)
    return updated.model_dump(mode="json")


@router.post("/api/v1/agent-observatory/assignments/{assignment_id}/resume")
def resume_assignment(
    assignment_id: str,
    payload: ControlActionRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Resume a paused agent assignment."""
    svc = get_agent_observatory_service()
    try:
        updated = svc.resume_assignment(
            assignment_id,
            actor=payload.actor,
            reason=payload.reason,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ObservatoryControlError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    _checkpoint_observatory_service(svc)
    return updated.model_dump(mode="json")


@router.post("/api/v1/agent-observatory/assignments/{assignment_id}/cancel")
def cancel_assignment(
    assignment_id: str,
    payload: ControlActionRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Cancel an agent assignment when cancel control is advertised."""
    svc = get_agent_observatory_service()
    try:
        updated = svc.cancel_assignment(
            assignment_id,
            actor=payload.actor,
            reason=payload.reason,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ObservatoryControlError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    _checkpoint_observatory_service(svc)
    return updated.model_dump(mode="json")


_OBSERVATORY_HTML = """<!doctype html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR — Agent Observatory &amp; Workflow Timeline</title>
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
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 14px;
      line-height: 1.5;
    }
    .mono { font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
    .topbar {
      height: 58px;
      padding: 0 24px;
      border-bottom: 1px solid var(--border-subtle);
      background: var(--bg-surface);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
    }
    .brand { font-size: 14px; font-weight: 700; letter-spacing: 0.04em; }
    .container { max-width: 1280px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }
    .kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; }
    .split-grid { display: grid; grid-template-columns: 1.35fr 1fr; gap: 16px; }
    @media (max-width: 960px) { .split-grid { grid-template-columns: 1fr; } }
    .card {
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }
    .card h2 { margin: 0 0 12px; font-size: 15px; font-weight: 600; }
    .kpi-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-secondary); }
    .kpi-value { font-size: 22px; font-weight: 700; margin-top: 4px; }
    .pill {
      display: inline-flex; align-items: center; padding: 2px 10px;
      border-radius: 999px; font-size: 11px; font-weight: 600;
      background: var(--bg-elevated); color: var(--text-secondary);
    }
    .pill.active { color: var(--emerald); border: 1px solid rgba(16,185,129,0.35); }
    .pill.paused, .pill.retrying, .pill.blocked, .pill.pending { color: var(--amber); border: 1px solid rgba(217,119,6,0.35); }
    .pill.failed, .pill.cancelled, .pill.rejected { color: var(--rose); border: 1px solid rgba(244,63,94,0.35); }
    .pill.completed, .pill.approved { color: var(--sky); border: 1px solid rgba(6,182,212,0.35); }
    .row {
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: 8px;
      padding: 12px;
      margin-bottom: 10px;
    }
    .btn {
      border: 1px solid var(--border-strong);
      background: var(--bg-elevated);
      color: var(--text-primary);
      border-radius: 8px;
      padding: 6px 12px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
    .btn.primary { background: var(--accent); border-color: var(--accent); color: #ffffff; }
    .btn.primary:hover { background: var(--accent-hover); }
    .btn.danger { border-color: rgba(244,63,94,0.5); color: var(--rose); }
    .actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
    .muted { color: var(--text-secondary); font-size: 12px; }
    .empty { color: var(--text-muted); font-size: 13px; padding: 12px 0; }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand">ENVIOR · AGENT OBSERVATORY &amp; WORKFLOW TIMELINE</div>
    <div class="actions" style="margin-top:0">
      <span class="pill active mono" id="telemetry-badge">real_workflow_telemetry · redacted</span>
      <button type="button" class="btn primary" id="refresh-btn">Refresh Telemetry</button>
    </div>
  </header>

  <main class="container">
    <section class="kpi-grid" aria-label="Observatory Summary">
      <div class="card"><div class="kpi-label">Assignments</div><div class="kpi-value mono" id="kpi-total">0</div></div>
      <div class="card"><div class="kpi-label">Active / Retrying</div><div class="kpi-value mono" id="kpi-active">0</div></div>
      <div class="card"><div class="kpi-label">Pending Approvals</div><div class="kpi-value mono" id="kpi-approvals">0</div></div>
      <div class="card"><div class="kpi-label">Tool Calls</div><div class="kpi-value mono" id="kpi-tools">0</div></div>
      <div class="card"><div class="kpi-label">Budget Consumed</div><div class="kpi-value mono" id="kpi-budget">$0.0000</div></div>
      <div class="card"><div class="kpi-label">Evidence Items</div><div class="kpi-value mono" id="kpi-evidence">0</div></div>
    </section>

    <section class="split-grid">
      <div class="card">
        <h2>Agent Ownership, Dependencies &amp; Controls</h2>
        <div id="assignments-list" class="empty">No real workflow telemetry recorded yet.</div>
      </div>

      <div class="card">
        <h2>Why Agent Acted (Causal Inspector)</h2>
        <div id="why-panel" class="empty">Select an assignment to inspect decisions, rationales, tool call reasons, and evidence.</div>
      </div>
    </section>

    <section class="card">
      <h2>Chronological Workflow Timeline</h2>
      <div id="timeline-list" class="empty">No workflow timeline events yet.</div>
    </section>
  </main>

  <script>
    async function loadObservatory() {
      const res = await fetch("/api/v1/agent-observatory");
      if (!res.ok) return;
      const data = await res.json();
      document.getElementById("kpi-total").textContent = String(data.total_assignments);
      document.getElementById("kpi-active").textContent = String(data.active_count + data.retrying_count);
      document.getElementById("kpi-approvals").textContent = String(data.pending_approvals_count);
      document.getElementById("kpi-tools").textContent = String(data.total_tool_calls);
      document.getElementById("kpi-budget").textContent = `$${Number(data.total_cost_usd || 0).toFixed(4)} · ${Number(data.total_elapsed_seconds || 0).toFixed(1)}s`;
      document.getElementById("kpi-evidence").textContent = String(data.total_evidence_items);

      const list = document.getElementById("assignments-list");
      if (!data.assignments.length) {
        list.innerHTML = '<div class="empty">No real workflow telemetry recorded yet.</div>';
      } else {
        list.innerHTML = data.assignments.map((a) => {
          const deps = (a.dependencies || []).length ? a.dependencies.join(", ") : "none";
          const tools = (a.tools_used || []).length ? a.tools_used.join(", ") : "none";
          const pauseBtn = a.supports_pause && a.status !== "completed" && a.status !== "cancelled"
            ? (a.status === "paused"
                ? `<button type="button" class="btn primary" onclick="controlAction('${a.assignment_id}','resume')">Resume</button>`
                : `<button type="button" class="btn" onclick="controlAction('${a.assignment_id}','pause')">Pause</button>`)
            : "";
          const cancelBtn = a.supports_cancel && a.status !== "completed" && a.status !== "cancelled"
            ? `<button type="button" class="btn danger" onclick="controlAction('${a.assignment_id}','cancel')">Cancel</button>`
            : "";
          return `
            <div class="row">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <strong>${a.agent_id} · ${a.role}</strong>
                <span class="pill ${a.status}">${a.status}</span>
              </div>
              <div style="margin-top:4px;">${a.current_task || a.task_title}</div>
              <div class="muted mono" style="margin-top:4px;">
                deps: ${deps} | model: ${a.model_used || "unreported"} | tools: ${tools}
              </div>
              <div class="muted mono">
                budget: $${Number(a.budget.cost_usd || 0).toFixed(4)} · ${Number(a.budget.elapsed_seconds || 0).toFixed(1)}s · retries: ${a.retry_state.attempt}/${a.retry_state.max_retries + 1} · approval: ${a.approval_state}
              </div>
              <div class="actions">
                <button type="button" class="btn" onclick="inspectWhy('${a.assignment_id}')">Inspect Why Acted</button>
                ${pauseBtn}
                ${cancelBtn}
              </div>
            </div>
          `;
        }).join("");
      }

      const tl = document.getElementById("timeline-list");
      if (!data.timeline.length) {
        tl.innerHTML = '<div class="empty">No workflow timeline events yet.</div>';
      } else {
        tl.innerHTML = data.timeline.map((e) => `
          <div class="row">
            <div style="display:flex;justify-content:space-between;gap:8px;">
              <span class="mono">#${e.sequence} · ${e.event_type} · ${e.agent_id}</span>
              <span class="muted mono">${e.timestamp}</span>
            </div>
            <div style="margin-top:4px;">${e.summary}</div>
            ${e.why_acted ? `<div class="muted">Why: ${e.why_acted}</div>` : ""}
          </div>
        `).join("");
      }
    }

    async function inspectWhy(assignmentId) {
      const res = await fetch(`/api/v1/agent-observatory/assignments/${encodeURIComponent(assignmentId)}/why`);
      if (!res.ok) return;
      const data = await res.json();
      const panel = document.getElementById("why-panel");
      const decisions = (data.decisions || []).map((d) => `<div class="row"><strong>${d.summary}</strong><div class="muted">Rationale: ${d.rationale || "n/a"}</div></div>`).join("") || '<div class="muted">No decisions recorded.</div>';
      const tools = (data.tool_call_reasons || []).map((t) => `<div class="row mono">${t.tool_name} (${t.status}) — ${t.why_invoked}</div>`).join("") || '<div class="muted">No tool calls recorded.</div>';
      panel.innerHTML = `<div><strong>${data.agent_id}</strong> (${data.role}) — ${data.current_task}</div><h3 style="font-size:13px;margin:10px 0 6px;">Decisions</h3>${decisions}<h3 style="font-size:13px;margin:10px 0 6px;">Tool Invocations</h3>${tools}`;
    }

    async function controlAction(assignmentId, action) {
      await fetch(`/api/v1/agent-observatory/assignments/${encodeURIComponent(assignmentId)}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ actor: "operator", reason: `UI ${action} action` }),
      });
      await loadObservatory();
    }

    document.getElementById("refresh-btn").addEventListener("click", () => { void loadObservatory(); });
    void loadObservatory();
  </script>
</body>
</html>
"""


@router.get("/ui/agent-observatory", response_class=HTMLResponse)
def render_agent_observatory_ui() -> HTMLResponse:
    """Render the dark-first Agent Observatory & Workflow Timeline UI."""
    return HTMLResponse(content=_OBSERVATORY_HTML)
