"""Embeddable dark-mode Workbench UI at `/` and `/ui` (PR 3.1).

Provides a self-contained, responsive HTML5 interface for:
- Live KPI metrics (signals, open discrepancies, critical/high findings, wired L3 capabilities)
- Signal ingestion form (live record submission + synthetic demo batch)
- Discrepancy queue with severity/status filters
- One-click triage actions (triage, remediate, dismiss)
- Iframe embeddability (`Content-Security-Policy: frame-ancestors`) & Private Network Access headers
"""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.config import Settings

FRAME_ANCESTORS_CSP = (
    "frame-ancestors 'self' http://localhost:* http://127.0.0.1:* "
    "https://enviorlab.app https://*.enviorlab.app"
)

UI_EMBED_HEADERS: dict[str, str] = {
    "Content-Security-Policy": FRAME_ANCESTORS_CSP,
    "Access-Control-Allow-Private-Network": "true",
    "Cache-Control": "no-store",
}


def render_workbench_html(settings: Settings) -> str:
    """Render the self-contained dark-mode Security Triage Workbench HTML."""
    title = escape(settings.service_name)
    slug = escape(settings.service_slug)
    version = escape(settings.version)
    cap_pills = "".join(
        f'<span class="cap-pill">{escape(cap)}</span>'
        for cap in settings.wired_capabilities
    )

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title} — Workbench</title>
  <style>
    :root {{
      --bg-canvas: #0b0f17;
      --bg-surface: #121826;
      --bg-elevated: #1a2234;
      --bg-input: #0e1420;
      --border-subtle: #253047;
      --border-strong: #344463;
      --text-primary: #f1f5f9;
      --text-secondary: #94a3b8;
      --text-muted: #64748b;
      --accent-primary: #38bdf8;
      --accent-primary-hover: #0ea5e9;
      --accent-secondary: #818cf8;
      --status-ok: #22c55e;
      --sev-critical: #ef4444;
      --sev-high: #f97316;
      --sev-medium: #eab308;
      --sev-low: #38bdf8;
      --sev-info: #94a3b8;
      --radius-sm: 6px;
      --radius-md: 10px;
      --radius-lg: 14px;
      --font-sans: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-mono: "JetBrains Mono", "Fira Code", Consolas, monospace;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: var(--font-sans);
      background: var(--bg-canvas);
      color: var(--text-primary);
      line-height: 1.5;
      min-height: 100vh;
    }}
    .shell {{
      max-width: 1360px;
      margin: 0 auto;
      padding: 20px 24px 40px;
    }}
    .topbar {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      padding: 16px 20px;
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-lg);
      margin-bottom: 20px;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 12px;
    }}
    .brand-dot {{
      width: 10px;
      height: 10px;
      border-radius: 50%;
      background: var(--status-ok);
      box-shadow: 0 0 10px var(--status-ok);
    }}
    .brand h1 {{
      margin: 0;
      font-size: 1.1rem;
      font-weight: 600;
      letter-spacing: -0.01em;
    }}
    .brand-meta {{
      font-size: 0.78rem;
      color: var(--text-secondary);
      font-family: var(--font-mono);
    }}
    .topbar-controls {{
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .tenant-input {{
      background: var(--bg-input);
      border: 1px solid var(--border-subtle);
      color: var(--text-primary);
      padding: 7px 10px;
      border-radius: var(--radius-sm);
      font-size: 0.85rem;
      font-family: var(--font-mono);
      width: 160px;
    }}
    .btn {{
      border: 1px solid var(--border-strong);
      background: var(--bg-elevated);
      color: var(--text-primary);
      padding: 8px 14px;
      border-radius: var(--radius-sm);
      font-size: 0.84rem;
      font-weight: 500;
      cursor: pointer;
      transition: background 0.15s ease, border-color 0.15s ease;
    }}
    .btn:hover {{ background: #232e45; border-color: var(--accent-primary); }}
    .btn-primary {{
      background: var(--accent-primary);
      border-color: var(--accent-primary);
      color: #06131f;
      font-weight: 600;
    }}
    .btn-primary:hover {{ background: var(--accent-primary-hover); }}
    .btn-sm {{ padding: 5px 10px; font-size: 0.78rem; }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 14px;
      margin-bottom: 20px;
    }}
    .kpi-card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-md);
      padding: 16px 18px;
    }}
    .kpi-label {{
      font-size: 0.76rem;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--text-secondary);
      margin-bottom: 6px;
    }}
    .kpi-value {{
      font-size: 1.75rem;
      font-weight: 700;
      font-family: var(--font-mono);
    }}
    .main-grid {{
      display: grid;
      grid-template-columns: 380px 1fr;
      gap: 20px;
      align-items: start;
    }}
    @media (max-width: 960px) {{
      .main-grid {{ grid-template-columns: 1fr; }}
    }}
    .panel {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-lg);
      padding: 18px 20px;
    }}
    .panel-header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 14px;
      flex-wrap: wrap;
    }}
    .panel-title {{
      margin: 0;
      font-size: 0.98rem;
      font-weight: 600;
    }}
    .form-group {{ margin-bottom: 12px; }}
    .form-group label {{
      display: block;
      font-size: 0.78rem;
      color: var(--text-secondary);
      margin-bottom: 4px;
    }}
    .form-control {{
      width: 100%;
      background: var(--bg-input);
      border: 1px solid var(--border-subtle);
      color: var(--text-primary);
      padding: 8px 10px;
      border-radius: var(--radius-sm);
      font-size: 0.86rem;
      font-family: var(--font-sans);
    }}
    .form-row {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }}
    .form-actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 14px;
    }}
    .status-banner {{
      margin-top: 12px;
      padding: 8px 12px;
      border-radius: var(--radius-sm);
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      font-size: 0.82rem;
      color: var(--text-secondary);
      display: none;
    }}
    .status-banner.visible {{ display: block; }}
    .filter-bar {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .filter-bar select {{
      background: var(--bg-input);
      border: 1px solid var(--border-subtle);
      color: var(--text-primary);
      padding: 6px 10px;
      border-radius: var(--radius-sm);
      font-size: 0.82rem;
    }}
    .queue-list {{
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .disc-card {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-md);
      padding: 14px 16px;
    }}
    .disc-top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 8px;
    }}
    .badge {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 0.72rem;
      font-weight: 600;
      text-transform: uppercase;
      font-family: var(--font-mono);
    }}
    .sev-critical {{ background: rgba(239, 68, 68, 0.18); color: var(--sev-critical); }}
    .sev-high {{ background: rgba(249, 115, 22, 0.18); color: var(--sev-high); }}
    .sev-medium {{ background: rgba(234, 179, 8, 0.18); color: var(--sev-medium); }}
    .sev-low {{ background: rgba(56, 189, 248, 0.18); color: var(--sev-low); }}
    .sev-info {{ background: rgba(148, 163, 184, 0.18); color: var(--sev-info); }}
    .status-pill {{
      background: rgba(129, 140, 248, 0.16);
      color: var(--accent-secondary);
    }}
    .disc-summary {{
      font-size: 0.92rem;
      font-weight: 600;
      margin: 0 0 6px;
    }}
    .disc-detail {{
      font-size: 0.82rem;
      color: var(--text-secondary);
      margin: 0 0 6px;
    }}
    .disc-actions {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      margin-top: 10px;
    }}
    .empty-state {{
      text-align: center;
      padding: 36px 16px;
      color: var(--text-muted);
      border: 1px dashed var(--border-subtle);
      border-radius: var(--radius-md);
      font-size: 0.88rem;
    }}
    .cap-footer {{
      margin-top: 20px;
      padding: 14px 18px;
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-md);
    }}
    .cap-footer-title {{
      font-size: 0.75rem;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--text-secondary);
      margin-bottom: 8px;
    }}
    .cap-pills {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }}
    .cap-pill {{
      font-family: var(--font-mono);
      font-size: 0.74rem;
      padding: 3px 8px;
      border-radius: var(--radius-sm);
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      color: var(--text-secondary);
    }}
  </style>
