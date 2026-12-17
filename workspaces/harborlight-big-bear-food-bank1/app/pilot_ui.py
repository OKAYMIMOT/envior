"""Operational Web UI for PR QA-44 — Controlled Production Pilot."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

pilot_ui_router = APIRouter(tags=["pilot-ui"])

PILOT_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Controlled Production Pilot (QA-44)</title>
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
    header p { margin: 0.15rem 0 0; font-size: 0.85rem; color: var(--muted); }
    main { max-width: 1280px; margin: 1.5rem auto; padding: 0 1.25rem 2.5rem; display: grid; gap: 1.5rem; }
    .banner {
      background: rgba(245, 158, 11, 0.12);
      border: 1px solid var(--warning);
      border-radius: 10px;
      padding: 0.9rem 1.1rem;
      font-size: 0.9rem;
    }
    .grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 1rem; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 1.25rem; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.15rem;
    }
    .card h2 { margin: 0 0 0.75rem; font-size: 1rem; color: var(--primary); }
    .kpi-label { font-size: 0.8rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-value { font-size: 1.6rem; font-weight: 700; margin-top: 0.25rem; }
    .badge {
      display: inline-block;
      padding: 0.2rem 0.6rem;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }
    .badge-success { background: rgba(34, 197, 94, 0.2); color: var(--success); }
    .badge-warning { background: rgba(245, 158, 11, 0.2); color: var(--warning); }
    .badge-danger { background: rgba(239, 68, 68, 0.2); color: var(--danger); }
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
      padding: 0.55rem 0.95rem;
      font-size: 0.875rem;
      font-weight: 600;
      cursor: pointer;
    }
    button.secondary { background: var(--surface-alt); color: var(--text); }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td { text-align: left; padding: 0.6rem 0.5rem; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    #statusBanner { font-size: 0.875rem; color: var(--primary); min-height: 1.25rem; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight — Controlled Production Pilot</h1>
      <p>PR QA-44 · Big Bear Food Bank Parallel Rollout Governance</p>
    </div>
    <div style="display:flex;gap:0.75rem;align-items:center;">
      <select id="roleSelect" style="width:auto;margin:0;" aria-label="Active Role">
        <option value="executive_director">executive_director</option>
        <option value="admin">admin</option>
        <option value="staff">staff</option>
        <option value="readonly">readonly</option>
      </select>
      <button class="secondary" onclick="loadPilotData()">Refresh Data</button>
    </div>
  </header>

  <main>
    <div class="banner" role="alert">
      <strong>Parallel Pilot Safeguard:</strong> Harborlight is operating in controlled production pilot mode and is
      <strong>NOT</strong> automatically the organization's sole system of record. All pilot records must be reconciled
      against Big Bear Food Bank's approved existing process.
    </div>

    <div id="statusBanner" role="status" aria-live="polite"></div>

    <section class="grid-4">
      <div class="card"><div class="kpi-label">Pilot Stage</div><div class="kpi-value" id="kpiStage">—</div></div>
      <div class="card"><div class="kpi-label">Prerequisites Verified</div><div class="kpi-value" id="kpiPrereqs">—</div></div>
      <div class="card"><div class="kpi-label">Legacy Match Rate</div><div class="kpi-value" id="kpiMatchRate">—</div></div>
      <div class="card"><div class="kpi-label">Management Decision</div><div class="kpi-value" id="kpiDecision">—</div></div>
    </section>

    <section class="grid-2">
      <div class="card">
        <h2>Organizational Authorization</h2>
        <label for="authBy">Authorized By</label>
        <input id="authBy" value="Executive Director" />
        <label for="authTitle">Approver Title</label>
        <input id="authTitle" value="Executive Director, Big Bear Food Bank" />
        <label for="authScope">Approved Pilot Scope</label>
        <textarea id="authScope" rows="2">Parallel intake, inventory FEFO, and Wednesday pantry distribution pilot.</textarea>
        <button onclick="authorizePilot()">Record Authorization</button>
        <button class="secondary" style="margin-left:0.5rem;" onclick="startPilot()">Launch Controlled Pilot</button>
      </div>

      <div class="card">
        <h2>Management Pilot Decision</h2>
        <label for="decisionType">Decision</label>
        <select id="decisionType">
          <option value="continue">continue</option>
          <option value="expand">expand</option>
          <option value="pause">pause</option>
        </select>
        <label for="decidedBy">Decided By</label>
        <input id="decidedBy" value="Big Bear Management Committee" />
        <label for="decisionRationale">Rationale</label>
        <textarea id="decisionRationale" rows="2">Parallel reconciliation and operational metrics reviewed with leadership.</textarea>
        <label for="nextReviewDate">Next Review Date</label>
        <input id="nextReviewDate" value="2027-01-15" />
        <button onclick="submitDecision()">Record Decision</button>
      </div>
    </section>

    <section class="card">
      <h2>Pilot Prerequisites (QA-22 through QA-43 &amp; Operational Readiness)</h2>
      <table>
        <thead>
          <tr><th>Code</th><th>Requirement</th><th>Status</th><th>Verified By</th></tr>
        </thead>
        <tbody id="prereqBody"></tbody>
      </table>
    </section>

    <section class="grid-2">
      <div class="card">
        <h2>Parallel Record Comparisons</h2>
        <table>
          <thead>
            <tr><th>Domain</th><th>Harborlight ID</th><th>Legacy Ref</th><th>Result</th></tr>
          </thead>
          <tbody id="compBody"></tbody>
        </table>
      </div>
      <div class="card">
        <h2>Tracked Errors &amp; Usability Issues</h2>
        <table>
          <thead>
            <tr><th>Title</th><th>Category</th><th>Severity</th><th>Status</th></tr>
          </thead>
          <tbody id="issueBody"></tbody>
        </table>
      </div>
    </section>
  </main>

  <script>
    function headers() {
      return {
        'Content-Type': 'application/json',
        'X-User-Role': document.getElementById('roleSelect').value
      };
    }
    function setStatus(msg) {
      document.getElementById('statusBanner').textContent = msg;
    }
    async function loadPilotData() {
      try {
        const [sumRes, preRes, cmpRes, issRes] = await Promise.all([
          fetch('/api/v1/pilot/summary', { headers: headers() }),
          fetch('/api/v1/pilot/prerequisites', { headers: headers() }),
          fetch('/api/v1/pilot/comparisons', { headers: headers() }),
          fetch('/api/v1/pilot/issues', { headers: headers() })
        ]);
        const sum = await sumRes.json();
        document.getElementById('kpiStage').textContent = sum.stage;
        document.getElementById('kpiPrereqs').textContent = `${sum.prerequisites_verified} / ${sum.prerequisites_total}`;
        document.getElementById('kpiMatchRate').textContent = `${sum.match_rate_pct}%`;
        document.getElementById('kpiDecision').textContent = sum.management_decision.decision;

        const prereqs = await preRes.json();
        document.getElementById('prereqBody').innerHTML = prereqs.map(p => `
          <tr>
            <td>${p.code}</td>
            <td>${p.title}</td>
            <td><span class="badge ${p.status === 'verified' ? 'badge-success' : 'badge-warning'}">${p.status}</span></td>
            <td>${p.verified_by || '—'}</td>
          </tr>`).join('');

        const comps = await cmpRes.json();
        document.getElementById('compBody').innerHTML = comps.map(c => `
          <tr>
            <td>${c.domain}</td>
            <td>${c.harborlight_record_id}</td>
            <td>${c.legacy_reference_id}</td>
            <td><span class="badge ${c.matched ? 'badge-success' : 'badge-danger'}">${c.matched ? 'matched' : 'mismatch'}</span></td>
          </tr>`).join('') || '<tr><td colspan="4" style="color:var(--muted)">No comparisons recorded yet.</td></tr>';

        const issues = await issRes.json();
        document.getElementById('issueBody').innerHTML = issues.map(i => `
          <tr>
            <td>${i.title}</td>
            <td>${i.category}</td>
            <td>${i.severity}</td>
            <td><span class="badge ${i.status === 'resolved' ? 'badge-success' : 'badge-warning'}">${i.status}</span></td>
          </tr>`).join('') || '<tr><td colspan="4" style="color:var(--muted)">No issues logged.</td></tr>';
      } catch (err) {
        setStatus('Failed to refresh pilot data: ' + err);
      }
    }
    async function authorizePilot() {
      const res = await fetch('/api/v1/pilot/authorize', {
        method: 'POST',
        headers: headers(),
        body: JSON.stringify({
          authorized_by: document.getElementById('authBy').value,
          approver_title: document.getElementById('authTitle').value,
          scope_summary: document.getElementById('authScope').value,
          real_data_authorized: true
        })
      });
      setStatus(res.ok ? 'Organizational authorization recorded.' : 'Authorization error: ' + (await res.text()));
      await loadPilotData();
    }
    async function startPilot() {
      const res = await fetch('/api/v1/pilot/start', { method: 'POST', headers: headers() });
      setStatus(res.ok ? 'Controlled production pilot launched.' : 'Launch blocked: ' + (await res.text()));
      await loadPilotData();
    }
    async function submitDecision() {
      const res = await fetch('/api/v1/pilot/decision', {
        method: 'POST',
        headers: headers(),
        body: JSON.stringify({
          decision: document.getElementById('decisionType').value,
          decided_by: document.getElementById('decidedBy').value,
          rationale: document.getElementById('decisionRationale').value,
          next_review_date: document.getElementById('nextReviewDate').value
        })
      });
      setStatus(res.ok ? 'Management decision recorded.' : 'Decision error: ' + (await res.text()));
      await loadPilotData();
    }
    loadPilotData();
  </script>
</body>
</html>
"""


@pilot_ui_router.get("/pilot", response_class=HTMLResponse)
@pilot_ui_router.get("/ui/pilot", response_class=HTMLResponse)
def pilot_dashboard() -> HTMLResponse:
    return HTMLResponse(content=PILOT_HTML)
