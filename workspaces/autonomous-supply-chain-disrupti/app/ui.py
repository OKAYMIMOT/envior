"""Embeddable dark-mode Workbench UI router for autonomous-supply-chain-disrupti."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

CSP_FRAME_ANCESTORS = "frame-ancestors *"


def _build_workbench_html(service_title: str, service_name: str, version: str) -> str:
    """Render the self-contained dark-mode Workbench UI HTML."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{service_title} — Workbench</title>
  <style>
    :root {{
      --bg-canvas: #0b0f17;
      --bg-surface: #121826;
      --bg-elevated: #1a2234;
      --border-subtle: #253047;
      --text-primary: #f1f5f9;
      --text-secondary: #94a3b8;
      --accent-primary: #38bdf8;
      --accent-hover: #0ea5e9;
      --status-critical: #ef4444;
      --status-high: #f97316;
      --status-medium: #eab308;
      --status-low: #22c55e;
      --radius-sm: 6px;
      --radius-md: 10px;
      --radius-lg: 14px;
      --space-xs: 4px;
      --space-sm: 8px;
      --space-md: 16px;
      --space-lg: 24px;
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
      gap: var(--space-md);
      padding: var(--space-md) var(--space-lg);
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
    }}

    .brand h1 {{
      font-size: 1.125rem;
      font-weight: 600;
      letter-spacing: -0.01em;
    }}

    .brand p {{
      font-size: 0.8rem;
      color: var(--text-secondary);
      font-family: var(--font-mono);
    }}

    .tenant-bar {{
      display: flex;
      align-items: center;
      gap: var(--space-sm);
    }}

    .tenant-bar input {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      color: var(--text-primary);
      padding: 6px 10px;
      border-radius: var(--radius-sm);
      font-family: var(--font-mono);
      font-size: 0.85rem;
      width: 160px;
    }}

    main {{
      max-width: 1280px;
      margin: 0 auto;
      padding: var(--space-lg);
      display: grid;
      gap: var(--space-lg);
    }}

    .metrics-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: var(--space-md);
    }}

    .metric-card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-md);
      padding: var(--space-md);
    }}

    .metric-label {{
      font-size: 0.75rem;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--text-secondary);
    }}

    .metric-value {{
      font-size: 1.75rem;
      font-weight: 700;
      margin-top: var(--space-xs);
      font-family: var(--font-mono);
    }}

    .workspace-grid {{
      display: grid;
      grid-template-columns: minmax(300px, 380px) 1fr;
      gap: var(--space-lg);
      align-items: start;
    }}

    @media (max-width: 900px) {{
      .workspace-grid {{
        grid-template-columns: 1fr;
      }}
    }}

    .panel {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-lg);
      padding: var(--space-lg);
    }}

    .panel h2 {{
      font-size: 1rem;
      font-weight: 600;
      margin-bottom: var(--space-md);
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}

    .form-group {{
      margin-bottom: var(--space-md);
    }}

    .form-group label {{
      display: block;
      font-size: 0.8rem;
      color: var(--text-secondary);
      margin-bottom: var(--space-xs);
    }}

    .form-group select,
    .form-group textarea,
    .form-group input[type="text"] {{
      width: 100%;
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      color: var(--text-primary);
      border-radius: var(--radius-sm);
      padding: 8px 10px;
      font-family: var(--font-mono);
      font-size: 0.82rem;
    }}

    .checkbox-row {{
      display: flex;
      align-items: center;
      gap: var(--space-sm);
      font-size: 0.85rem;
      color: var(--text-secondary);
      margin-bottom: var(--space-md);
    }}

    .btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      padding: 8px 14px;
      border-radius: var(--radius-sm);
      border: 1px solid transparent;
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
      transition: background 0.15s ease;
    }}

    .btn-primary {{
      background: var(--accent-primary);
      color: #0b0f17;
    }}

    .btn-primary:hover {{
      background: var(--accent-hover);
    }}

    .btn-secondary {{
      background: var(--bg-elevated);
      color: var(--text-primary);
      border-color: var(--border-subtle);
    }}

    .btn-secondary:hover {{
      border-color: var(--accent-primary);
    }}

    .btn-sm {{
      padding: 4px 10px;
      font-size: 0.75rem;
    }}

    .btn-row {{
      display: flex;
      flex-wrap: wrap;
      gap: var(--space-sm);
    }}

    .status-banner {{
      margin-top: var(--space-md);
      font-size: 0.8rem;
      font-family: var(--font-mono);
      color: var(--accent-primary);
      min-height: 1.2em;
    }}

    .queue-list {{
      display: flex;
      flex-direction: column;
      gap: var(--space-md);
    }}

    .discrepancy-card {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-md);
      padding: var(--space-md);
      display: flex;
      flex-direction: column;
      gap: var(--space-sm);
    }}

    .card-header {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: var(--space-sm);
    }}

    .badge {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 0.72rem;
      font-weight: 700;
      text-transform: uppercase;
      font-family: var(--font-mono);
    }}

    .badge-critical {{ background: rgba(239, 68, 68, 0.2); color: var(--status-critical); }}
    .badge-high {{ background: rgba(249, 115, 22, 0.2); color: var(--status-high); }}
    .badge-medium {{ background: rgba(234, 179, 8, 0.2); color: var(--status-medium); }}
    .badge-low {{ background: rgba(34, 197, 94, 0.2); color: var(--status-low); }}

    .meta {{
      font-size: 0.78rem;
      color: var(--text-secondary);
      font-family: var(--font-mono);
    }}

    .empty-state {{
      color: var(--text-secondary);
      font-size: 0.9rem;
      padding: var(--space-lg);
      text-align: center;
      border: 1px dashed var(--border-subtle);
      border-radius: var(--radius-md);
    }}
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <h1>{service_title}</h1>
      <p>{service_name} &middot; v{version} &middot; Embeddable Workbench</p>
    </div>
    <div class="tenant-bar">
      <label for="tenantId" class="meta">Tenant:</label>
      <input id="tenantId" type="text" value="tenant-demo" aria-label="Tenant ID" />
      <button type="button" class="btn btn-secondary btn-sm" id="refreshBtn">Refresh</button>
    </div>
  </header>

  <main>
    <section class="metrics-grid" aria-label="Live Metrics">
      <div class="metric-card">
        <div class="metric-label">Service Status</div>
        <div class="metric-value" id="metricStatus">OK</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Ingested Signals</div>
        <div class="metric-value" id="metricSignals">0</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Open Discrepancies</div>
        <div class="metric-value" id="metricDiscrepancies">0</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Wired L3 Capabilities</div>
        <div class="metric-value" id="metricCapabilities">0</div>
      </div>
    </section>

    <section class="workspace-grid">
      <div class="panel" aria-label="Signal Ingestion Form">
        <h2>Signal Ingestion</h2>
        <form id="ingestForm">
          <div class="form-group">
            <label for="sourceSelect">Connector Source</label>
            <select id="sourceSelect">
              <option value="erp_po">erp_po (ERP Purchase Orders)</option>
              <option value="carrier_telemetry">carrier_telemetry (Carrier GPS/ETA)</option>
              <option value="vendor_portal">vendor_portal (Tier-1/2 Vendor Portal)</option>
            </select>
          </div>
          <label class="checkbox-row">
            <input type="checkbox" id="syntheticToggle" checked />
            Use deterministic synthetic fallback fixtures
          </label>
          <div class="form-group">
            <label for="recordsInput">Custom JSON Records (optional)</label>
            <textarea id="recordsInput" rows="4" placeholder='[{{"vendor_id": "V-100", "delay_hours": 36}}]'></textarea>
          </div>
          <div class="btn-row">
            <button type="submit" class="btn btn-primary">Ingest Signals</button>
            <button type="button" class="btn btn-secondary" id="analyzeBtn">Analyze Queue</button>
          </div>
          <div class="status-banner" id="formStatus" role="status"></div>
        </form>
      </div>

      <div class="panel" aria-label="Discrepancy Queue">
        <h2>
          <span>Discrepancy Queue</span>
          <span class="meta" id="queueSummary">0 items</span>
        </h2>
        <div id="discrepancyQueue" class="queue-list">
          <div class="empty-state">No discrepancies yet. Ingest signals and run analysis to populate the triage queue.</div>
        </div>
      </div>
    </section>
  </main>

  <script>
    const tenantInput = document.getElementById("tenantId");
    const statusEl = document.getElementById("formStatus");
    const queueEl = document.getElementById("discrepancyQueue");

    async function refreshAll() {{
      const tenant = encodeURIComponent(tenantInput.value.trim() || "tenant-demo");
      try {{
        const [healthRes, capsRes, sigRes, discRes] = await Promise.all([
          fetch("/health"),
          fetch("/api/v1/capabilities/wired"),
          fetch(`/api/v1/signals?tenant_id=${{tenant}}`),
          fetch(`/api/v1/discrepancies?tenant_id=${{tenant}}`),
        ]);
        if (healthRes.ok) {{
          const h = await healthRes.json();
          document.getElementById("metricStatus").textContent = (h.status || "ok").toUpperCase();
        }}
        if (capsRes.ok) {{
          const c = await capsRes.json();
          document.getElementById("metricCapabilities").textContent = String(c.count ?? 0);
        }}
        if (sigRes.ok) {{
          const s = await sigRes.json();
          document.getElementById("metricSignals").textContent = String(s.count ?? 0);
        }}
        if (discRes.ok) {{
          const d = await discRes.json();
          document.getElementById("metricDiscrepancies").textContent = String(d.count ?? 0);
          renderQueue(d.discrepancies || []);
        }}
      }} catch (err) {{
        statusEl.textContent = `Refresh error: ${{err.message}}`;
      }}
    }}

    function renderQueue(items) {{
      document.getElementById("queueSummary").textContent = `${{items.length}} item${{items.length === 1 ? "" : "s"}}`;
      if (!items.length) {{
        queueEl.innerHTML = '<div class="empty-state">No discrepancies detected for this tenant.</div>';
        return;
      }}
      queueEl.innerHTML = items.map((item) => {{
        const sev = (item.severity || "low").toLowerCase();
        return `
          <article class="discrepancy-card" data-id="${{item.id}}">
            <div class="card-header">
              <strong>${{item.title || item.category || "Discrepancy"}}</strong>
              <span class="badge badge-${{sev}}">${{sev}}</span>
            </div>
            <div class="meta">
              Vendor: ${{item.vendor_id || "n/a"}} &middot; Status: ${{item.status || "open"}} &middot; Score: ${{item.root_cause_score ?? 0}}
            </div>
            <p>${{item.summary || ""}}</p>
            <div class="btn-row">
              <button type="button" class="btn btn-primary btn-sm" onclick="runTriage('${{item.id}}', 'reroute_vendor')">Reroute Vendor</button>
              <button type="button" class="btn btn-secondary btn-sm" onclick="runTriage('${{item.id}}', 'escalate')">Escalate</button>
              <button type="button" class="btn btn-secondary btn-sm" onclick="runTriage('${{item.id}}', 'notify_stakeholder')">Notify</button>
            </div>
          </article>
        `;
      }}).join("");
    }}

    async function runTriage(discrepancyId, actionType) {{
      const tenant = tenantInput.value.trim() || "tenant-demo";
      statusEl.textContent = `Executing ${{actionType}} on ${{discrepancyId}}...`;
      const res = await fetch(`/api/v1/discrepancies/${{encodeURIComponent(discrepancyId)}}/triage`, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{
          tenant_id: tenant,
          action_type: actionType,
          actor: "workbench-operator",
          rationale: `One-click Workbench triage: ${{actionType}}`,
        }}),
      }});
      if (res.ok) {{
        statusEl.textContent = `Triage ${{actionType}} applied to ${{discrepancyId}}.`;
        await refreshAll();
      }} else {{
        statusEl.textContent = `Triage failed (${{res.status}}).`;
      }}
    }}

    document.getElementById("ingestForm").addEventListener("submit", async (e) => {{
      e.preventDefault();
      const tenant = tenantInput.value.trim() || "tenant-demo";
      const source = document.getElementById("sourceSelect").value;
      const useFallback = document.getElementById("syntheticToggle").checked;
      const rawRecords = document.getElementById("recordsInput").value.trim();
      let records = [];
      if (rawRecords) {{
        try {{
          records = JSON.parse(rawRecords);
        }} catch {{
          statusEl.textContent = "Invalid JSON in Custom JSON Records.";
          return;
        }}
      }}
      statusEl.textContent = "Ingesting signals...";
      const res = await fetch("/api/v1/signals/ingest", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{
          tenant_id: tenant,
          source,
          records,
          use_synthetic_fallback: useFallback,
        }}),
      }});
      if (res.ok) {{
        const data = await res.json();
        statusEl.textContent = `Ingested ${{data.ingested_count}} signal(s) from ${{data.source}}.`;
        await refreshAll();
      }} else {{
        statusEl.textContent = `Ingestion failed (${{res.status}}).`;
      }}
    }});

    document.getElementById("analyzeBtn").addEventListener("click", async () => {{
      const tenant = tenantInput.value.trim() || "tenant-demo";
      statusEl.textContent = "Analyzing signals...";
      const res = await fetch("/api/v1/discrepancies/analyze", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ tenant_id: tenant, persist: true }}),
      }});
      if (res.ok) {{
        const data = await res.json();
        statusEl.textContent = `Analyzed ${{data.signals_analyzed}} signal(s); detected ${{data.discrepancies_detected}} discrepancy(ies).`;
        await refreshAll();
      }} else {{
        statusEl.textContent = `Analysis failed (${{res.status}}).`;
      }}
    }});

    document.getElementById("refreshBtn").addEventListener("click", refreshAll);
    window.runTriage = runTriage;
    refreshAll();
  </script>
</body>
</html>
"""


def build_ui_router() -> APIRouter:
    """Create the APIRouter serving the embeddable Workbench UI at `/` and `/ui`."""
    router = APIRouter(tags=["ui"])

    def _render_ui(request: Request) -> HTMLResponse:
        cfg = request.app.state.settings
        html = _build_workbench_html(
            service_title=cfg.service_title,
            service_name=cfg.service_name,
            version=cfg.version,
        )
        return HTMLResponse(
            content=html,
            status_code=200,
            headers={
                "Content-Security-Policy": CSP_FRAME_ANCESTORS,
                "Access-Control-Allow-Private-Network": "true",
            },
        )

    @router.get("/", response_class=HTMLResponse, include_in_schema=False)
    def workbench_root(request: Request) -> HTMLResponse:
        return _render_ui(request)

    @router.get("/ui", response_class=HTMLResponse)
    def workbench_ui(request: Request) -> HTMLResponse:
        return _render_ui(request)

    return router
