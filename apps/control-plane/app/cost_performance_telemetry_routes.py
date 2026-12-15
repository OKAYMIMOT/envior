"""FastAPI Control Plane API & UI routes for P7-06 End-to-End Cost & Performance Telemetry."""

from __future__ import annotations

from typing import Annotated

from app.auth import require_permission
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from packages.common_models.cost_performance_telemetry import (
    AttributionReport,
    BudgetEvaluation,
    BudgetPolicy,
    CostCategory,
    CostPerformanceEvent,
    CostQualityDashboard,
)
from packages.common_models.rbac import Permission, Role
from workers.intelligence.cost_performance_telemetry import (
    CostPerformanceTelemetryService,
)

router = APIRouter(tags=["cost-performance-telemetry"])

_SERVICE = CostPerformanceTelemetryService()

ReadRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_READ))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def get_cost_telemetry_service() -> CostPerformanceTelemetryService:
    """Return the active in-process CostPerformanceTelemetryService."""
    return _SERVICE


def reset_cost_telemetry_service() -> CostPerformanceTelemetryService:
    """Reset the in-process CostPerformanceTelemetryService (used in tests)."""
    global _SERVICE
    _SERVICE = CostPerformanceTelemetryService()
    return _SERVICE


class EventRecordResponse(BaseModel):
    event: CostPerformanceEvent
    budget_evaluation: BudgetEvaluation


class BudgetCheckRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    task_id: str = Field(min_length=1, max_length=128)
    estimated_spend_usd: float = Field(default=0.0, ge=0.0)
    estimated_tokens: int = Field(default=0, ge=0)
    estimated_requests: int = Field(default=1, ge=0)


