"""Embeddable HTML UI for Incident & On-Call Ops Portal."""

from __future__ import annotations

UI_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Incident Pulse Ops</title>
  <style>
    :root { --bg:#0d1117; --panel:#161b22; --border:#30363d; --text:#e6edf3; --muted:#8b949e; --accent:#2f81f7; --warn:#d29922; --danger:#f85149; --ok:#3fb950; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); padding:20px; }
    header { display:flex; justify-content:space-between; align-items:center; margin-bottom:20px; border-bottom:1px solid var(--border); padding-bottom:12px; }
    .grid { display:grid; grid-template-columns:1fr 2fr; gap:16px; }
    .card { background:var(--panel); border:1px solid var(--border); border-radius:10px; padding:16px; }
    input, select, textarea { width:100%; background:#0d1117; color:var(--text); border:1px solid var(--border); border-radius:6px; padding:8px; margin:6px 0 12px; }
    button { background:var(--accent); color:#fff; border:none; border-radius:6px; padding:8px 12px; cursor:pointer; font-weight:600; }
    button.sec { background:#21262d; border:1px solid var(--border); }
    button.warn { background:var(--warn); color:#0d1117; }
    button.ok { background:var(--ok); color:#0d1117; }
    .row { border:1px solid var(--border); border-radius:8px; padding:12px; margin-bottom:10px; }
    .badge { display:inline-block; padding:2px 8px; border-radius:999px; font-size:12px; font-weight:700; margin-right:6px; }
    .SEV1 { background:var(--danger); color:#fff; }
    .SEV2 { background:var(--warn); color:#0d1117; }
    .SEV3 { background:var(--accent); color:#fff; }
    .SEV4 { background:#30363d; color:#fff; }
    pre { background:#0d1117; border:1px solid var(--border); padding:12px; border-radius:8px; overflow:auto; white-space:pre-wrap; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1 style="margin:0;font-size:20px;">Incident Pulse Ops</h1>
      <span style="color:var(--muted);font-size:13px;">Real-time alert triage, SLA timers, escalations, runbooks &amp; post-mortems</span>
    </div>
    <button type="button" class="sec" onclick="refreshAll()">Refresh</button>
  </header>
  <div class="grid">
    <section class="card">
      <h2 style="margin-top:0;font-size:16px;">Trigger Alert / Incident</h2>
      <form id="create-form" onsubmit="createIncident(event)">
        <label>Title<input id="title" required placeholder="API 5xx spike in us-east-1" /></label>
        <label>Service<input id="service" required placeholder="checkout-api" /></label>
        <label>Severity
          <select id="severity"><option>SEV1</option><option selected>SEV2</option><option>SEV3</option><option>SEV4</option></select>
        </label>
        <label>Runbook URL<input id="runbook_url" value="https://runbooks.internal/triage" /></label>
        <label>Summary<textarea id="summary" rows="2" placeholder="Observed elevated latency and 502 responses"></textarea></label>
        <button type="submit">Trigger Incident</button>
      </form>
      <div id="policies" style="margin-top:16px;font-size:13px;color:var(--muted);"></div>
    </section>
    <section class="card">
      <h2 style="margin-top:0;font-size:16px;">Active Incident Queue</h2>
      <div id="queue">Loading...</div>
      <div id="postmortem-box" style="display:none;margin-top:16px;">
        <h3 style="margin:0 0 8px;font-size:14px;">Post-Mortem Markdown Export</h3>
        <pre id="postmortem-md"></pre>
      </div>
    </section>
  </div>
  <script>
    async function refreshAll() {
      const [incRes, polRes] = await Promise.all([fetch('/api/v1/incidents'), fetch('/api/v1/policies')]);
      const incidents = await incRes.json();
      const policies = await polRes.json();
      document.getElementById('policies').innerHTML = '<strong>Escalation Policies:</strong> ' + policies.map(p => `${p.name} (${p.primary_oncall} -> ${p.secondary_oncall} @ ${p.escalate_after_minutes}m)`).join(' | ');
      const q = document.getElementById('queue');
      if (!incidents.length) { q.innerHTML = '<p style="color:var(--muted)">No active incidents.</p>'; return; }
      q.innerHTML = incidents.map(i => `
        <div class="row">
          <div><span class="badge ${i.severity}">${i.severity}</span><strong>${i.id}</strong> — ${i.title} <span style="color:var(--muted)">(${i.service})</span></div>
          <div style="font-size:12px;color:var(--muted);margin:6px 0;">Status: <strong>${i.status}</strong> | Assignee: ${i.assignee} (L${i.escalation_level}) | SLA Remaining: ${i.sla_remaining_minutes}m | <a href="${i.runbook_url}" target="_blank" rel="noreferrer" style="color:var(--accent)">Runbook</a></div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="sec" onclick="act('${i.id}','ack')">Acknowledge</button>
            <button type="button" class="warn" onclick="act('${i.id}','escalate')">Escalate</button>
            <button type="button" class="ok" onclick="act('${i.id}','resolve')">Resolve</button>
            <button type="button" class="sec" onclick="exportPm('${i.id}')">Export Post-Mortem</button>
          </div>
        </div>
      `).join('');
    }
    async function createIncident(ev) {
      ev.preventDefault();
      await fetch('/api/v1/incidents', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          title: document.getElementById('title').value,
          service: document.getElementById('service').value,
          severity: document.getElementById('severity').value,
          runbook_url: document.getElementById('runbook_url').value,
          summary: document.getElementById('summary').value
        })
      });
      document.getElementById('create-form').reset();
      await refreshAll();
    }
    async function act(id, action) {
      await fetch(`/api/v1/incidents/${id}/${action}`, { method: 'POST' });
      await refreshAll();
    }
    async function exportPm(id) {
      const r = await fetch(`/api/v1/incidents/${id}/postmortem`);
      const data = await r.json();
      document.getElementById('postmortem-box').style.display = 'block';
      document.getElementById('postmortem-md').textContent = data.markdown;
    }
    refreshAll();
  </script>
</body>
</html>
"""
