# ruff: noqa: E501
"""Embeddable dark-mode Workbench UI for Autonomous Software Factory."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.config import Settings

FRAME_ANCESTORS_CSP = "frame-ancestors *"

UI_EMBED_HEADERS: dict[str, str] = {
    "Content-Security-Policy": FRAME_ANCESTORS_CSP,
    "Access-Control-Allow-Private-Network": "true",
    "Cache-Control": "no-store",
}


def render_workbench_html(
    service_name: str = "autonomous-software-factory",
    version: str = "0.1.0",
    environment: str = "local",
) -> str:
    """Render the responsive dark-mode Workbench UI HTML document."""
    safe_service = html.escape(service_name)
    safe_version = html.escape(version)
    safe_env = html.escape(environment)

    return f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{safe_service} — Workbench UI</title>
  <style>
    :root {{
      --bg: #0b0f19;
      --surface: #111827;
      --surface-2: #1f2937;
      --border: #374151;
      --text: #f3f4f6;
      --muted: #9ca3af;
      --accent: #38bdf8;
      --accent-hover: #0ea5e9;
      --ok: #22c55e;
      --warn: #f59e0b;
      --danger: #ef4444;
      --radius: 10px;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
      padding: 20px;
    }}
    .container {{ max-width: 1200px; margin: 0 auto; display: grid; gap: 18px; }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px 20px;
    }}
    header h1 {{ font-size: 1.25rem; font-weight: 700; letter-spacing: -0.01em; }}
    .badge {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 0.75rem;
      padding: 4px 10px;
      border-radius: 999px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      color: var(--muted);
    }}
    .badge.ok {{ color: var(--ok); border-color: rgba(34,197,94,0.4); }}
    .metrics {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 12px;
    }}
    .metric-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px;
    }}
    .metric-label {{ font-size: 0.78rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
    .metric-value {{ font-size: 1.8rem; font-weight: 700; margin-top: 6px; color: var(--accent); }}
    .grid-2 {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
      gap: 18px;
    }}
    .panel {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 18px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .panel h2 {{ font-size: 1rem; font-weight: 600; }}
    label {{ display: block; font-size: 0.82rem; color: var(--muted); margin-bottom: 4px; }}
    input, select, textarea {{
      width: 100%;
      background: var(--bg);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 8px 10px;
      font-size: 0.88rem;
      font-family: inherit;
    }}
    textarea {{ min-height: 88px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
    .row {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
    .row > * {{ flex: 1; min-width: 140px; }}
    button {{
      cursor: pointer;
      border: none;
      border-radius: 6px;
      padding: 9px 14px;
      font-size: 0.85rem;
      font-weight: 600;
      background: var(--accent);
      color: #082f49;
      transition: background 0.15s ease;
    }}
    button:hover {{ background: var(--accent-hover); }}
    button.secondary {{ background: var(--surface-2); color: var(--text); border: 1px solid var(--border); }}
    button.triage-btn {{ padding: 5px 10px; font-size: 0.76rem; }}
    .status-line {{ font-size: 0.82rem; color: var(--muted); min-height: 1.2em; }}
    .queue {{ display: flex; flex-direction: column; gap: 10px; max-height: 460px; overflow-y: auto; }}
    .disc-item {{
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .disc-header {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }}
    .sev {{
      font-size: 0.72rem;
      font-weight: 700;
      text-transform: uppercase;
      padding: 2px 8px;
      border-radius: 999px;
    }}
    .sev-critical, .sev-high {{ background: rgba(239,68,68,0.2); color: #fca5a5; }}
    .sev-medium {{ background: rgba(245,158,11,0.2); color: #fcd34d; }}
    .sev-low {{ background: rgba(34,197,94,0.2); color: #86efac; }}
    .disc-meta {{ font-size: 0.8rem; color: var(--muted); }}
    .actions {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>Autonomous Software Factory — Workbench</h1>
        <div class="disc-meta">Service: {safe_service} &middot; v{safe_version} &middot; env: {safe_env}</div>
      </div>
      <div class="row" style="flex: 0 0 auto;">
        <span id="health-badge" class="badge ok">Health: checking...</span>
        <button type="button" class="secondary" id="refresh-btn">Refresh</button>
      </div>
    </header>

    <section class="metrics" aria-label="Live Metrics">
      <div class="metric-card">
        <div class="metric-label">Ingested Signals</div>
        <div class="metric-value" id="metric-signals">0</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Discrepancies</div>
        <div class="metric-value" id="metric-discrepancies">0</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">High / Critical</div>
        <div class="metric-value" id="metric-high">0</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">Wired Capabilities</div>
        <div class="metric-value" id="metric-capabilities">0</div>
      </div>
    </section>

    <div class="grid-2">
      <section class="panel" aria-label="Signal Ingestion">
        <h2>Signal Ingestion</h2>
        <form id="ingest-form">
          <div class="row">
            <div>
              <label for="tenant-id">Tenant ID</label>
              <input id="tenant-id" name="tenant_id" value="default" required />
            </div>
            <div>
              <label for="source">Connector Source</label>
              <select id="source" name="source">
                <option value="webhook">webhook</option>
                <option value="github_actions">github_actions</option>
                <option value="telemetry">telemetry</option>
              </select>
            </div>
          </div>
          <div style="margin-top: 10px;">
            <label for="records-json">Records JSON (leave empty to use synthetic fallback)</label>
            <textarea id="records-json" name="records" placeholder='[{{"event": "build_failed", "status": "blocked"}}]'></textarea>
          </div>
          <div class="row" style="margin-top: 10px;">
            <button type="submit">Ingest Signal</button>
            <button type="button" class="secondary" id="analyze-btn">Run Discrepancy Analysis</button>
          </div>
        </form>
        <div id="ingest-status" class="status-line"></div>
      </section>

      <section class="panel" aria-label="Discrepancy Queue">
        <h2>Discrepancy Queue &amp; One-Click Triage</h2>
        <div id="discrepancy-queue" class="queue">
          <div class="disc-meta">Loading discrepancies...</div>
        </div>
      </section>
    </div>
  </div>

  <script>
    const tenantInput = document.getElementById("tenant-id");
    const statusLine = document.getElementById("ingest-status");
    const queueEl = document.getElementById("discrepancy-queue");

    async function fetchJson(url, options) {{
      const res = await fetch(url, options);
      if (!res.ok) {{
        const detail = await res.text();
        throw new Error(`HTTP ${{res.status}}: ${{detail}}`);
      }}
      return res.json();
    }}

    async function refreshDashboard() {{
      const tenant = encodeURIComponent(tenantInput.value || "default");
      try {{
        const [health, caps, sigs, discs] = await Promise.all([
          fetchJson("/health"),
          fetchJson("/api/v1/capabilities/wired"),
          fetchJson(`/api/v1/signals?tenant_id=${{tenant}}`),
          fetchJson(`/api/v1/discrepancies?tenant_id=${{tenant}}`),
        ]);
        document.getElementById("health-badge").textContent = `Health: ${{health.status}}`;
        document.getElementById("metric-signals").textContent = String(sigs.count ?? 0);
        document.getElementById("metric-discrepancies").textContent = String(discs.count ?? 0);
        const items = discs.discrepancies || [];
        const highCount = items.filter((d) => d.severity === "high" || d.severity === "critical").length;
        document.getElementById("metric-high").textContent = String(highCount);
        document.getElementById("metric-capabilities").textContent = String(caps.count ?? 0);
        renderQueue(items);
      }} catch (err) {{
        statusLine.textContent = `Refresh failed: ${{err.message}}`;
      }}
    }}

    function renderQueue(items) {{
      if (!items.length) {{
        queueEl.innerHTML = '<div class="disc-meta">No discrepancies detected for this tenant.</div>';
        return;
      }}
      queueEl.innerHTML = items.map((d) => `
        <div class="disc-item" data-id="${{d.id}}">
          <div class="disc-header">
            <strong>${{d.title || d.category || d.id}}</strong>
            <span class="sev sev-${{d.severity || 'low'}}">${{d.severity || 'low'}}</span>
          </div>
          <div class="disc-meta">Status: ${{d.status}} &middot; Score: ${{d.root_cause_score ?? 0}} &middot; Category: ${{d.category || 'general'}}</div>
          <div class="disc-meta">${{d.recommended_remediation || d.description || ''}}</div>
          <div class="actions">
            <button type="button" class="triage-btn" onclick="triage('${{d.id}}', 'acknowledge', false)">Acknowledge</button>
            <button type="button" class="triage-btn secondary" onclick="triage('${{d.id}}', 'auto_remediate', false)">Remediate</button>
            <button type="button" class="triage-btn secondary" onclick="triage('${{d.id}}', 'resolve', true)">Resolve</button>
          </div>
        </div>
      `).join("");
    }}

    async function triage(discrepancyId, actionType, resolve) {{
      const tenant = tenantInput.value || "default";
      try {{
        await fetchJson(`/api/v1/discrepancies/${{encodeURIComponent(discrepancyId)}}/triage`, {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{
            tenant_id: tenant,
            action_type: actionType,
            actor: "workbench-ui",
            notes: `One-click ${{actionType}} from Workbench UI`,
            resolve: resolve,
          }}),
        }});
        statusLine.textContent = `Triaged ${{discrepancyId}} (${{actionType}}).`;
        await refreshDashboard();
      }} catch (err) {{
        statusLine.textContent = `Triage failed: ${{err.message}}`;
      }}
    }}

    document.getElementById("ingest-form").addEventListener("submit", async (e) => {{
      e.preventDefault();
      const tenant = tenantInput.value || "default";
      const source = document.getElementById("source").value;
      const raw = document.getElementById("records-json").value.trim();
      let records = [];
      let useFallback = true;
      if (raw) {{
        try {{
          records = JSON.parse(raw);
          useFallback = false;
        }} catch (err) {{
          statusLine.textContent = `Invalid JSON: ${{err.message}}`;
          return;
        }}
      }}
      try {{
        const res = await fetchJson("/api/v1/signals/ingest", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{
            tenant_id: tenant,
            source: source,
            records: records,
            use_synthetic_fallback: useFallback,
            actor: "workbench-ui",
          }}),
        }});
        statusLine.textContent = `Ingested ${{res.ingested}} signal(s) from ${{res.source}}.`;
        await refreshDashboard();
      }} catch (err) {{
        statusLine.textContent = `Ingest failed: ${{err.message}}`;
      }}
    }});

    document.getElementById("analyze-btn").addEventListener("click", async () => {{
      const tenant = tenantInput.value || "default";
      try {{
        const res = await fetchJson("/api/v1/discrepancies/analyze", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{
            tenant_id: tenant,
            auto_triage: true,
            actor: "workbench-ui",
          }}),
        }});
        statusLine.textContent = `Analysis complete: ${{res.detected ?? 0}} discrepancy(ies) detected.`;
        await refreshDashboard();
      }} catch (err) {{
        statusLine.textContent = `Analysis failed: ${{err.message}}`;
      }}
    }});

    document.getElementById("refresh-btn").addEventListener("click", refreshDashboard);
    refreshDashboard();
  </script>
</body>
</html>
"""


def create_ui_router(settings: Settings) -> APIRouter:
    """Create the FastAPI router serving the embeddable Workbench UI at / and /ui."""
    router = APIRouter(tags=["ui"])

    def _workbench_response() -> HTMLResponse:
        body = render_workbench_html(
            service_name=settings.service_name,
            version=settings.version,
            environment=settings.environment,
        )
        return HTMLResponse(content=body, status_code=200, headers=UI_EMBED_HEADERS)

    @router.get("/", response_class=HTMLResponse)
    def workbench_root() -> HTMLResponse:
        return _workbench_response()

    @router.get("/ui", response_class=HTMLResponse)
    def workbench_ui() -> HTMLResponse:
        return _workbench_response()

    return router