@router.post(
    "/api/v1/cost-telemetry/events",
    response_model=EventRecordResponse,
    status_code=status.HTTP_201_CREATED,
)
def record_cost_event(
    payload: CostPerformanceEvent,
    _role: WriteRole,
) -> EventRecordResponse:
    """Record a cost/performance event with automatic secret/prompt redaction and budget evaluation."""
    try:
        sanitized, evaluation = get_cost_telemetry_service().record_event(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return EventRecordResponse(event=sanitized, budget_evaluation=evaluation)


@router.get(
    "/api/v1/cost-telemetry/events",
    response_model=list[CostPerformanceEvent],
)
def list_cost_events(
    _role: ReadRole,
    project_id: str | None = Query(default=None),
    workflow_id: str | None = Query(default=None),
    task_id: str | None = Query(default=None),
    category: CostCategory | None = Query(default=None),
) -> list[CostPerformanceEvent]:
    """List redacted cost/performance events filtered by project, workflow, task, or category."""
    return get_cost_telemetry_service().list_events(
        project_id=project_id,
        workflow_id=workflow_id,
        task_id=task_id,
        category=category,
    )


@router.put(
    "/api/v1/cost-telemetry/budgets",
    response_model=BudgetPolicy,
)
def upsert_budget_policy(
    policy: BudgetPolicy,
    _role: WriteRole,
) -> BudgetPolicy:
    """Create or update a per-project, per-task, or global budget policy."""
    try:
        return get_cost_telemetry_service().set_budget_policy(policy)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@router.post(
    "/api/v1/cost-telemetry/budgets/check",
    response_model=BudgetEvaluation,
)
def check_budget_policy(
    payload: BudgetCheckRequest,
    _role: ReadRole,
) -> BudgetEvaluation:
    """Pre-flight check whether an estimated operation fits within active budgets."""
    return get_cost_telemetry_service().check_budget(
        task_id=payload.task_id,
        project_id=payload.project_id,
        estimated_spend_usd=payload.estimated_spend_usd,
        estimated_tokens=payload.estimated_tokens,
        estimated_requests=payload.estimated_requests,
    )


@router.get(
    "/api/v1/cost-telemetry/attribution",
    response_model=AttributionReport,
)
def get_cost_attribution(
    _role: ReadRole,
    project_id: str | None = Query(default=None),
    workflow_id: str | None = Query(default=None),
    task_id: str | None = Query(default=None),
) -> AttributionReport:
    """Return cost, latency, retry, estimate-vs-actual, and verified-outcome attribution."""
    return get_cost_telemetry_service().get_attribution(
        project_id=project_id,
        workflow_id=workflow_id,
        task_id=task_id,
    )


@router.get(
    "/api/v1/cost-telemetry/dashboard",
    response_model=CostQualityDashboard,
)
def get_cost_quality_dashboard(
    _role: ReadRole,
    project_id: str | None = Query(default=None),
) -> CostQualityDashboard:
    """Return the full end-to-end cost & quality dashboard payload."""
    return get_cost_telemetry_service().get_dashboard(project_id=project_id)


@router.get("/ui/cost-telemetry", response_class=HTMLResponse, include_in_schema=False)
def cost_telemetry_ui() -> HTMLResponse:
    """Serve the ENVIOR Cost & Performance Telemetry Dashboard (P7-06)."""
    html = """<!doctype html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR — Cost &amp; Performance Telemetry</title>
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
      --font-sans: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: var(--font-sans);
      font-size: 14px;
      line-height: 1.5;
      min-height: 100vh;
    }
    header {
      height: 58px;
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 24px;
      position: sticky;
      top: 0;
      z-index: 10;
    }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 14px; letter-spacing: 0.03em; }
    .logo {
      width: 28px; height: 28px; border-radius: 8px;
      background: var(--accent); color: #ffffff;
      display: inline-flex; align-items: center; justify-content: center; font-weight: 800;
    }
    .pill {
      display: inline-flex; align-items: center; gap: 6px;
      padding: 3px 10px; border-radius: 999px; font-size: 11px; font-weight: 600;
      font-family: var(--font-mono);
      background: rgba(6, 182, 212, 0.16); color: var(--sky); border: 1px solid rgba(6, 182, 212, 0.3);
    }
    .actions { display: flex; gap: 10px; align-items: center; }
    .btn {
      background: var(--bg-elevated); color: var(--text-primary);
      border: 1px solid var(--border-strong); border-radius: 8px;
      padding: 6px 12px; font-size: 12px; font-weight: 600; cursor: pointer;
      text-decoration: none;
    }
    .btn.primary { background: var(--accent); border-color: var(--accent); color: #ffffff; }
    .btn.primary:hover { background: var(--accent-hover); }
    main { max-width: 1280px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }
    h1 { font-size: 20px; font-weight: 700; }
    .sub { color: var(--text-secondary); font-size: 13px; margin-top: 2px; }
    .kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; }
    .split-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 16px; }
    .card {
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }
    .card h2 { font-size: 14px; font-weight: 600; margin-bottom: 12px; color: var(--text-primary); }
    .kpi-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-secondary); }
    .kpi-value { font-size: 24px; font-weight: 700; font-family: var(--font-mono); margin-top: 6px; }
    .kpi-meta { font-size: 12px; color: var(--text-muted); margin-top: 4px; font-family: var(--font-mono); }
    table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
    th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border-subtle); }
    th { color: var(--text-secondary); font-weight: 600; font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; }
    td.mono { font-family: var(--font-mono); }
    .badge-ok { color: var(--emerald); }
    .badge-warn { color: var(--amber); }
    .badge-err { color: var(--rose); }
    .empty { color: var(--text-muted); font-size: 13px; padding: 12px 0; }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span class="logo">E</span>
      <span>ENVIOR · Cost &amp; Performance Telemetry</span>
      <span class="pill" id="provenance-pill">redacted · zero fabricated data</span>
    </div>
    <div class="actions">
      <button class="btn primary" id="refresh-btn" type="button">Refresh</button>
      <a class="btn" href="/api/v1/cost-telemetry/dashboard">Raw JSON</a>
      <a class="btn" href="/">Foundry Overview</a>
    </div>
  </header>
  <main id="main-content">
    <section>
      <h1>Cost per Verified Outcome &amp; Performance Telemetry</h1>
      <p class="sub" id="status-line">Live attribution across model, API, compute, sandbox, storage, and human review costs.</p>
    </section>
    <section class="kpi-grid" id="kpi-grid" aria-label="Key telemetry metrics"></section>
    <section class="split-grid">
      <div class="card">
        <h2>Cost Breakdown by Category</h2>
        <div id="category-table"></div>
      </div>
      <div class="card">
        <h2>Budget Policies &amp; Overrun Status</h2>
        <div id="budget-table"></div>
      </div>
    </section>
    <section class="card">
      <h2>Project &amp; Workflow Attribution</h2>
      <div id="workflow-table"></div>
    </section>
  </main>
  <script>
    const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
    const usd = v => v == null ? "—" : "$" + Number(v).toFixed(4);
    async function loadDashboard() {
      const resp = await fetch("/api/v1/cost-telemetry/dashboard");
      const data = await resp.json();
      const s = data.summary || {};
      const lr = s.latency_retries || {};
      const ec = s.estimate_comparison || {};
      document.getElementById("status-line").textContent =
        "Generated " + data.generated_at + " · redaction_enforced=" + data.redaction_enforced + " · events=" + (s.total_events || 0);
      const kpis = [
        ["Total Spend", usd(s.total_actual_cost_usd || 0), (s.total_events || 0) + " events"],
        ["Cost / Verified Outcome", usd(s.cost_per_verified_outcome_usd), (s.verified_outcomes || 0) + " verified"],
        ["Estimate vs Actual", ec.variance_usd != null ? usd(ec.variance_usd) : "—", ec.variance_pct != null ? ec.variance_pct + "% variance" : "no estimates"],
        ["P95 Latency", (lr.p95_latency_ms || 0) + " ms", "avg " + (lr.avg_latency_ms || 0) + " ms"],
        ["Retries", String(lr.total_retries || 0), "rate " + Math.round((lr.retry_rate || 0) * 100) + "%"],
        ["Avg Quality", s.avg_accepted_quality != null ? (s.avg_accepted_quality * 100).toFixed(1) + "%" : "—", "rework " + Math.round((s.rework_rate || 0) * 100) + "%"],
      ];
      document.getElementById("kpi-grid").innerHTML = kpis.map(([k, v, m]) =>
        `<div class="card"><div class="kpi-label">${esc(k)}</div><div class="kpi-value">${esc(v)}</div><div class="kpi-meta">${esc(m)}</div></div>`
      ).join("");

      const cats = s.by_category || [];
      document.getElementById("category-table").innerHTML = cats.length
        ? `<table><thead><tr><th>Category</th><th>Events</th><th>Actual</th><th>Share</th><th>Avg ms</th><th>Retries</th></tr></thead><tbody>` +
          cats.map(c => `<tr><td class="mono">${esc(c.category)}</td><td class="mono">${c.event_count}</td><td class="mono">${usd(c.actual_cost_usd)}</td><td class="mono">${Math.round(c.share_of_total_cost * 100)}%</td><td class="mono">${c.avg_latency_ms}</td><td class="mono">${c.total_retries}</td></tr>`).join("") +
          `</tbody></table>`
        : `<p class="empty">No telemetry events recorded yet.</p>`;

      const budgets = data.budget_statuses || [];
      document.getElementById("budget-table").innerHTML = budgets.length
        ? `<table><thead><tr><th>Scope</th><th>Target</th><th>Spend / Max</th><th>Action</th><th>State</th></tr></thead><tbody>` +
          budgets.map(b => `<tr><td class="mono">${esc(b.scope)}</td><td class="mono">${esc(b.scope_id)}</td><td class="mono">${usd(b.spend_usd)} / ${usd(b.max_spend_usd)}</td><td class="mono">${esc(b.overrun_action)}</td><td class="mono ${b.exceeded ? 'badge-err' : 'badge-ok'}">${b.exceeded ? 'EXCEEDED' : 'OK'}</td></tr>`).join("") +
          `</tbody></table>`
        : `<p class="empty">No budget policies configured yet.</p>`;

      const wfs = data.workflows || [];
      document.getElementById("workflow-table").innerHTML = wfs.length
        ? `<table><thead><tr><th>Project</th><th>Workflow</th><th>Events</th><th>Actual Spend</th><th>Verified</th><th>Cost / Verified</th><th>P95 ms</th></tr></thead><tbody>` +
          wfs.map(w => `<tr><td class="mono">${esc(w.project_id)}</td><td class="mono">${esc(w.workflow_id)}</td><td class="mono">${w.total_events}</td><td class="mono">${usd(w.total_actual_cost_usd)}</td><td class="mono">${w.verified_outcomes}</td><td class="mono">${usd(w.cost_per_verified_outcome_usd)}</td><td class="mono">${(w.latency_retries || {}).p95_latency_ms || 0}</td></tr>`).join("") +
          `</tbody></table>`
        : `<p class="empty">No project/workflow attribution records yet.</p>`;
    }
    document.getElementById("refresh-btn").addEventListener("click", loadDashboard);
    loadDashboard();
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)
