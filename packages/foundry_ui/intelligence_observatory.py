"""Intelligence Observatory UI Integration service & Stitch HTML renderer (PR IA-22).

Aggregates real backend data from ENVIOR's intelligence, agent, hardware, routing,
memory, evaluation, and approval subsystems with explicit state truthfulness
(loading, empty, error, stale, verified) and zero fabricated telemetry.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Any

from packages.common_models.intelligence_observatory import (
    L3_VERIFIED_CAPABILITIES,
    ApprovalActionResult,
    ApprovalDecisionInput,
    IntelligenceObservatorySnapshot,
    ObservatoryViewId,
    ObservatoryViewPayload,
    TaskModelAssignment,
    ViewDataState,
    ViewTelemetryMeta,
    WorkControlAction,
    WorkControlResult,
)
from packages.foundry_ui.agent_observatory import (
    AgentObservatoryService,
    ApprovalState,
    AssignmentStatus,
    ObservatoryControlError,
)

VIEW_METADATA: dict[ObservatoryViewId, tuple[str, str, str]] = {
    ObservatoryViewId.MODEL_REGISTRY: (
        "Model Registry",
        "Registered local and remote models with policy eligibility and verification status.",
        "qwen_model_registry",
    ),
    ObservatoryViewId.MODEL_PERFORMANCE: (
        "Model Performance",
        "Real benchmark runs, latency, throughput, and pass-rate telemetry.",
        "local_model_benchmark",
    ),
    ObservatoryViewId.AGENT_REGISTRY: (
        "Agent Registry",
        "Registered agent contracts, roles, capabilities, and version bindings.",
        "agent_contracts",
    ),
    ObservatoryViewId.AGENT_ACTIVITY: (
        "Agent Activity",
        "Live agent assignments, active tasks, model bindings, and pause/cancel controls.",
        "agent_observatory",
    ),
    ObservatoryViewId.SUBAGENT_EXECUTION: (
        "Subagent Execution",
        "Dynamic subagent delegation plans, child runs, and completion results.",
        "subagent_delegation",
    ),
    ObservatoryViewId.WORKFLOW_TIMELINE: (
        "Workflow Timeline",
        "Durable workflow executions, step transitions, and timeline events.",
        "workflow_durability",
    ),
    ObservatoryViewId.HARDWARE_MONITOR: (
        "Hardware Monitor",
        "Host GPU/CPU/VRAM/RAM snapshots, scheduler telemetry, and safety thresholds.",
        "hardware_scheduler",
    ),
    ObservatoryViewId.MODEL_ROUTING: (
        "Model Routing",
        "Adaptive model routing decisions, fallback chains, and policy enforcement.",
        "adaptive_router",
    ),
    ObservatoryViewId.MEMORY_EXPLORER: (
        "Memory Explorer",
        "Engineering memory records, provenance links, and knowledge graph context.",
        "engineering_memory",
    ),
    ObservatoryViewId.EVALUATION_CENTER: (
        "Evaluation Center",
        "Independent agent evaluation runs, rubrics, and verified pass/fail outcomes.",
        "agent_evaluation",
    ),
    ObservatoryViewId.APPROVAL_QUEUE: (
        "Approval Queue",
        "Pending human-in-the-loop approvals with approve/reject operator controls.",
        "autonomy_approval",
    ),
    ObservatoryViewId.RUNTIME_HEALTH: (
        "Runtime Health",
        "Aggregated control-plane health across intelligence, hardware, and agent runtimes.",
        "intelligence_environment",
    ),
}


@dataclass(slots=True)
class ProviderResult:
    """Normalized return shape from a real backend view provider."""

    items: list[dict[str, Any]]
    summary: dict[str, Any]
    fetched_at: datetime | None = None
    loading: bool = False


ViewProvider = Callable[[], ProviderResult]


class ObservatoryActionError(Exception):
    """Raised when an operator control action cannot be completed."""


def _dump_item(obj: Any) -> dict[str, Any]:
    """Convert Pydantic models, dataclasses, or dicts into plain JSON-safe dicts."""
    if isinstance(obj, dict):
        return dict(obj)
    if hasattr(obj, "model_dump"):
        dumped = obj.model_dump(mode="json")
        return dict(dumped) if isinstance(dumped, dict) else {"value": dumped}
    if hasattr(obj, "__dict__"):
        return {k: v for k, v in vars(obj).items() if not k.startswith("_")}
    return {"value": str(obj)}


class IntelligenceObservatoryService:
    """Aggregates ENVIOR's 12 Intelligence Observatory views from real backend services."""

    def __init__(
        self,
        *,
        agent_observatory: AgentObservatoryService | None = None,
        providers: dict[ObservatoryViewId, ViewProvider] | None = None,
        stale_after_seconds: int = 300,
    ) -> None:
        self._agent_observatory = agent_observatory or AgentObservatoryService()
        self._stale_after_seconds = max(1, stale_after_seconds)
        self._providers: dict[ObservatoryViewId, ViewProvider] = dict(providers or {})

    @property
    def agent_observatory(self) -> AgentObservatoryService:
        return self._agent_observatory

    def register_provider(self, view_id: ObservatoryViewId, provider: ViewProvider) -> None:
        """Bind or override a backend data provider for a specific view."""
        self._providers[view_id] = provider

    def _default_provider(self, view_id: ObservatoryViewId) -> ProviderResult:
        """Default provider backed by in-process AgentObservatoryService where applicable."""
        if view_id == ObservatoryViewId.AGENT_ACTIVITY:
            assignments = self._agent_observatory.get_snapshot().assignments
            items = [_dump_item(a) for a in assignments]
            active_count = sum(1 for a in assignments if a.status == AssignmentStatus.ACTIVE)
            return ProviderResult(
                items=items,
                summary={
                    "total_assignments": len(items),
                    "active_assignments": active_count,
                },
            )
        if view_id == ObservatoryViewId.WORKFLOW_TIMELINE:
            timeline = self._agent_observatory.get_timeline()
            items = [_dump_item(e) for e in timeline]
            return ProviderResult(
                items=items,
                summary={"total_events": len(items)},
            )
        if view_id == ObservatoryViewId.APPROVAL_QUEUE:
            approvals = [
                req
                for assignment in self._agent_observatory.get_snapshot().assignments
                for req in assignment.approval_requests
            ]
            items = [_dump_item(a) for a in approvals]
            pending = sum(1 for a in approvals if a.state == ApprovalState.PENDING)
            return ProviderResult(
                items=items,
                summary={"total_approvals": len(items), "pending_approvals": pending},
            )
        return ProviderResult(items=[], summary={"status": "no_records"})

    def get_view(
        self,
        view_id: ObservatoryViewId,
        *,
        now: datetime | None = None,
    ) -> ObservatoryViewPayload:
        """Fetch one Observatory view with explicit loading/empty/error/stale/verified state."""
        title, description, source_service = VIEW_METADATA[view_id]
        current_time = now or datetime.now(UTC)
        provider = self._providers.get(view_id)

        try:
            result = provider() if provider is not None else self._default_provider(view_id)
        except Exception as exc:  # noqa: BLE001
            return ObservatoryViewPayload(
                view_id=view_id,
                title=title,
                description=description,
                meta=ViewTelemetryMeta(
                    state=ViewDataState.ERROR,
                    source_service=source_service,
                    fetched_at=current_time,
                    stale_after_seconds=self._stale_after_seconds,
                    is_live=False,
                    error_message=str(exc),
                    record_count=0,
                ),
                summary={"error": str(exc)},
                items=[],
            )

        fetched_at = result.fetched_at or current_time
        if result.loading:
            state = ViewDataState.LOADING
            is_live = False
        elif not result.items and not result.summary:
            state = ViewDataState.EMPTY
            is_live = True
        elif current_time - fetched_at > timedelta(seconds=self._stale_after_seconds):
            state = ViewDataState.STALE
            is_live = False
        elif not result.items:
            state = ViewDataState.EMPTY
            is_live = True
        else:
            state = ViewDataState.VERIFIED
            is_live = True

        return ObservatoryViewPayload(
            view_id=view_id,
            title=title,
            description=description,
            meta=ViewTelemetryMeta(
                state=state,
                source_service=source_service,
                fetched_at=fetched_at,
                stale_after_seconds=self._stale_after_seconds,
                is_live=is_live,
                error_message=None,
                record_count=len(result.items),
            ),
            summary=dict(result.summary),
            items=list(result.items),
        )

    def list_task_assignments(self) -> list[TaskModelAssignment]:
        """Return inspectable task-to-agent-and-model assignments."""
        assignments: list[TaskModelAssignment] = []
        for item in self._agent_observatory.get_snapshot().assignments:
            can_pause = item.supports_pause and item.status in {
                AssignmentStatus.ACTIVE,
                AssignmentStatus.BLOCKED,
            }
            can_cancel = item.supports_cancel and item.status not in {
                AssignmentStatus.COMPLETED,
                AssignmentStatus.CANCELLED,
            }
            assignments.append(
                TaskModelAssignment(
                    task_id=item.assignment_id,
                    agent_id=item.agent_id,
                    role=item.role,
                    task_title=item.task_title,
                    model_id=item.model_used,
                    status=str(item.status.value),
                    workflow_id=item.workflow_id,
                    can_pause=can_pause,
                    can_cancel=can_cancel,
                    source_service="agent_observatory",
                )
            )
        return assignments

    def control_task(
        self,
        task_id: str,
        action: WorkControlAction,
        *,
        reason: str = "",
        actor_id: str = "operator",
    ) -> WorkControlResult:
        """Pause or cancel an eligible task through the real AgentObservatoryService."""
        current = self._agent_observatory.get_assignment(task_id)
        if current is None:
            raise ObservatoryActionError(f"Task '{task_id}' not found.")
        previous_status = str(current.status.value)
        try:
            if action == WorkControlAction.PAUSE:
                updated = self._agent_observatory.pause_assignment(
                    task_id,
                    reason=reason or "Paused from Intelligence Observatory UI",
                    actor=actor_id,
                )
            else:
                updated = self._agent_observatory.cancel_assignment(
                    task_id,
                    reason=reason or "Cancelled from Intelligence Observatory UI",
                    actor=actor_id,
                )
        except (KeyError, ObservatoryControlError) as exc:
            raise ObservatoryActionError(str(exc)) from exc

        return WorkControlResult(
            task_id=task_id,
            action=action,
            status=str(updated.status.value),
            previous_status=previous_status,
            source_service="agent_observatory",
            message=f"Task {task_id} transitioned from {previous_status} to {updated.status.value}.",
        )

    def decide_approval(
        self,
        approval_id: str,
        decision: ApprovalDecisionInput,
        *,
        actor_id: str = "operator",
        note: str = "",
    ) -> ApprovalActionResult:
        """Approve or reject a pending approval request."""
        target_assignment_id: str | None = None
        for assignment in self._agent_observatory.get_snapshot().assignments:
            for req in assignment.approval_requests:
                if req.request_id == approval_id:
                    target_assignment_id = assignment.assignment_id
                    break
            if target_assignment_id is not None:
                break
        if target_assignment_id is None:
            raise ObservatoryActionError(f"Approval request '{approval_id}' not found.")

        try:
            updated_assignment = self._agent_observatory.resolve_approval_request(
                target_assignment_id,
                approval_id,
                approved=(decision == ApprovalDecisionInput.APPROVE),
                resolved_by=actor_id,
                resolution_note=note,
            )
        except (KeyError, ObservatoryControlError) as exc:
            raise ObservatoryActionError(str(exc)) from exc

        resolved_state = next(
            (
                str(r.state.value)
                for r in updated_assignment.approval_requests
                if r.request_id == approval_id
            ),
            "approved" if decision == ApprovalDecisionInput.APPROVE else "rejected",
        )
        return ApprovalActionResult(
            approval_id=approval_id,
            decision=decision,
            status=resolved_state,
            actor_id=actor_id,
            source_service="agent_observatory",
            message=f"Approval {approval_id} marked {resolved_state} by {actor_id}.",
        )

    def get_snapshot(
        self,
        *,
        active_view: ObservatoryViewId = ObservatoryViewId.MODEL_REGISTRY,
        now: datetime | None = None,
    ) -> IntelligenceObservatorySnapshot:
        """Build the complete 12-view Intelligence Observatory snapshot."""
        current_time = now or datetime.now(UTC)
        views = {
            view_id.value: self.get_view(view_id, now=current_time)
            for view_id in ObservatoryViewId
        }
        return IntelligenceObservatorySnapshot(
            generated_at=current_time,
            active_view=active_view,
            views=views,
            task_assignments=self.list_task_assignments(),
            l3_capabilities=list(L3_VERIFIED_CAPABILITIES),
            mock_telemetry_present=False,
        )


