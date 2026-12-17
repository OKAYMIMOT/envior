"""Operational web UI for PR QA-33 — Communication & Notification Center."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

communication_ui_router = APIRouter(tags=["communications-ui"])

COMMUNICATIONS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Communication &amp; Notification Center</title>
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
    header h1 { margin: 0; font-size: 1.25rem; color: var(--primary); }
    header p { margin: 0.2rem 0 0; font-size: 0.85rem; color: var(--muted); }
    main { max-width: 1280px; margin: 1.5rem auto; padding: 0 1.5rem 2rem; }
    .controls { display: flex; gap: 0.75rem; align-items: center; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 1.5rem; margin-bottom: 1.5rem; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.25rem;
      margin-bottom: 1.5rem;
    }
    .card h2 { margin: 0 0 1rem; font-size: 1rem; color: var(--primary); }
    label { display: block; font-size: 0.85rem; color: var(--muted); margin-bottom: 0.25rem; }
    input, select, textarea {
      width: 100%;
      background: var(--bg);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.5rem 0.65rem;
      font-size: 0.875rem;
      margin-bottom: 0.75rem;
    }
    button {
      background: var(--primary);
      color: #0f172a;
      border: none;
      border-radius: 6px;
      padding: 0.5rem 1rem;
      font-weight: 600;
      font-size: 0.875rem;
      cursor: pointer;
    }
    button.secondary { background: var(--surface-alt); color: var(--text); }
    button.warn { background: var(--warning); color: #0f172a; }
    .status-banner {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.75rem 1rem;
      margin-bottom: 1.5rem;
      font-size: 0.875rem;
    }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td { text-align: left; padding: 0.6rem; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    .badge {
      display: inline-block;
      padding: 0.15rem 0.55rem;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }
    .badge-sent, .badge-delivered, .badge-test_sent { background: rgba(34,197,94,0.2); color: var(--success); }
    .badge-failed { background: rgba(239,68,68,0.2); color: var(--danger); }
    .badge-suppressed, .badge-retrying, .badge-queued { background: rgba(245,158,11,0.2); color: var(--warning); }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight — Communication &amp; Notification Center</h1>
      <p>PR QA-33 · Permission-Controlled, Auditable, Recoverable Messaging</p>
    </div>
    <div class="controls">
      <label for="role-select" style="margin:0;">Role</label>
      <select id="role-select" style="width:auto;margin:0;">
        <option value="admin">admin</option>
        <option value="staff" selected>staff</option>
        <option value="case_manager">case_manager</option>
        <option value="volunteer">volunteer</option>
        <option value="readonly">readonly</option>
      </select>
      <button class="secondary" onclick="refreshAll()">Refresh Data</button>
    </div>
  </header>
  <main>
    <div id="status-banner" class="status-banner" role="status">Ready.</div>
    <div class="grid-2">
      <section class="card">
        <h2>Send Communication</h2>
        <label for="recipient-id">Recipient ID</label>
        <input id="recipient-id" placeholder="e.g. household-101 or staff-01" />
        <label for="channel-select">Channel</label>
        <select id="channel-select">
          <option value="email">email</option>
          <option value="sms">sms</option>
          <option value="internal">internal</option>
        </select>
        <label for="subject-input">Subject</label>
        <input id="subject-input" placeholder="Notification subject" />
        <label for="body-input">Message Body</label>
        <textarea id="body-input" rows="3" placeholder="Enter message body..."></textarea>
        <label><input type="checkbox" id="test-mode" checked style="width:auto;margin-right:0.4rem;" /> Test Mode (no external provider call)</label>
        <button onclick="sendMessage()">Send Notification</button>
      </section>
      <section class="card">
        <h2>Provider Configuration</h2>
        <table>
          <thead>
            <tr><th>Channel</th><th>Provider</th><th>Approved</th><th>Enabled</th><th>Test Mode</th></tr>
          </thead>
          <tbody id="providers-body"></tbody>
        </table>
      </section>
    </div>
    <section class="card">
      <h2>Communication History &amp; Delivery Tracking</h2>
      <table>
        <thead>
          <tr><th>Message ID</th><th>Recipient</th><th>Channel</th><th>Status</th><th>Attempts</th><th>Action</th></tr>
        </thead>
        <tbody id="history-body"></tbody>
      </table>
    </section>
  </main>
  <script>
    function currentRole() { return document.getElementById('role-select').value; }
    function setStatus(msg) { document.getElementById('status-banner').textContent = msg; }
    async function refreshAll() {
      const [provRes, histRes] = await Promise.all([
        fetch('/api/v1/communications/providers'),
        fetch('/api/v1/communications/history')
      ]);
      const providers = await provRes.json();
      const history = await histRes.json();
      document.getElementById('providers-body').innerHTML = providers.map(p =>
        `<tr><td>${p.channel}</td><td>${p.provider_name}</td><td>${p.approved}</td><td>${p.enabled}</td><td>${p.test_mode}</td></tr>`
      ).join('');
      document.getElementById('history-body').innerHTML = history.map(m =>
        `<tr><td>${m.message_id}</td><td>${m.recipient_id}</td><td>${m.channel}</td>` +
        `<td><span class="badge badge-${m.status}">${m.status}</span></td><td>${m.attempt_count}</td>` +
        `<td>${m.status === 'failed' ? `<button class="warn" onclick="retryMsg('${m.message_id}')">Retry</button>` : '-'}</td></tr>`
      ).join('');
    }
    async function sendMessage() {
      const payload = {
        recipient_id: document.getElementById('recipient-id').value.trim(),
        channel: document.getElementById('channel-select').value,
        subject: document.getElementById('subject-input').value.trim(),
        body: document.getElementById('body-input').value.trim(),
        test_mode: document.getElementById('test-mode').checked
      };
      const res = await fetch('/api/v1/communications/send', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Role': currentRole() },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      setStatus(res.ok ? `Message ${data.message_id} status: ${data.status}` : `Error: ${data.detail}`);
      await refreshAll();
    }
    async function retryMsg(id) {
      const res = await fetch(`/api/v1/communications/${id}/retry`, {
        method: 'POST',
        headers: { 'X-Role': currentRole() }
      });
      const data = await res.json();
      setStatus(res.ok ? `Retried ${id} -> ${data.status}` : `Retry error: ${data.detail}`);
      await refreshAll();
    }
    refreshAll();
  </script>
</body>
</html>
"""


@communication_ui_router.get("/communications", response_class=HTMLResponse)
@communication_ui_router.get("/ui/communications", response_class=HTMLResponse)
def communications_ui() -> HTMLResponse:
    return HTMLResponse(content=COMMUNICATIONS_HTML)
