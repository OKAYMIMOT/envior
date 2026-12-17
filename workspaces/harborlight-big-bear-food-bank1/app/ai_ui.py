"""Operational Web UI for the AI Operations Assistant (PR QA-34)."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

ai_ui_router = APIRouter(tags=["ai-assistant-ui"])

AI_ASSISTANT_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear Food Bank — AI Operations Assistant</title>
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
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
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
    header h1 { font-size: 1.25rem; color: var(--primary); }
    header p { font-size: 0.85rem; color: var(--muted); }
    main { max-width: 1280px; margin: 1.5rem auto; padding: 0 1.5rem; display: grid; gap: 1.5rem; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 1.5rem; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.25rem;
    }
    .card h2 { font-size: 1rem; color: var(--primary); margin-bottom: 0.75rem; }
    label { display: block; font-size: 0.85rem; color: var(--muted); margin: 0.5rem 0 0.25rem; }
    input, select, textarea {
      width: 100%;
      padding: 0.5rem 0.75rem;
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 6px;
      color: var(--text);
      font-size: 0.875rem;
    }
    textarea { min-height: 84px; resize: vertical; }
    button {
      margin-top: 0.75rem;
      padding: 0.5rem 1rem;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--primary);
      color: #0f172a;
      font-weight: 600;
      font-size: 0.875rem;
      cursor: pointer;
    }
    button.secondary { background: var(--surface-alt); color: var(--text); }
    .status-banner {
      padding: 0.75rem 1rem;
      border-radius: 8px;
      background: var(--surface);
      border: 1px solid var(--border);
      font-size: 0.875rem;
      color: var(--muted);
    }
    pre {
      margin-top: 0.75rem;
      padding: 0.75rem;
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 6px;
      font-size: 0.8rem;
      overflow-x: auto;
      white-space: pre-wrap;
    }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; margin-top: 0.75rem; }
    th, td { padding: 0.6rem; border-bottom: 1px solid var(--border); text-align: left; }
    th { color: var(--muted); font-weight: 600; }
    .badge {
      display: inline-block;
      padding: 0.15rem 0.6rem;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }
    .badge-ok { background: rgba(34,197,94,0.18); color: var(--success); }
    .badge-warn { background: rgba(245,158,11,0.18); color: var(--warning); }
    .badge-danger { background: rgba(239,68,68,0.18); color: var(--danger); }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight Big Bear Food Bank</h1>
      <p>PR QA-34 — AI Operations Assistant (Read-Only Retrieval, PII-Minimized, Human-Approval Gated)</p>
    </div>
    <div>
      <label for="roleSelect" style="display:inline;margin-right:0.5rem;">Active Role:</label>
      <select id="roleSelect" style="width:auto;display:inline-block;">
        <option value="staff">staff</option>
        <option value="admin">admin</option>
        <option value="case_manager">case_manager</option>
        <option value="intake_worker">intake_worker</option>
        <option value="volunteer">volunteer</option>
        <option value="readonly">readonly</option>
      </select>
      <button class="secondary" onclick="refreshAll()" style="margin-top:0;margin-left:0.5rem;">Refresh</button>
    </div>
  </header>

  <main>
    <div id="status" class="status-banner" role="status">
      Safety policy active: AI cannot independently approve assistance, distribute resources, modify inventory, or send external communications.
    </div>

    <div class="grid-2">
      <section class="card">
        <h2>Operational Query Assistant</h2>
        <label for="queryPrompt">Ask an operational question</label>
        <textarea id="queryPrompt" placeholder="e.g. Give me an inventory summary or operational report"></textarea>
        <button onclick="runQuery()">Run Authorized Query</button>
        <pre id="queryOutput">No query run yet.</pre>
      </section>

      <section class="card">
        <h2>Intake Extraction &amp; Missing Info</h2>
        <label for="intakeNotes">Raw Intake Notes (PII auto-redacted before processing)</label>
        <textarea id="intakeNotes" placeholder="e.g. Household of 4, speaks Spanish, gluten-free needed..."></textarea>
        <button onclick="runExtraction()">Extract Intake Fields</button>
        <pre id="intakeOutput">No extraction run yet.</pre>
      </section>
    </div>

    <section class="card">
      <h2>Human-Approval Action Proposals</h2>
      <table>
        <thead>
          <tr>
            <th>Proposal ID</th>
            <th>Action</th>
            <th>Summary</th>
            <th>Requested By</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody id="proposalsBody">
          <tr><td colspan="5" style="color:var(--muted);">No pending proposals.</td></tr>
        </tbody>
      </table>
    </section>

    <section class="card">
      <h2>AI Operations Audit Trail</h2>
      <table>
        <thead>
          <tr>
            <th>Audit ID</th>
            <th>Actor</th>
            <th>Action</th>
            <th>Outcome</th>
            <th>PII Redacted</th>
            <th>Details</th>
          </tr>
        </thead>
        <tbody id="auditBody">
          <tr><td colspan="6" style="color:var(--muted);">No audit entries yet.</td></tr>
        </tbody>
      </table>
    </section>
  </main>

  <script>
    function currentRole() {
      return document.getElementById('roleSelect').value;
    }
    async function runQuery() {
      const prompt = document.getElementById('queryPrompt').value.trim();
      if (!prompt) return;
      const res = await fetch('/api/v1/ai/query', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-User-Role': currentRole() },
        body: JSON.stringify({ prompt, actor_role: currentRole(), actor_id: 'ui-operator' })
      });
      const data = await res.json();
      document.getElementById('queryOutput').textContent = JSON.stringify(data, null, 2);
      refreshAll();
    }
    async function runExtraction() {
      const raw_notes = document.getElementById('intakeNotes').value.trim();
      if (!raw_notes) return;
      const res = await fetch('/api/v1/ai/intake/extract', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-User-Role': currentRole() },
        body: JSON.stringify({ raw_notes, actor_role: currentRole(), actor_id: 'ui-operator' })
      });
      const data = await res.json();
      document.getElementById('intakeOutput').textContent = JSON.stringify(data, null, 2);
      refreshAll();
    }
    async function refreshAll() {
      const pRes = await fetch('/api/v1/ai/proposals');
      if (pRes.ok) {
        const proposals = await pRes.json();
        const tbody = document.getElementById('proposalsBody');
        tbody.innerHTML = proposals.length
          ? proposals.map(p => `<tr><td>${p.proposal_id}</td><td>${p.action_type}</td><td>${p.summary}</td><td>${p.requested_by}</td><td><span class="badge badge-warn">${p.status}</span></td></tr>`).join('')
          : '<tr><td colspan="5" style="color:var(--muted);">No pending proposals.</td></tr>';
      }
      const aRes = await fetch('/api/v1/ai/audit', { headers: { 'X-User-Role': currentRole() } });
      if (aRes.ok) {
        const entries = await aRes.json();
        const tbody = document.getElementById('auditBody');
        tbody.innerHTML = entries.length
          ? entries.slice(0, 20).map(e => `<tr><td>${e.audit_id}</td><td>${e.actor_id} (${e.actor_role})</td><td>${e.action}</td><td><span class="badge badge-ok">${e.outcome}</span></td><td>${e.pii_redacted_count}</td><td>${e.details}</td></tr>`).join('')
          : '<tr><td colspan="6" style="color:var(--muted);">No audit entries yet.</td></tr>';
      }
    }
    refreshAll();
  </script>
</body>
</html>
"""


@ai_ui_router.get("/ai", response_class=HTMLResponse)
@ai_ui_router.get("/ui/ai", response_class=HTMLResponse)
def ai_assistant_ui() -> HTMLResponse:
    return HTMLResponse(content=AI_ASSISTANT_HTML)