def _state_badge_html(state: ViewDataState) -> str:
    labels = {
        ViewDataState.VERIFIED: ("✓ VERIFIED", "pill-verified"),
        ViewDataState.EMPTY: ("○ EMPTY", "pill-empty"),
        ViewDataState.STALE: ("⚠ STALE", "pill-stale"),
        ViewDataState.ERROR: ("✗ ERROR", "pill-error"),
        ViewDataState.LOADING: ("◌ LOADING", "pill-loading"),
    }
    text, css_class = labels[state]
    return f'<span class="pill {css_class}">{escape(text)}</span>'


def render_intelligence_observatory_html(snapshot: IntelligenceObservatorySnapshot) -> str:
    """Render the Stitch-ready WCAG 2.2 AA dark-first Intelligence Observatory UI."""
    tabs_html = []
    for view_id in ObservatoryViewId:
        payload = snapshot.views[view_id.value]
        active_cls = " tab-active" if view_id == snapshot.active_view else ""
        tabs_html.append(
            f'<a class="tab{active_cls}" href="?view={escape(view_id.value)}" '
            f'data-view="{escape(view_id.value)}">'
            f"{escape(payload.title)} {_state_badge_html(payload.meta.state)}"
            f"</a>"
        )

    active_payload = snapshot.views[snapshot.active_view.value]
    verified_count = sum(
        1 for v in snapshot.views.values() if v.meta.state == ViewDataState.VERIFIED
    )
    error_count = sum(
        1 for v in snapshot.views.values() if v.meta.state == ViewDataState.ERROR
    )
    stale_count = sum(
        1 for v in snapshot.views.values() if v.meta.state == ViewDataState.STALE
    )

    if active_payload.meta.state == ViewDataState.ERROR:
        active_body = (
            f'<div class="callout callout-error" role="alert">'
            f"<strong>Backend Error ({escape(active_payload.meta.source_service)}):</strong> "
            f"{escape(active_payload.meta.error_message or 'Unknown error')}"
            f"</div>"
        )
    elif active_payload.meta.state == ViewDataState.LOADING:
        active_body = (
            '<div class="callout callout-loading" aria-live="polite">'
            "Loading live telemetry from backend service..."
            "</div>"
        )
    elif active_payload.meta.state == ViewDataState.EMPTY:
        active_body = (
            '<div class="callout callout-empty">'
            f"No live records reported by <code>{escape(active_payload.meta.source_service)}</code>. "
            "No mock telemetry is substituted."
            "</div>"
        )
    else:
        rows = []
        for idx, item in enumerate(active_payload.items[:25], start=1):
            preview = ", ".join(
                f"{escape(str(k))}: {escape(str(v))}" for k, v in list(item.items())[:5]
            )
            rows.append(f"<tr><td>{idx}</td><td><code>{preview}</code></td></tr>")
        stale_banner = (
            '<div class="callout callout-stale">Data is stale; refresh backend telemetry.</div>'
            if active_payload.meta.state == ViewDataState.STALE
            else ""
        )
        active_body = (
            f"{stale_banner}"
            '<table class="data-table"><thead><tr><th>#</th><th>Record</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>"
        )

    assignment_rows = []
    for task in snapshot.task_assignments:
        pause_btn = (
            f'<button class="btn" data-action="pause" data-task="{escape(task.task_id)}">Pause</button>'
            if task.can_pause
            else '<span class="muted">—</span>'
        )
        cancel_btn = (
            f'<button class="btn btn-danger" data-action="cancel" data-task="{escape(task.task_id)}">Cancel</button>'
            if task.can_cancel
            else '<span class="muted">—</span>'
        )
        assignment_rows.append(
            "<tr>"
            f"<td><code>{escape(task.task_id)}</code></td>"
            f"<td>{escape(task.agent_id)} ({escape(task.role)})</td>"
            f"<td>{escape(task.task_title)}</td>"
            f"<td><code>{escape(task.model_id or 'unassigned')}</code></td>"
            f"<td><code>{escape(task.status)}</code></td>"
            f"<td>{pause_btn} {cancel_btn}</td>"
            "</tr>"
        )
    if not assignment_rows:
        assignment_rows.append(
            '<tr><td colspan="6" class="muted">No active task/model assignments recorded.</td></tr>'
        )

    l3_chips = "".join(
        f'<span class="chip">{escape(cap)}</span>' for cap in snapshot.l3_capabilities
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR — Intelligence Observatory (PR IA-22)</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-sidebar: #101215;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f3f4f6;
      --text-muted: #9ca3af;
      --accent: #315c4b;
      --accent-hover: #3d725d;
      --sky: #06b6d4;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 14px;
      line-height: 1.5;
    }}
    code {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }}
    .skip-link {{ position: absolute; left: -9999px; }}
    .skip-link:focus {{ left: 16px; top: 12px; background: var(--accent); color: #fff; padding: 6px 12px; border-radius: 6px; z-index: 100; }}
    header {{
      background: var(--bg-sidebar);
      border-bottom: 1px solid var(--border-subtle);
      min-height: 58px;
      padding: 12px 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
    }}
    .brand {{ font-size: 16px; font-weight: 600; }}
    .nav-links a {{ color: var(--text-muted); text-decoration: none; margin-left: 16px; font-size: 13px; }}
    .nav-links a:hover, .nav-links a:focus-visible {{ color: var(--text-primary); outline: 2px solid var(--sky); outline-offset: 2px; }}
    .container {{ max-width: 1280px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 12px; }}
    .card {{ background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: 12px; padding: 18px; }}
    .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-muted); }}
    .kpi-value {{ font-family: "JetBrains Mono", monospace; font-size: 22px; font-weight: 600; margin-top: 4px; }}
    .tabbar {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .tab {{
      display: inline-flex; align-items: center; gap: 6px;
      padding: 6px 12px; border-radius: 8px; text-decoration: none;
      background: var(--bg-surface); border: 1px solid var(--border-subtle);
      color: var(--text-primary); font-size: 12.5px;
    }}
    .tab:focus-visible {{ outline: 2px solid var(--sky); outline-offset: 2px; }}
    .tab-active {{ background: var(--accent); border-color: var(--accent-hover); }}
    .pill {{ padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }}
    .pill-verified {{ background: rgba(16,185,129,0.18); color: var(--emerald); }}
    .pill-empty {{ background: rgba(156,163,175,0.15); color: var(--text-muted); }}
    .pill-stale {{ background: rgba(217,119,6,0.2); color: var(--amber); }}
    .pill-error {{ background: rgba(244,63,94,0.2); color: var(--rose); }}
    .pill-loading {{ background: rgba(6,182,212,0.2); color: var(--sky); }}
    .callout {{ padding: 14px 16px; border-radius: 8px; background: var(--bg-elevated); margin-bottom: 12px; }}
    .callout-error {{ border-left: 4px solid var(--rose); }}
    .callout-stale {{ border-left: 4px solid var(--amber); }}
    .callout-loading {{ border-left: 4px solid var(--sky); }}
    .callout-empty {{ border-left: 4px solid var(--border-strong); color: var(--text-muted); }}
    .data-table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
    .data-table th, .data-table td {{ padding: 8px 10px; border-bottom: 1px solid var(--border-subtle); text-align: left; }}
    .data-table th {{ font-size: 11px; text-transform: uppercase; color: var(--text-muted); }}
    .btn {{ background: var(--bg-elevated); color: var(--text-primary); border: 1px solid var(--border-strong); border-radius: 6px; padding: 4px 10px; cursor: pointer; font-size: 12px; }}
    .btn-danger {{ border-color: var(--rose); color: var(--rose); }}
    .muted {{ color: var(--text-muted); }}
    .chips {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .chip {{ background: var(--bg-elevated); border: 1px solid var(--border-subtle); border-radius: 8px; padding: 4px 10px; font-family: "JetBrains Mono", monospace; font-size: 11px; }}
    @media (max-width: 768px) {{ .container {{ padding: 14px; }} header {{ flex-direction: column; align-items: flex-start; }} }}
    @media (prefers-reduced-motion: reduce) {{ * {{ transition: none !important; animation: none !important; }} }}
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header>
    <div class="brand">ENVIOR · Intelligence Observatory</div>
    <nav class="nav-links" aria-label="ENVIOR Primary Navigation">
      <a href="/api/v1/ux/home/ui">Home</a>
      <a href="/api/v1/ux/observatory/ui">Observatory</a>
      <a href="/api/v1/ux/intelligence-observatory/ui" aria-current="page">Intelligence Observatory</a>
      <a href="/api/v1/ux/migration-completion/ui">Migration</a>
    </nav>
  </header>
  <main id="main-content" class="container">
    <section class="kpi-grid" aria-label="Observatory Summary">
      <div class="card"><div class="kpi-label">Total Views</div><div class="kpi-value">{len(snapshot.views)}</div></div>
      <div class="card"><div class="kpi-label">Verified Live</div><div class="kpi-value">{verified_count}</div></div>
      <div class="card"><div class="kpi-label">Stale Views</div><div class="kpi-value">{stale_count}</div></div>
      <div class="card"><div class="kpi-label">Error Views</div><div class="kpi-value">{error_count}</div></div>
      <div class="card"><div class="kpi-label">Mock Telemetry</div><div class="kpi-value">0</div></div>
    </section>

    <nav class="tabbar" aria-label="Intelligence Observatory Views">
      {''.join(tabs_html)}
    </nav>

    <section class="card" aria-live="polite">
      <h2>{escape(active_payload.title)} {_state_badge_html(active_payload.meta.state)}</h2>
      <p class="muted">{escape(active_payload.description)} · Source: <code>{escape(active_payload.meta.source_service)}</code></p>
      {active_body}
    </section>

    <section class="card">
      <h2>Task &amp; Model Assignments</h2>
      <table class="data-table">
        <thead>
          <tr><th>Task ID</th><th>Agent</th><th>Task</th><th>Model</th><th>Status</th><th>Controls</th></tr>
        </thead>
        <tbody>{''.join(assignment_rows)}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>L3-Verified ENVIOR Capabilities</h2>
      <div class="chips">{l3_chips}</div>
    </section>
  </main>
</body>
</html>"""
