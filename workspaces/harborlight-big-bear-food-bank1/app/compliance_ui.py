"""Operational Web UI for PR QA-29 — USDA, TEFAP and Compliance Support."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

compliance_ui_router = APIRouter(tags=["compliance-ui"])

COMPLIANCE_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — USDA, TEFAP & Compliance Support (PR QA-29)</title>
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
    .disclaimer {
      background: rgba(245, 158, 11, 0.12);
      border: 1px solid var(--warning);
      border-radius: 8px;
      padding: 0.75rem 1rem;
      font-size: 0.875rem;
      color: #fde68a;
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
    .badge-applicable { background: rgba(34,197,94,0.2); color: var(--success); }
    .badge-pending_org_confirmation { background: rgba(245,158,11,0.2); color: var(--warning); }
    .badge-not_applicable { background: rgba(148,163,184,0.2); color: var(--muted); }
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
      <div class="subtitle">PR QA-29: USDA, TEFAP &amp; Compliance Support</div>
    </div>
    <div class="actions">
      <a class="btn secondary" href="/ui">Inventory UI</a>
      <a class="btn secondary" href="/api/v1/compliance/audit-export?format=json" target="_blank">Export Audit JSON</a>
      <a class="btn secondary" href="/api/v1/compliance/audit-export?format=csv" target="_blank">Export Audit CSV</a>
      <button type="button" onclick="loadComplianceData()">Refresh Data</button>
    </div>
  </header>
  <main>
    <div class="disclaimer" role="note">
      <strong>Operational Notice:</strong> Harborlight software features support operational recordkeeping and audit readiness.
      Presence of a software capability does not by itself constitute legal or regulatory compliance.
    </div>

    <section class="card">
      <h2>Program Applicability &amp; Agreements (QA-23 Baseline)</h2>
      <table>
        <thead>
          <tr>
            <th>Program</th>
            <th>Governing Body</th>
            <th>Status</th>
            <th>Retention</th>
            <th>Agreement / Rationale</th>
          </tr>
        </thead>
        <tbody id="programs-body">
          <tr><td colspan="5">Loading programs...</td></tr>
        </tbody>
      </table>
    </section>

    <section class="card">
      <h2>Requirement-to-Feature Mapping</h2>
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>Program</th>
            <th>Governing Reference</th>
            <th>Requirement</th>
            <th>API Endpoint</th>
            <th>Verification Method</th>
          </tr>
        </thead>
        <tbody id="requirements-body">
          <tr><td colspan="6">Loading requirements...</td></tr>
        </tbody>
      </table>
    </section>

    <section class="card">
      <h2>Required Notices</h2>
      <table>
        <thead>
          <tr>
            <th>Notice ID</th>
            <th>Title</th>
            <th>Languages</th>
            <th>Location</th>
            <th>Verified</th>
          </tr>
        </thead>
        <tbody id="notices-body">
          <tr><td colspan="5">Loading notices...</td></tr>
        </tbody>
      </table>
    </section>
  </main>
  <script>
    async function loadComplianceData() {
      const [programsRes, reqsRes, noticesRes] = await Promise.all([
        fetch('/api/v1/compliance/programs'),
        fetch('/api/v1/compliance/requirements'),
        fetch('/api/v1/compliance/notices'),
      ]);
      const programs = await programsRes.json();
      const reqs = await reqsRes.json();
      const notices = await noticesRes.json();

      document.getElementById('programs-body').innerHTML = programs.map(p => `
        <tr>
          <td><strong>${p.program_name}</strong></td>
          <td>${p.governing_body}</td>
          <td><span class="badge badge-${p.applicability}">${p.applicability}</span></td>
          <td>${p.retention_years} yrs + current</td>
          <td>${p.agreement_reference || ''} — ${p.rationale}</td>
        </tr>
      `).join('');

      document.getElementById('requirements-body').innerHTML = reqs.map(r => `
        <tr>
          <td>${r.requirement_id}</td>
          <td>${r.program_code}</td>
          <td>${r.governing_reference}</td>
          <td>${r.requirement_summary}</td>
          <td><code>${r.api_endpoint}</code></td>
          <td>${r.verification_method}</td>
        </tr>
      `).join('');

      document.getElementById('notices-body').innerHTML = notices.map(n => `
        <tr>
          <td>${n.notice_id}</td>
          <td>${n.title}</td>
          <td>${n.languages.join(', ')}</td>
          <td>${n.posted_location || 'Not yet recorded'}</td>
          <td>${n.verified_posted ? 'Verified' : 'Pending'}</td>
        </tr>
      `).join('');
    }
    loadComplianceData();
  </script>
</body>
</html>
"""


@compliance_ui_router.get("/compliance", response_class=HTMLResponse)
def compliance_dashboard() -> HTMLResponse:
    return HTMLResponse(content=COMPLIANCE_UI_HTML)
