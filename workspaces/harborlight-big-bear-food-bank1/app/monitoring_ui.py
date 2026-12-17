"""Operational Web UI for PR QA-36 — Operational Monitoring and Alerting."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

monitoring_ui_router = APIRouter(tags=["monitoring-ui"])

MONITORING_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Operational Monitoring & Alerting (PR QA-36)</title>
  <style>
    :root {
      --bg: #0f172a;
      --surface: #1e293b;
      --surface-alt: #334155;
      --border: #475569;
      --text: #f8fafc;
      --muted: #94a3b8;
      --primary: #38bdf8;
      --success: #22c55e;
      --warning: #f59e0b;
      --danger: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Inter, system-ui, -apple-system, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    header {
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 1rem;
    }
    header h1 { margin: 0; font-size: 1.25rem; }
    .subtitle { color: var(--muted); font-size: 0.875rem; }
    main { max-width: 1280px; margin: 1.5rem auto; padding: 0 1.25rem; display: grid; gap: 1.5rem; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.25rem;
    }
    .card h2 { margin-top: 0; font-size: 1rem; color: var(--primary); }
    .notice {
      background: rgba(56, 189, 248, 0.12);
      border: 1px solid var(--primary);
      border-radius: 8px;
      padding: 0.75rem 1rem;
      font-size: 0.875rem;
      color: #bae6fd;
    }
    .grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 1rem; }
    .stat-box {
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 0.9rem;
    }
    .stat-label { color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.04em; }
    .stat-value { font-size: 1.25rem; font-weight: 700; margin-top: 0.25rem; }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td { text-align: left; padding: 0.6rem; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    .badge {
      display: inline-block;
      padding: 0.15rem 0.6rem;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
      text-transform: uppercase;
    }
    .badge-healthy, .badge-resolved, .badge-info { background: rgba(34,197,94,0.2); color: var(--success); }
    .badge-degraded, .badge-warning, .badge-acknowledged { background: rgba(245,158,11,0.2); color: var(--warning); }
    .badge-critical, .badge-open { background: rgba(239,68,68,0.2); color: var(--danger); }
    button {
      background: var(--primary);
      color: #0f172a;
      border: none;
      border-radius: 6px;
      padding: 0.45rem 0.9rem;
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
    }
    button.secondary { background: var(--surface-alt); color: var(--text); }
    .status-line { color: var(--muted); font-size: 0.85rem; min-height: 1.25rem; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight — Operational Monitoring &amp; Alerting</h1>
      <div class="subtitle">PR QA-36 · Health Probes, Telemetry &amp; PII-Safe Administrative Alerts</div>
    </div>
    <button id="refresh-btn" onclick="loadMonitoring()">Refresh Data</button>
  </header>

  <main>
    <div class="notice">
      <strong>Privacy Safeguard:</strong> All operational alerts and telemetry are automatically sanitized to redact beneficiary names, emails, phone numbers, SSNs, and household PII before storage or notification.
    </div>

    <div id="status-banner" class="status-line" role="status">Loading operational telemetry...</div>

    <section class="card">
      <h2>System Health Overview</h2>
      <div class="grid-3" id="summary-cards">
        <div class="stat-box"><div class="stat-label">Overall Status</div><div class="stat-value" id="overall-status">—</div></div>
        <div class="stat-box"><div class="stat-label">Open Alerts</div><div class="stat-value" id="open-alerts">—</div></div>
        <div class="stat-box"><div class="stat-label">Latency p95 (ms)</div><div class="stat-value" id="latency-p95">—</div></div>
      </div>
    </section>

    <section class="card">
      <h2>Subsystem Health Probes</h2>
      <table>
        <thead>
          <tr><th>Domain</th><th>Status</th><th>Summary</th><th>Checked At</th></tr>
        </thead>
        <tbody id="components-body">
          <tr><td colspan="4">Loading...</td></tr>
        </tbody>
      </table>
    </section>

    <section class="card">
      <h2>Administrative Alerts</h2>
      <table>
        <thead>
          <tr><th>Alert ID</th><th>Domain</th><th>Severity</th><th>Status</th><th>Title &amp; Message</th><th>Actions</th></tr>
        </thead>
        <tbody id="alerts-body">
          <tr><td colspan="6">Loading...</td></tr>
        </tbody>
      </table>
    </section>
  </main>

  <script>
    async function loadMonitoring() {
      const banner = document.getElementById('status-banner');
      try {
        const [healthRes, alertsRes, latRes] = await Promise.all([
          fetch('/api/v1/monitoring/health'),
          fetch('/api/v1/monitoring/alerts'),
          fetch('/api/v1/monitoring/latency')
        ]);
        const health = await healthRes.json();
        const alerts = await alertsRes.json();
        const latency = await latRes.json();

        document.getElementById('overall-status').innerHTML =
          `<span class="badge badge-${health.overall_status}">${health.overall_status}</span>`;
        document.getElementById('open-alerts').textContent =
          `${health.open_alert_count} (${health.critical_alert_count} critical)`;
        document.getElementById('latency-p95').textContent = `${latency.p95_ms} ms`;

        const compBody = document.getElementById('components-body');
        compBody.innerHTML = health.components.map(c => `
          <tr>
            <td>${c.domain}</td>
            <td><span class="badge badge-${c.status}">${c.status}</span></td>
            <td>${c.message}</td>
            <td>${c.checked_at}</td>
          </tr>
        `).join('');

        const alertsBody = document.getElementById('alerts-body');
        if (!alerts.length) {
          alertsBody.innerHTML = '<tr><td colspan="6">No operational alerts recorded.</td></tr>';
        } else {
          alertsBody.innerHTML = alerts.map(a => `
            <tr>
              <td>${a.alert_id}</td>
              <td>${a.domain}</td>
              <td><span class="badge badge-${a.severity}">${a.severity}</span></td>
              <td><span class="badge badge-${a.status}">${a.status}</span></td>
              <td><strong>${a.title}</strong><br/><span class="subtitle">${a.message}</span></td>
              <td>
                ${a.status === 'open' ? `<button class="secondary" onclick="ackAlert('${a.alert_id}')">Acknowledge</button>` : ''}
                ${a.status !== 'resolved' ? `<button onclick="resolveAlert('${a.alert_id}')">Resolve</button>` : '—'}
              </td>
            </tr>
          `).join('');
        }
        banner.textContent = `Last updated: ${new Date().toLocaleTimeString()}`;
      } catch (err) {
        banner.textContent = `Error loading monitoring data: ${err}`;
      }
    }

    async function ackAlert(alertId) {
      await fetch(`/api/v1/monitoring/alerts/${alertId}/acknowledge`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actor: 'admin' })
      });
      loadMonitoring();
    }

    async function resolveAlert(alertId) {
      await fetch(`/api/v1/monitoring/alerts/${alertId}/resolve`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actor: 'admin', resolution_note: 'Resolved via monitoring UI' })
      });
      loadMonitoring();
    }

    loadMonitoring();
  </script>
</body>
</html>
"""


@monitoring_ui_router.get("/monitoring", response_class=HTMLResponse)
@monitoring_ui_router.get("/ui/monitoring", response_class=HTMLResponse)
def monitoring_ui() -> HTMLResponse:
    return HTMLResponse(content=MONITORING_UI_HTML)