</head>
<body>
  <div class="shell">
    <header class="topbar">
      <div class="brand">
        <span class="brand-dot" id="health-dot" title="Service status"></span>
        <div>
          <h1>{title}</h1>
          <div class="brand-meta">{slug} &middot; v{version} &middot; Embeddable Workbench</div>
        </div>
      </div>
      <div class="topbar-controls">
        <label for="tenant-id" class="brand-meta">Tenant:</label>
        <input id="tenant-id" class="tenant-input" value="default" aria-label="Tenant ID" />
        <button type="button" class="btn" id="refresh-btn">Refresh</button>
      </div>
    </header>

    <section class="kpi-grid" aria-label="Live Metrics">
      <div class="kpi-card">
        <div class="kpi-label">Ingested Signals</div>
        <div class="kpi-value" id="metric-signals">0</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Discrepancies</div>
        <div class="kpi-value" id="metric-discrepancies">0</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Critical / High</div>
        <div class="kpi-value" id="metric-critical-high">0</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Wired L3 Capabilities</div>
        <div class="kpi-value" id="metric-capabilities">{len(settings.wired_capabilities)}</div>
      </div>
    </section>

    <main class="main-grid">
      <section class="panel" aria-label="Signal Ingestion">
        <div class="panel-header">
          <h2 class="panel-title">Signal Ingestion</h2>
        </div>
        <form id="ingest-form">
          <div class="form-row">
            <div class="form-group">
              <label for="sig-source">Connector Source</label>
              <select id="sig-source" class="form-control">
                <option value="github_security">github_security</option>
                <option value="gitlab_ci">gitlab_ci</option>
                <option value="snyk">snyk</option>
                <option value="trivy">trivy</option>
                <option value="semgrep">semgrep</option>
              </select>
            </div>
            <div class="form-group">
              <label for="sig-severity">Severity</label>
              <select id="sig-severity" class="form-control">
                <option value="critical">critical</option>
                <option value="high" selected>high</option>
                <option value="medium">medium</option>
                <option value="low">low</option>
                <option value="info">info</option>
              </select>
            </div>
          </div>
          <div class="form-row">
            <div class="form-group">
              <label for="sig-repo">Repository</label>
              <input id="sig-repo" class="form-control" value="org/payments-api" required />
            </div>
            <div class="form-group">
              <label for="sig-pipeline">Pipeline ID</label>
              <input id="sig-pipeline" class="form-control" value="ci-run-4021" required />
            </div>
          </div>
          <div class="form-group">
            <label for="sig-title">Signal Title</label>
            <input id="sig-title" class="form-control" value="CVE-2026-1042 vulnerability in container image" required />
          </div>
          <div class="form-group">
            <label for="sig-desc">Description</label>
            <textarea id="sig-desc" class="form-control" rows="3">Unpinned base image triggered CI gate failed policy check.</textarea>
          </div>
          <div class="form-actions">
            <button type="submit" class="btn btn-primary">Ingest Signal</button>
            <button type="button" class="btn" id="synthetic-btn">Load Synthetic Batch</button>
            <button type="button" class="btn" id="analyze-btn">Analyze Queue</button>
          </div>
        </form>
        <div id="status-banner" class="status-banner" role="status"></div>
      </section>

      <section class="panel" aria-label="Discrepancy Queue">
        <div class="panel-header">
          <h2 class="panel-title">Discrepancy Queue &amp; One-Click Triage</h2>
          <div class="filter-bar">
            <select id="filter-severity" aria-label="Filter by severity">
              <option value="">All Severities</option>
              <option value="critical">Critical</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
            <select id="filter-status" aria-label="Filter by status">
              <option value="">All Statuses</option>
              <option value="open">Open</option>
              <option value="triaged">Triaged</option>
              <option value="in_progress">In Progress</option>
              <option value="remediated">Remediated</option>
              <option value="dismissed">Dismissed</option>
            </select>
          </div>
        </div>
        <div id="discrepancy-queue" class="queue-list">
          <div class="empty-state">No discrepancies yet. Ingest signals or load a synthetic batch, then click Analyze Queue.</div>
        </div>
      </section>
    </main>

    <footer class="cap-footer">
      <div class="cap-footer-title">Reused ENVIOR L3-Verified Capabilities</div>
      <div class="cap-pills">{cap_pills}</div>
    </footer>
  </div>

  <script>
    const tenantInput = document.getElementById("tenant-id");
    const statusBanner = document.getElementById("status-banner");
    const queueEl = document.getElementById("discrepancy-queue");

    function showStatus(msg) {{
      statusBanner.textContent = msg;
      statusBanner.classList.add("visible");
    }}

    function currentTenant() {{
      return (tenantInput.value || "default").trim() || "default";
    }}

    async function refreshDashboard() {{
      const tenant = encodeURIComponent(currentTenant());
      const sev = document.getElementById("filter-severity").value;
      const st = document.getElementById("filter-status").value;
      let discUrl = `/api/v1/discrepancies?tenant_id=${{tenant}}`;
      if (sev) discUrl += `&severity=${{encodeURIComponent(sev)}}`;
      if (st) discUrl += `&status=${{encodeURIComponent(st)}}`;

      try {{
        const [sigRes, discRes] = await Promise.all([
          fetch(`/api/v1/signals?tenant_id=${{tenant}}`),
          fetch(discUrl),
        ]);
        const sigData = await sigRes.json();
        const discData = await discRes.json();
        const items = discData.discrepancies || [];
        document.getElementById("metric-signals").textContent = String(sigData.count ?? 0);
        document.getElementById("metric-discrepancies").textContent = String(discData.count ?? items.length);
        const critHigh = items.filter(d => d.severity === "critical" || d.severity === "high").length;
        document.getElementById("metric-critical-high").textContent = String(critHigh);
        renderQueue(items);
      }} catch (err) {{
        showStatus(`Refresh failed: ${{err}}`);
      }}
    }}

    function renderQueue(items) {{
      if (!items.length) {{
        queueEl.innerHTML = '<div class="empty-state">No discrepancies match the current filter.</div>';
        return;
      }}
      queueEl.innerHTML = items.map(d => `
        <article class="disc-card" data-id="${{d.id}}">
          <div class="disc-top">
            <div>
              <span class="badge sev-${{d.severity}}">${{d.severity}}</span>
              <span class="badge status-pill">${{d.status}}</span>
              <span class="brand-meta">${{d.category}} &middot; conf ${{(Number(d.confidence || 0) * 100).toFixed(0)}}%</span>
            </div>
            <span class="brand-meta">${{d.id}}</span>
          </div>
          <p class="disc-summary">${{d.summary}}</p>
          <p class="disc-detail"><strong>Root cause:</strong> ${{d.root_cause || "—"}}</p>
          <p class="disc-detail"><strong>Recommended:</strong> ${{d.recommended_action || "—"}}</p>
          <div class="disc-actions">
            <button type="button" class="btn btn-sm" onclick="applyTriage('${{d.id}}', 'triaged', 'acknowledge')">Triage</button>
            <button type="button" class="btn btn-sm btn-primary" onclick="applyTriage('${{d.id}}', 'remediated', 'auto_remediate')">Remediate</button>
            <button type="button" class="btn btn-sm" onclick="applyTriage('${{d.id}}', 'dismissed', 'dismiss')">Dismiss</button>
          </div>
        </article>
      `).join("");
    }}

    async function applyTriage(discrepancyId, targetStatus, actionType) {{
      try {{
        const res = await fetch(`/api/v1/discrepancies/${{encodeURIComponent(discrepancyId)}}/triage`, {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{
            tenant_id: currentTenant(),
            action_type: actionType,
            status: targetStatus,
            actor: "workbench-operator",
            rationale: `One-click ${{actionType}} from Workbench UI`,
          }}),
        }});
        if (!res.ok) throw new Error(`HTTP ${{res.status}}`);
        showStatus(`Updated ${{discrepancyId}} -> ${{targetStatus}}`);
        await refreshDashboard();
      }} catch (err) {{
        showStatus(`Triage failed: ${{err}}`);
      }}
    }}

    document.getElementById("ingest-form").addEventListener("submit", async (e) => {{
      e.preventDefault();
      const payload = {{
        tenant_id: currentTenant(),
        source: document.getElementById("sig-source").value,
        use_synthetic_fallback: false,
        actor: "workbench-operator",
        records: [{{
          repo: document.getElementById("sig-repo").value,
          pipeline_id: document.getElementById("sig-pipeline").value,
          severity: document.getElementById("sig-severity").value,
          title: document.getElementById("sig-title").value,
          description: document.getElementById("sig-desc").value,
        }}],
      }};
      const res = await fetch("/api/v1/signals/ingest", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(payload),
      }});
      const data = await res.json();
      showStatus(`Ingested ${{data.ingested_count ?? 0}} signal(s) from ${{data.source}}.`);
      await refreshDashboard();
    }});

    document.getElementById("synthetic-btn").addEventListener("click", async () => {{
      const res = await fetch("/api/v1/signals/ingest", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{
          tenant_id: currentTenant(),
          source: document.getElementById("sig-source").value,
          use_synthetic_fallback: true,
          records: [],
          actor: "workbench-demo",
        }}),
      }});
      const data = await res.json();
      showStatus(`Loaded ${{data.ingested_count ?? 0}} synthetic signal(s).`);
      await refreshDashboard();
    }});

    document.getElementById("analyze-btn").addEventListener("click", async () => {{
      const res = await fetch("/api/v1/discrepancies/analyze", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{
          tenant_id: currentTenant(),
          auto_triage: false,
          actor: "workbench-operator",
        }}),
      }});
      const data = await res.json();
      showStatus(`Analyzed ${{data.analyzed_signals ?? 0}} signal(s); detected ${{data.discrepancies_detected ?? 0}} discrepancy(ies).`);
      await refreshDashboard();
    }});

    document.getElementById("refresh-btn").addEventListener("click", refreshDashboard);
    document.getElementById("filter-severity").addEventListener("change", refreshDashboard);
    document.getElementById("filter-status").addEventListener("change", refreshDashboard);
    refreshDashboard();
  </script>
</body>
</html>
"""


def build_ui_router(settings: Settings) -> APIRouter:
    """Create the FastAPI router serving the embeddable Workbench UI at `/` and `/ui`."""
    router = APIRouter(tags=["ui"])
    html_content = render_workbench_html(settings)

    @router.get("/", response_class=HTMLResponse, include_in_schema=False)
    def workbench_root() -> HTMLResponse:
        return HTMLResponse(content=html_content, status_code=200, headers=UI_EMBED_HEADERS)

    @router.get("/ui", response_class=HTMLResponse, include_in_schema=False)
    def workbench_ui() -> HTMLResponse:
        return HTMLResponse(content=html_content, status_code=200, headers=UI_EMBED_HEADERS)

    return router
