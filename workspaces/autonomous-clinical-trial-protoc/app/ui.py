"""Embeddable dark-mode Workbench UI for autonomous-clinical-trial-protoc.

Implements PR 3.1:
- Responsive dark-mode Workbench UI served at `/` and `/ui`
- Live metrics (signals, discrepancies, critical/high count, wired L3 capabilities)
- Interactive signal ingestion form (EDC, eTMF, Lab connectors + synthetic fallback)
- Discrepancy queue with severity badges and one-click triage actions
- Product Viewer embeddability headers (CSP frame-ancestors + Private Network Access)
"""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.config import Settings

FRAME_ANCESTORS_CSP = "frame-ancestors * 'self' http://localhost:* https://*.enviorlab.app"

UI_EMBED_HEADERS: dict[str, str] = {
    "Content-Security-Policy": FRAME_ANCESTORS_CSP,
    "Access-Control-Allow-Private-Network": "true",
    "Cache-Control": "no-store",
}


def render_workbench_html(settings: Settings) -> str:
    """Render the self-contained dark-mode Workbench HTML page."""
    title = escape(settings.display_name)
    service = escape(settings.service_name)
    version = escape(settings.version)
    api_prefix = escape(settings.api_prefix)
    default_tenant = escape(settings.default_tenant_id)
    cap_count = len(settings.wired_capabilities)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title}</title>
  <style>
    :root {{
      --bg-canvas: #0b0f17;
      --bg-surface: #111827;
      --bg-elevated: #1a2234;
      --border-subtle: #263248;
      --text-primary: #f1f5f9;
      --text-secondary: #94a3b8;
      --accent-primary: #38bdf8;
      --accent-hover: #0ea5e9;
      --sev-critical: #ef4444;
      --sev-high: #f97316;
      --sev-medium: #eab308;
      --sev-low: #22c55e;
      --radius-md: 10px;
      --radius-sm: 6px;
      --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: var(--font-sans);
      line-height: 1.5;
      min-height: 100vh;
    }}
    header {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 16px 24px;
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
    }}
    .brand h1 {{ font-size: 1.05rem; font-weight: 600; letter-spacing: -0.01em; }}
    .brand p {{ font-size: 0.78rem; color: var(--text-secondary); font-family: var(--font-mono); }}
    .header-controls {{ display: flex; align-items: center; gap: 10px; }}
    .badge {{
      display: inline-flex;
      align-items: center;
      padding: 3px 10px;
      border-radius: 999px;
      font-size: 0.72rem;
      font-weight: 600;
      background: rgba(56, 189, 248, 0.14);
      color: var(--accent-primary);
      border: 1px solid rgba(56, 189, 248, 0.3);
    }}
    main {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 20px 24px 40px;
      display: grid;
      gap: 20px;
    }}
    .metrics-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
      gap: 14px;
    }}
    .metric-card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-md);
      padding: 16px;
    }}
    .metric-label {{ font-size: 0.75rem; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 0.04em; }}
    .metric-value {{ font-size: 1.65rem; font-weight: 700; margin-top: 4px; font-family: var(--font-mono); }}
    .workspace-grid {{
      display: grid;
      grid-template-columns: minmax(290px, 360px) 1fr;
      gap: 20px;
      align-items: start;
    }}
    @media (max-width: 900px) {{
      .workspace-grid {{ grid-template-columns: 1fr; }}
    }}
    .panel {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-md);
      padding: 18px;
    }}
    .panel h2 {{ font-size: 0.95rem; font-weight: 600; margin-bottom: 12px; }}
    .field {{ margin-bottom: 12px; }}
    .field label {{ display: block; font-size: 0.78rem; color: var(--text-secondary); margin-bottom: 4px; }}
    input, select, textarea {{
      width: 100%;
      background: var(--bg-elevated);
      color: var(--text-primary);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-sm);
      padding: 8px 10px;
      font-size: 0.85rem;
      font-family: var(--font-sans);
    }}
    .btn-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }}
    button {{
      cursor: pointer;
      border: 1px solid transparent;
      border-radius: var(--radius-sm);
      padding: 8px 14px;
      font-size: 0.82rem;
      font-weight: 600;
      transition: background 0.15s ease, border-color 0.15s ease;
    }}
    .btn-primary {{ background: var(--accent-primary); color: #082f49; }}
    .btn-primary:hover {{ background: var(--accent-hover); }}
    .btn-secondary {{
      background: var(--bg-elevated);
      color: var(--text-primary);
      border-color: var(--border-subtle);
    }}
    .btn-secondary:hover {{ border-color: var(--accent-primary); }}
    .btn-xs {{ padding: 4px 9px; font-size: 0.74rem; }}
    .queue-list {{ display: grid; gap: 10px; }}
    .disc-card {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-sm);
      padding: 12px 14px;
      display: grid;
      gap: 6px;
    }}
    .disc-head {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }}
    .disc-title {{ font-size: 0.88rem; font-weight: 600; }}
    .disc-meta {{ font-size: 0.76rem; color: var(--text-secondary); font-family: var(--font-mono); }}
    .sev-pill {{
      font-size: 0.7rem;
      font-weight: 700;
      text-transform: uppercase;
      padding: 2px 8px;
      border-radius: 999px;
      color: #0b0f17;
    }}
    .sev-critical {{ background: var(--sev-critical); color: #fff; }}
    .sev-high {{ background: var(--sev-high); }}
    .sev-medium {{ background: var(--sev-medium); }}
    .sev-low {{ background: var(--sev-low); }}
    .status-msg {{
      margin-top: 10px;
      font-size: 0.78rem;
      color: var(--text-secondary);
      min-height: 1.2em;
    }}
    .empty-state {{
      text-align: center;
      padding: 28px 16px;
      color: var(--text-secondary);
      font-size: 0.85rem;
      border: 1px dashed var(--border-subtle);
      border-radius: var(--radius-sm);
    }}
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <h1>{title}</h1>
      <p>{service} &middot; v{version} &middot; Workbench UI</p>
    </div>
    <div class="header-controls">
      <span class="badge" id="cap-badge">L3 Capabilities: {cap_count}</span>
      <button type="button" class="btn-secondary" id="refresh-btn">Refresh</button>
    </div>
  </header>

  <main>
    <section class="metrics-grid" aria-label="Live Compliance Metrics">
      <div class="metric-card">
        <div class="metric-label">Ingested Signals</div>
        <div class="metric-value" id="metric-signals">0</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Open Discrepancies</div>
        <div class="metric-value" id="metric-open">0</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Critical / High</div>
        <div class="metric-value" id="metric-critical">0</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Triaged / Resolved</div>
        <div class="metric-value" id="metric-resolved">0</div>
      </div>
    </section>

    <section class="workspace-grid">
      <div class="panel">
        <h2>Signal Ingestion</h2>
        <form id="ingest-form">
          <div class="field">
            <label for="tenant-id">Tenant ID</label>
            <input id="tenant-id" name="tenant_id" value="{default_tenant}" required />
          </div>
          <div class="field">
            <label for="connector">Connector Source</label>
            <select id="connector" name="connector">
              <option value="edc">EDC (Electronic Data Capture)</option>
              <option value="etmf">eTMF (Trial Master File)</option>
              <option value="lab">Central Lab Feed</option>
            </select>
          </div>
          <div class="field">
            <label for="trial-id">Trial ID (optional)</label>
            <input id="trial-id" name="trial_id" placeholder="NCT-2026-001" />
          </div>
          <div class="btn-row">
            <button type="submit" class="btn-primary">Ingest &amp; Analyze</button>
            <button type="button" class="btn-secondary" id="analyze-only-btn">Run Engine</button>
          </div>
          <div class="status-msg" id="ingest-status" role="status"></div>
        </form>
      </div>

      <div class="panel">
        <h2>Discrepancy Queue &amp; One-Click Triage</h2>
        <div class="queue-list" id="discrepancy-queue">
          <div class="empty-state">No protocol discrepancies loaded yet. Ingest signals to begin.</div>
        </div>
      </div>
    </section>
  </main>

  <script>
    const API = "{api_prefix}";
    const els = {{
      tenant: document.getElementById("tenant-id"),
      connector: document.getElementById("connector"),
      trialId: document.getElementById("trial-id"),
      status: document.getElementById("ingest-status"),
      queue: document.getElementById("discrepancy-queue"),
      mSignals: document.getElementById("metric-signals"),
      mOpen: document.getElementById("metric-open"),
      mCritical: document.getElementById("metric-critical"),
      mResolved: document.getElementById("metric-resolved"),
    }};

    async function refreshDashboard() {{
      const tid = encodeURIComponent(els.tenant.value.trim() || "{default_tenant}");
      try {{
        const [sigRes, discRes] = await Promise.all([
          fetch(`${{API}}/signals?tenant_id=${{tid}}`),
          fetch(`${{API}}/discrepancies?tenant_id=${{tid}}`),
        ]);
        const sigData = await sigRes.json();
        const discData = await discRes.json();
        const items = discData.items || [];

        els.mSignals.textContent = sigData.count ?? 0;
        els.mOpen.textContent = items.filter((d) => d.status === "open").length;
        els.mCritical.textContent = items.filter((d) => d.severity === "critical" || d.severity === "high").length;
        els.mResolved.textContent = items.filter((d) => d.status === "triaged" || d.status === "resolved").length;
        renderQueue(items);
      }} catch (err) {{
        els.status.textContent = `Refresh failed: ${{err.message}}`;
      }}
    }}

    function renderQueue(items) {{
      if (!items.length) {{
        els.queue.innerHTML = '<div class="empty-state">No protocol discrepancies detected for this tenant.</div>';
        return;
      }}
      els.queue.innerHTML = items.map((d) => `
        <article class="disc-card" data-id="${{d.id}}">
          <div class="disc-head">
            <span class="disc-title">${{d.title}}</span>
            <span class="sev-pill sev-${{d.severity}}">${{d.severity}}</span>
          </div>
          <div class="disc-meta">${{d.id}} &middot; ${{d.category}} &middot; score=${{Number(d.root_cause_score).toFixed(2)}} &middot; status=${{d.status}}</div>
          <p style="font-size:0.8rem;color:var(--text-secondary)">${{d.recommended_remediation}}</p>
          <div class="btn-row">
            <button type="button" class="btn-primary btn-xs" onclick="triageItem('${{d.id}}', 'escalate_capa', 'triaged')">Escalate CAPA</button>
            <button type="button" class="btn-secondary btn-xs" onclick="triageItem('${{d.id}}', 'mark_resolved', 'resolved')">Resolve</button>
            <button type="button" class="btn-secondary btn-xs" onclick="triageItem('${{d.id}}', 'dismiss_deviation', 'dismissed')">Dismiss</button>
          </div>
        </article>
      `).join("");
    }}

    async function triageItem(discrepancyId, actionType, newStatus) {{
      const tenantId = els.tenant.value.trim() || "{default_tenant}";
      els.status.textContent = `Applying ${{actionType}} to ${{discrepancyId}}...`;
      try {{
        const res = await fetch(`${{API}}/discrepancies/${{encodeURIComponent(discrepancyId)}}/triage`, {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{
            tenant_id: tenantId,
            action_type: actionType,
            status: newStatus,
            actor: "workbench-operator",
            rationale: `One-click Workbench triage: ${{actionType}}`,
          }}),
        }});
        if (!res.ok) throw new Error(`HTTP ${{res.status}}`);
        els.status.textContent = `Updated ${{discrepancyId}} -> ${{newStatus}}.`;
        await refreshDashboard();
      }} catch (err) {{
        els.status.textContent = `Triage failed: ${{err.message}}`;
      }}
    }}

    document.getElementById("ingest-form").addEventListener("submit", async (e) => {{
      e.preventDefault();
      const tenantId = els.tenant.value.trim() || "{default_tenant}";
      const connector = els.connector.value;
      const trialId = els.trialId.value.trim() || null;
      els.status.textContent = "Ingesting signals and running discrepancy engine...";
      try {{
        const ingRes = await fetch(`${{API}}/signals/ingest`, {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{
            tenant_id: tenantId,
            connector,
            trial_id: trialId,
            use_synthetic_fallback: true,
          }}),
        }});
        if (!ingRes.ok) throw new Error(`Ingest HTTP ${{ingRes.status}}`);
        const anRes = await fetch(`${{API}}/discrepancies/analyze`, {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ tenant_id: tenantId, auto_triage: true, persist: true }}),
        }});
        if (!anRes.ok) throw new Error(`Analyze HTTP ${{anRes.status}}`);
        const anData = await anRes.json();
        els.status.textContent = `Analyzed ${{anData.signals_analyzed}} signals; detected ${{anData.discrepancies_detected}} discrepancies.`;
        await refreshDashboard();
      }} catch (err) {{
        els.status.textContent = `Error: ${{err.message}}`;
      }}
    }});

    document.getElementById("analyze-only-btn").addEventListener("click", async () => {{
      const tenantId = els.tenant.value.trim() || "{default_tenant}";
      els.status.textContent = "Running discrepancy analysis...";
      const res = await fetch(`${{API}}/discrepancies/analyze`, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ tenant_id: tenantId, auto_triage: true, persist: true }}),
      }});
      const data = await res.json();
      els.status.textContent = `Analyzed ${{data.signals_analyzed}} signals; detected ${{data.discrepancies_detected}} discrepancies.`;
      await refreshDashboard();
    }});

    document.getElementById("refresh-btn").addEventListener("click", refreshDashboard);
    refreshDashboard();
  </script>
</body>
</html>
"""


def create_ui_router(settings: Settings) -> APIRouter:
    """Create the FastAPI router exposing `/` and `/ui` with embeddable headers."""
    router = APIRouter(tags=["ui"])
    html_body = render_workbench_html(settings)

    @router.get("/", response_class=HTMLResponse, include_in_schema=False)
    def workbench_root() -> HTMLResponse:
        return HTMLResponse(content=html_body, headers=UI_EMBED_HEADERS)

    @router.get("/ui", response_class=HTMLResponse, include_in_schema=False)
    def workbench_ui() -> HTMLResponse:
        return HTMLResponse(content=html_body, headers=UI_EMBED_HEADERS)

    return router
