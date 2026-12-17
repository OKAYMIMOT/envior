"""Operational UI for PR QA-42 — Big Bear Operational Acceptance Testing."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

acceptance_ui_router = APIRouter(tags=["acceptance-ui"])

ACCEPTANCE_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Big Bear Operational Acceptance Testing (PR QA-42)</title>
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
    main { max-width: 1280px; margin: 1.5rem auto; padding: 0 1.5rem 3rem; display: grid; gap: 1.5rem; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.25rem;
    }
    .card h2 { margin: 0 0 0.75rem; font-size: 1rem; color: var(--primary); }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 1.25rem; }
    .grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 1rem; }
    .metric {
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 0.85rem 1rem;
    }
    .metric-label { font-size: 0.75rem; color: var(--muted); text-transform: uppercase; }
    .metric-value { font-size: 1.4rem; font-weight: 700; margin-top: 0.25rem; }
    .badge {
      display: inline-block;
      padding: 0.2rem 0.6rem;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
      text-transform: uppercase;
    }
    .badge-passed, .badge-accepted, .badge-resolved { background: rgba(34,197,94,0.2); color: var(--success); }
    .badge-pending, .badge-in_progress, .badge-ready_for_signoff { background: rgba(245,158,11,0.2); color: var(--warning); }
    .badge-failed, .badge-blocked, .badge-open { background: rgba(239,68,68,0.2); color: var(--danger); }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td { text-align: left; padding: 0.6rem 0.75rem; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    input, select, textarea {
      width: 100%;
      padding: 0.55rem 0.7rem;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--text);
      font-size: 0.875rem;
      margin-bottom: 0.65rem;
    }
    label { display: block; font-size: 0.8rem; color: var(--muted); margin-bottom: 0.25rem; }
    button {
      background: var(--primary);
      color: #0f172a;
      border: none;
      border-radius: 6px;
      padding: 0.55rem 1rem;
      font-weight: 600;
      font-size: 0.85rem;
      cursor: pointer;
    }
    button.secondary { background: var(--surface-alt); color: var(--text); }
    #status-banner {
      padding: 0.75rem 1rem;
      border-radius: 8px;
      background: var(--surface);
      border: 1px solid var(--border);
      font-size: 0.875rem;
      color: var(--muted);
    }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight — Big Bear Operational Acceptance Testing</h1>
      <p>PR QA-42 · End-to-End Workflow Verification, Staff Feedback, Blocker Resolution &amp; Organizational Sign-Off</p>
    </div>
    <div style="display:flex;gap:0.5rem;flex-wrap:wrap;">
      <button type="button" onclick="verifyAllMounted()">Verify Mounted Workflows</button>
      <button type="button" class="secondary" onclick="loadAcceptanceData()">Refresh Data</button>
    </div>
  </header>

  <main>
    <div id="status-banner" role="status" aria-live="polite">
      Loading Big Bear Operational Acceptance Testing status...
    </div>

    <section class="card">
      <h2>Acceptance Readiness Overview</h2>
      <div class="grid-4" id="summary-metrics"></div>
    </section>

    <section class="card">
      <h2>14-Domain Operational Workflow Verification</h2>
      <table>
        <thead>
          <tr>
            <th>Workflow</th>
            <th>Ref</th>
            <th>API Prefix</th>
            <th>Status</th>
            <th>Verified By</th>
            <th>Evidence</th>
          </tr>
        </thead>
        <tbody id="workflows-body"></tbody>
      </table>
    </section>

    <div class="grid-2">
      <section class="card">
        <h2>Record Staff Feedback</h2>
        <form id="feedback-form" onsubmit="submitFeedback(event)">
          <label for="fb-domain">Workflow Domain</label>
          <select id="fb-domain" name="domain"></select>
          <label for="fb-name">Staff Name</label>
          <input id="fb-name" name="staff_name" required placeholder="e.g. Maria Lopez" />
          <label for="fb-rating">Rating (1-5)</label>
          <input id="fb-rating" name="rating" type="number" min="1" max="5" value="5" required />
          <label for="fb-comments">Feedback Comments</label>
          <textarea id="fb-comments" name="comments" rows="3" required placeholder="Workflow matches pantry operations..."></textarea>
          <button type="submit">Submit Staff Feedback</button>
        </form>
      </section>

      <section class="card">
        <h2>Organizational Acceptance Sign-Off</h2>
        <form id="signoff-form" onsubmit="submitSignoff(event)">
          <label for="so-org">Organization</label>
          <input id="so-org" name="organization_name" value="Big Bear Food Bank" required />
          <label for="so-name">Authorized Signer Name</label>
          <input id="so-name" name="signer_name" required placeholder="e.g. Sarah Jenkins" />
          <label for="so-title">Signer Title</label>
          <input id="so-title" name="signer_title" required placeholder="e.g. Executive Director" />
          <label for="so-notes">Acceptance Notes</label>
          <textarea id="so-notes" name="conditions_or_notes" rows="2" placeholder="All tested workflows accepted."></textarea>
          <button type="submit">Record Organizational Acceptance</button>
        </form>
      </section>
    </div>

    <section class="card">
      <h2>Acceptance Blockers</h2>
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>Domain</th>
            <th>Title</th>
            <th>Severity</th>
            <th>Status</th>
            <th>Resolution</th>
          </tr>
        </thead>
        <tbody id="blockers-body"></tbody>
      </table>
    </section>
  </main>

  <script>
    async function loadAcceptanceData() {
      const banner = document.getElementById('status-banner');
      try {
        const [summaryRes, blockersRes] = await Promise.all([
          fetch('/api/v1/acceptance/summary'),
          fetch('/api/v1/acceptance/blockers')
        ]);
        const summary = await summaryRes.json();
        const blockers = await blockersRes.json();

        document.getElementById('summary-metrics').innerHTML = `
          <div class="metric"><div class="metric-label">Overall Status</div><div class="metric-value"><span class="badge badge-${summary.overall_status}">${summary.overall_status}</span></div></div>
          <div class="metric"><div class="metric-label">Workflows Passed</div><div class="metric-value">${summary.passed_domains} / ${summary.total_domains}</div></div>
          <div class="metric"><div class="metric-label">Open Blockers</div><div class="metric-value">${summary.open_blockers_count}</div></div>
          <div class="metric"><div class="metric-label">Staff Feedback</div><div class="metric-value">${summary.feedback_count}</div></div>
        `;

        const wfBody = document.getElementById('workflows-body');
        const fbSelect = document.getElementById('fb-domain');
        wfBody.innerHTML = summary.workflows.map(w => `
          <tr>
            <td>${w.title}</td>
            <td>${w.requirement_ref}</td>
            <td><code>${w.expected_route_prefix}</code></td>
            <td><span class="badge badge-${w.status}">${w.status}</span></td>
            <td>${w.verified_by || '—'}</td>
            <td>${w.evidence_notes || '—'}</td>
          </tr>
        `).join('');
        fbSelect.innerHTML = summary.workflows.map(w => `<option value="${w.domain}">${w.title}</option>`).join('');

        const blkBody = document.getElementById('blockers-body');
        blkBody.innerHTML = blockers.length ? blockers.map(b => `
          <tr>
            <td><code>${b.blocker_id}</code></td>
            <td>${b.domain}</td>
            <td>${b.title}</td>
            <td>${b.severity}</td>
            <td><span class="badge badge-${b.status}">${b.status}</span></td>
            <td>${b.resolution_notes || '—'}</td>
          </tr>
        `).join('') : '<tr><td colspan="6" style="color:var(--muted);">No acceptance blockers recorded.</td></tr>';

        banner.textContent = summary.ready_for_signoff
          ? 'All 14 operational workflows verified with zero open blockers. Ready for organizational sign-off.'
          : 'Blocking items: ' + (summary.blocking_reasons.join('; ') || 'Verification in progress.');
      } catch (err) {
        banner.textContent = 'Failed to load acceptance data: ' + err.message;
      }
    }

    async function verifyAllMounted() {
      await fetch('/api/v1/acceptance/workflows/verify-all-mounted?verified_by=Big%20Bear%20QA%20Lead', { method: 'POST' });
      await loadAcceptanceData();
    }

    async function submitFeedback(e) {
      e.preventDefault();
      const form = new FormData(e.target);
      await fetch('/api/v1/acceptance/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          domain: form.get('domain'),
          staff_name: form.get('staff_name'),
          rating: Number(form.get('rating')),
          comments: form.get('comments')
        })
      });
      e.target.reset();
      await loadAcceptanceData();
    }

    async function submitSignoff(e) {
      e.preventDefault();
      const form = new FormData(e.target);
      const res = await fetch('/api/v1/acceptance/signoff', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          organization_name: form.get('organization_name'),
          signer_name: form.get('signer_name'),
          signer_title: form.get('signer_title'),
          approved: true,
          conditions_or_notes: form.get('conditions_or_notes')
        })
      });
      if (!res.ok) {
        const err = await res.json();
        document.getElementById('status-banner').textContent = 'Sign-off blocked: ' + err.detail;
        return;
      }
      await loadAcceptanceData();
    }

    loadAcceptanceData();
  </script>
</body>
</html>
"""


@acceptance_ui_router.get("/acceptance", response_class=HTMLResponse)
@acceptance_ui_router.get("/ui/acceptance", response_class=HTMLResponse)
def acceptance_ui() -> HTMLResponse:
    """Serve the Big Bear Operational Acceptance Testing dashboard."""
    return HTMLResponse(content=ACCEPTANCE_UI_HTML)
