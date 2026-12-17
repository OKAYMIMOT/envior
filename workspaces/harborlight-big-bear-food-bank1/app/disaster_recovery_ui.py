"""Operational Web UI for PR QA-37 — Disaster Recovery and Operational Continuity."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

disaster_recovery_ui_router = APIRouter(tags=["disaster-recovery-ui"])

DISASTER_RECOVERY_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Disaster Recovery &amp; Operational Continuity (PR QA-37)</title>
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
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 1.5rem; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.25rem;
    }
    .card h2 { margin-top: 0; font-size: 1rem; color: var(--primary); }
    .status-banner {
      background: rgba(56, 189, 248, 0.12);
      border: 1px solid var(--primary);
      border-radius: 8px;
      padding: 0.75rem 1rem;
      font-size: 0.875rem;
    }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td { text-align: left; padding: 0.6rem; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    .badge {
      display: inline-block;
      padding: 0.15rem 0.6rem;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }
    .badge-ok { background: rgba(34,197,94,0.2); color: var(--success); }
    .badge-warn { background: rgba(245,158,11,0.2); color: var(--warning); }
    .badge-danger { background: rgba(239,68,68,0.2); color: var(--danger); }
    .actions { display: flex; gap: 0.75rem; flex-wrap: wrap; }
    a.btn, button {
      background: var(--primary);
      color: #0f172a;
      border: none;
      border-radius: 6px;
      padding: 0.5rem 0.9rem;
      font-weight: 600;
      font-size: 0.875rem;
      cursor: pointer;
      text-decoration: none;
    }
    button.secondary, a.btn.secondary {
      background: var(--surface-alt);
      color: var(--text);
    }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight — Big Bear Food Bank</h1>
      <div class="subtitle">PR QA-37: Disaster Recovery &amp; Operational Continuity</div>
    </div>
    <div class="actions">
      <a class="btn secondary" href="/ui">Inventory UI</a>
      <button type="button" onclick="createBackup()">Create Encrypted Backup</button>
      <button type="button" onclick="runDrill()">Run Isolated Recovery Drill</button>
      <button type="button" class="secondary" onclick="loadDRData()">Refresh Data</button>
    </div>
  </header>
  <main>
    <div id="statusBanner" class="status-banner" role="status">
      Ready. Recovery targets require formal Big Bear Food Bank organizational approval.
    </div>

    <div class="grid-2">
      <section class="card">
        <h2>Recovery Objectives (RTO / RPO &amp; Approval)</h2>
        <div id="targetsSummary">Loading targets...</div>
      </section>
      <section class="card">
        <h2>Incident Escalation Matrix</h2>
        <table>
          <thead><tr><th>Level</th><th>Role</th><th>SLA</th><th>Channel</th></tr></thead>
          <tbody id="escalationBody"></tbody>
        </table>
      </section>
    </div>

    <section class="card">
      <h2>Encrypted Backups &amp; Integrity</h2>
      <table>
        <thead><tr><th>Backup ID</th><th>Label</th><th>Encrypted</th><th>Records</th><th>Size</th><th>Status</th></tr></thead>
        <tbody id="backupsBody"></tbody>
      </table>
    </section>

    <section class="card">
      <h2>Isolated Recovery Drills</h2>
      <table>
        <thead><tr><th>Drill ID</th><th>Executed By</th><th>Actual RTO (s)</th><th>RTO Met</th><th>Status</th></tr></thead>
        <tbody id="drillsBody"></tbody>
      </table>
    </section>

    <section class="card">
      <h2>Manual Operational Fallback Procedures</h2>
      <table>
        <thead><tr><th>ID</th><th>Workflow</th><th>Manual Fallback</th><th>Max Offline (h)</th></tr></thead>
        <tbody id="fallbackBody"></tbody>
      </table>
    </section>
  </main>
  <script>
    const headers = { 'Content-Type': 'application/json', 'X-User-Role': 'admin' };
    function setStatus(msg) { document.getElementById('statusBanner').textContent = msg; }

    async function loadDRData() {
      const [targets, backups, drills, escalation, fallbacks] = await Promise.all([
        fetch('/api/v1/disaster-recovery/targets', { headers }).then(r => r.json()),
        fetch('/api/v1/disaster-recovery/backups', { headers }).then(r => r.json()),
        fetch('/api/v1/disaster-recovery/drills', { headers }).then(r => r.json()),
        fetch('/api/v1/disaster-recovery/escalation', { headers }).then(r => r.json()),
        fetch('/api/v1/disaster-recovery/fallback-procedures', { headers }).then(r => r.json()),
      ]);
      document.getElementById('targetsSummary').innerHTML =
        `<p><strong>Proposed RTO:</strong> ${targets.rto_minutes} min | <strong>Proposed RPO:</strong> ${targets.rpo_minutes} min | <strong>Retention:</strong> ${targets.retention_days} days</p>` +
        `<p><strong>Org Approval:</strong> <span class="badge ${targets.approval_status === 'approved' ? 'badge-ok' : 'badge-warn'}">${targets.approval_status}</span></p>`;
      document.getElementById('escalationBody').innerHTML = escalation.map(e =>
        `<tr><td>L${e.level}</td><td>${e.role}</td><td>${e.response_sla_minutes}m</td><td>${e.contact_channel}</td></tr>`
      ).join('');
      document.getElementById('backupsBody').innerHTML = backups.map(b =>
        `<tr><td>${b.backup_id}</td><td>${b.label}</td><td>${b.encrypted ? 'Yes' : 'No'}</td><td>${b.record_count}</td><td>${b.size_bytes} B</td><td><span class="badge ${b.status === 'verified' ? 'badge-ok' : 'badge-danger'}">${b.status}</span></td></tr>`
      ).join('') || '<tr><td colspan="6">No backups created yet.</td></tr>';
      document.getElementById('drillsBody').innerHTML = drills.map(d =>
        `<tr><td>${d.drill_id}</td><td>${d.executed_by}</td><td>${d.actual_rto_seconds}</td><td>${d.rto_met ? 'Yes' : 'No'}</td><td><span class="badge ${d.overall_status === 'PASS' ? 'badge-ok' : 'badge-danger'}">${d.overall_status}</span></td></tr>`
      ).join('') || '<tr><td colspan="5">No drills executed yet.</td></tr>';
      document.getElementById('fallbackBody').innerHTML = fallbacks.map(f =>
        `<tr><td>${f.procedure_id}</td><td>${f.workflow}</td><td>${f.manual_fallback}</td><td>${f.max_offline_hours}h</td></tr>`
      ).join('');
    }

    async function createBackup() {
      const res = await fetch('/api/v1/disaster-recovery/backups', {
        method: 'POST', headers, body: JSON.stringify({ label: 'manual-ui-backup', initiated_by: 'admin-ui' })
      });
      const data = await res.json();
      setStatus(`Encrypted backup ${data.backup_id} created and verified.`);
      await loadDRData();
    }

    async function runDrill() {
      const res = await fetch('/api/v1/disaster-recovery/drills?executed_by=admin-ui', { method: 'POST', headers });
      const data = await res.json();
      setStatus(`Recovery drill ${data.drill_id} completed with status: ${data.overall_status} (${data.actual_rto_seconds}s).`);
      await loadDRData();
    }

    loadDRData();
  </script>
</body>
</html>
"""


@disaster_recovery_ui_router.get("/disaster-recovery", response_class=HTMLResponse)
@disaster_recovery_ui_router.get("/ui/disaster-recovery", response_class=HTMLResponse)
def disaster_recovery_ui() -> HTMLResponse:
    return HTMLResponse(content=DISASTER_RECOVERY_UI_HTML)
