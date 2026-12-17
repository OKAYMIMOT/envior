"""HTML UI views for PR QA-35 — Reporting and Management Dashboard."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

reporting_ui_router = APIRouter(tags=["UI"])

REPORTING_DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear Food Bank — Reporting &amp; Management Dashboard (PR QA-35)</title>
  <style>
    :root {
      --bg: #f6f8fa;
      --surface: #ffffff;
      --border: #d0d7de;
      --text: #1f2328;
      --muted: #59636e;
      --primary: #0f4c81;
      --primary-hover: #0a365c;
      --success: #1a7f37;
      --warning: #9a6700;
      --danger: #cf222e;
      --radius: 8px;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    header {
      background: var(--primary);
      color: #fff;
      padding: 16px 24px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }
    header h1 { margin: 0; font-size: 1.25rem; }
    header nav a {
      color: #fff;
      text-decoration: none;
      margin-left: 16px;
      font-size: 0.9rem;
      opacity: 0.92;
    }
    header nav a:hover { text-decoration: underline; opacity: 1; }
    main { max-width: 1240px; margin: 24px auto; padding: 0 20px; }
    .toolbar {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px;
      margin-bottom: 20px;
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: flex-end;
    }
    .toolbar .field { display: flex; flex-direction: column; min-width: 160px; }
    .toolbar label { font-size: 0.8rem; font-weight: 600; color: var(--muted); margin-bottom: 4px; }
    .toolbar input, .toolbar select {
      padding: 7px 10px;
      border: 1px solid var(--border);
      border-radius: 6px;
      font-size: 0.9rem;
    }
    button {
      background: var(--primary);
      color: #fff;
      border: none;
      border-radius: 6px;
      padding: 8px 14px;
      font-size: 0.9rem;
      cursor: pointer;
    }
    button:hover { background: var(--primary-hover); }
    button.secondary { background: var(--muted); }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px;
    }
    .card h2 { margin: 0 0 8px 0; font-size: 0.95rem; color: var(--primary); }
    .kpi-value { font-size: 1.75rem; font-weight: 700; margin: 4px 0; }
    .kpi-sub { font-size: 0.82rem; color: var(--muted); }
    .notice {
      background: #eef6ff;
      border: 1px solid #b6d4fe;
      color: var(--primary);
      border-radius: var(--radius);
      padding: 10px 14px;
      font-size: 0.85rem;
      margin-bottom: 18px;
    }
    table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
    th, td { text-align: left; padding: 8px; border-bottom: 1px solid var(--border); }
    .badge {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }
    .badge-high { background: #ffebe9; color: var(--danger); }
    .badge-medium { background: #fff8c5; color: var(--warning); }
    .badge-ok { background: #dafbe1; color: var(--success); }
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Bank — Reporting &amp; Management Dashboard</h1>
    <nav>
      <a href="/ui/reporting">Reporting</a>
      <a href="/ui/intake">Intake</a>
      <a href="/ui/distributions">Distributions</a>
      <a href="/ui/donations">Donations</a>
      <a href="/ui/referrals">Referrals</a>
      <a href="/docs">OpenAPI Docs</a>
    </nav>
  </header>
  <main>
    <div class="notice">
      <strong>Privacy &amp; Reconciliation:</strong> All metrics reconcile directly against live operational records. Exports require an authorized management role and exclude personal information (PII).
    </div>
    <section class="toolbar" aria-label="Report filters and exports">
      <div class="field">
        <label for="start-date">Start Date</label>
        <input type="date" id="start-date" />
      </div>
      <div class="field">
        <label for="end-date">End Date</label>
        <input type="date" id="end-date" />
      </div>
      <div class="field">
        <label for="report-type">Export Scope</label>
        <select id="report-type">
          <option value="dashboard">Full Management Dashboard</option>
          <option value="households">Households</option>
          <option value="distributions">Distributions</option>
          <option value="assistance_requests">Assistance Requests</option>
          <option value="inventory">Inventory</option>
          <option value="donations">Donations</option>
          <option value="volunteers">Volunteers</option>
          <option value="food_waste">Food Waste</option>
          <option value="referrals">Referrals</option>
          <option value="outstanding_tasks">Outstanding Tasks</option>
        </select>
      </div>
      <div class="field">
        <label for="user-role">Export Role</label>
        <select id="user-role">
          <option value="manager">Manager (Authorized)</option>
          <option value="admin">Admin (Authorized)</option>
          <option value="coordinator">Coordinator (Authorized)</option>
          <option value="viewer">Viewer (Restricted)</option>
        </select>
      </div>
      <button id="apply-filter" type="button">Apply Filter</button>
      <button id="export-csv" type="button">Export CSV</button>
      <button id="export-pdf" type="button" class="secondary">Export PDF</button>
    </section>

    <section class="kpi-grid" id="kpi-grid">
      <div class="card"><h2>Households</h2><div class="kpi-value" id="kpi-households">-</div><div class="kpi-sub" id="kpi-households-sub">Loading...</div></div>
      <div class="card"><h2>Distributions</h2><div class="kpi-value" id="kpi-distributions">-</div><div class="kpi-sub" id="kpi-distributions-sub">Loading...</div></div>
      <div class="card"><h2>Assistance Requests</h2><div class="kpi-value" id="kpi-requests">-</div><div class="kpi-sub" id="kpi-requests-sub">Loading...</div></div>
      <div class="card"><h2>Inventory On Hand</h2><div class="kpi-value" id="kpi-inventory">-</div><div class="kpi-sub" id="kpi-inventory-sub">Loading...</div></div>
      <div class="card"><h2>Donations</h2><div class="kpi-value" id="kpi-donations">-</div><div class="kpi-sub" id="kpi-donations-sub">Loading...</div></div>
      <div class="card"><h2>Volunteers</h2><div class="kpi-value" id="kpi-volunteers">-</div><div class="kpi-sub" id="kpi-volunteers-sub">Loading...</div></div>
      <div class="card"><h2>Food Waste</h2><div class="kpi-value" id="kpi-waste">-</div><div class="kpi-sub" id="kpi-waste-sub">Loading...</div></div>
      <div class="card"><h2>Referrals</h2><div class="kpi-value" id="kpi-referrals">-</div><div class="kpi-sub" id="kpi-referrals-sub">Loading...</div></div>
    </section>

    <section class="card">
      <h2>Outstanding Operational Tasks</h2>
      <table>
        <thead>
          <tr><th>Task ID</th><th>Domain</th><th>Priority</th><th>Status</th><th>Summary</th></tr>
        </thead>
        <tbody id="tasks-body">
          <tr><td colspan="5">Loading outstanding tasks...</td></tr>
        </tbody>
      </table>
    </section>
  </main>
  <script>
    function buildQuery(extra) {
      const params = new URLSearchParams();
      const s = document.getElementById('start-date').value;
      const e = document.getElementById('end-date').value;
      if (s) params.set('start_date', s);
      if (e) params.set('end_date', e);
      if (extra) {
        Object.entries(extra).forEach(([k, v]) => params.set(k, v));
      }
      const qs = params.toString();
      return qs ? '?' + qs : '';
    }

    async function loadDashboard() {
      const res = await fetch('/api/v1/reports/dashboard' + buildQuery());
      if (!res.ok) return;
      const d = await res.json();
      document.getElementById('kpi-households').textContent = d.households.total_households;
      document.getElementById('kpi-households-sub').textContent = d.households.total_individuals + ' individuals';
      document.getElementById('kpi-distributions').textContent = d.distributions.completed_packages;
      document.getElementById('kpi-distributions-sub').textContent = d.distributions.total_packages + ' total packages';
      document.getElementById('kpi-requests').textContent = d.assistance_requests.total_requests;
      document.getElementById('kpi-requests-sub').textContent = d.assistance_requests.pending_requests + ' pending';
      document.getElementById('kpi-inventory').textContent = d.inventory.total_quantity_on_hand;
      document.getElementById('kpi-inventory-sub').textContent = d.inventory.total_lots + ' lots';
      document.getElementById('kpi-donations').textContent = '$' + d.donations.monetary_total_usd.toFixed(2);
      document.getElementById('kpi-donations-sub').textContent = d.donations.total_donations + ' donations';
      document.getElementById('kpi-volunteers').textContent = d.volunteers.active_volunteers;
      document.getElementById('kpi-volunteers-sub').textContent = d.volunteers.total_hours_logged + ' hrs logged';
      document.getElementById('kpi-waste').textContent = d.food_waste.total_damaged_units;
      document.getElementById('kpi-waste-sub').textContent = d.food_waste.affected_lots_count + ' affected lots';
      document.getElementById('kpi-referrals').textContent = d.referrals.total_referrals;
      document.getElementById('kpi-referrals-sub').textContent = d.referrals.open_referrals + ' open';

      const tbody = document.getElementById('tasks-body');
      tbody.innerHTML = '';
      if (!d.outstanding_tasks.items.length) {
        tbody.innerHTML = '<tr><td colspan="5">No outstanding tasks.</td></tr>';
      } else {
        d.outstanding_tasks.items.forEach(t => {
          const tr = document.createElement('tr');
          tr.innerHTML = '<td>' + t.task_id + '</td><td>' + t.domain + '</td><td><span class="badge badge-' + (t.priority === 'high' ? 'high' : 'medium') + '">' + t.priority + '</span></td><td>' + t.status + '</td><td>' + t.summary + '</td>';
          tbody.appendChild(tr);
        });
      }
    }

    async function downloadExport(fmt) {
      const reportType = document.getElementById('report-type').value;
      const role = document.getElementById('user-role').value;
      const url = '/api/v1/reports/export/' + fmt + buildQuery({ report_type: reportType });
      const res = await fetch(url, { headers: { 'X-User-Role': role } });
      if (!res.ok) {
        alert('Export denied (' + res.status + '): ' + (await res.text()));
        return;
      }
      const blob = await res.blob();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'harborlight_' + reportType + '_report.' + fmt;
      a.click();
    }

    document.getElementById('apply-filter').addEventListener('click', loadDashboard);
    document.getElementById('export-csv').addEventListener('click', () => downloadExport('csv'));
    document.getElementById('export-pdf').addEventListener('click', () => downloadExport('pdf'));
    loadDashboard();
  </script>
</body>
</html>
"""


@reporting_ui_router.get("/ui/reporting", response_class=HTMLResponse)
@reporting_ui_router.get("/reporting", response_class=HTMLResponse)
def reporting_dashboard_page() -> HTMLResponse:
    return HTMLResponse(content=REPORTING_DASHBOARD_HTML)
