"""HTML UI views for Harborlight Big Bear Food Bank — Food Safety Management."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

ui_router = APIRouter(tags=["UI"])

FOOD_SAFETY_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear Food Bank — Food Safety Management (PR QA-27)</title>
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
    main { max-width: 1180px; margin: 24px auto; padding: 0 20px; }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 20px;
      margin-bottom: 24px;
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 18px;
    }
    .card h2 { margin-top: 0; font-size: 1.05rem; color: var(--primary); }
    label { display: block; font-size: 0.85rem; font-weight: 600; margin-top: 10px; }
    input, select, textarea {
      width: 100%;
      padding: 8px 10px;
      margin-top: 4px;
      border: 1px solid var(--border);
      border-radius: 6px;
      font-size: 0.9rem;
    }
    button {
      margin-top: 12px;
      background: var(--primary);
      color: #fff;
      border: none;
      border-radius: 6px;
      padding: 9px 14px;
      font-size: 0.9rem;
      cursor: pointer;
    }
    button:hover { background: var(--primary-hover); }
    .badge {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }
    .badge-ok { background: #dafbe1; color: var(--success); }
    .badge-warn { background: #fff8c5; color: var(--warning); }
    .badge-danger { background: #ffebe9; color: var(--danger); }
    table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
    th, td { text-align: left; padding: 8px; border-bottom: 1px solid var(--border); }
    .status-msg { font-size: 0.85rem; margin-top: 8px; color: var(--muted); }
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Bank — Food Safety Management</h1>
    <nav>
      <a href="/ui">Dashboard</a>
      <a href="/api/v1/food-safety/alerts">Alerts API</a>
      <a href="/api/v1/food-safety/audit">Audit Log API</a>
      <a href="/docs">OpenAPI Docs</a>
    </nav>
  </header>
  <main>
    <div class="grid">
      <section class="card">
        <h2>Register Refrigeration / Freezer Unit</h2>
        <form id="equipment-form">
          <label for="eq-name">Unit Name</label>
          <input id="eq-name" required placeholder="Walk-in Cooler #1" />
          <label for="eq-type">Type</label>
          <select id="eq-type">
            <option value="refrigerator">Refrigerator</option>
            <option value="freezer">Freezer</option>
          </select>
          <label for="eq-loc">Location</label>
          <input id="eq-loc" required placeholder="Main Storage" />
          <label for="eq-min">Min Temp (F)</label>
          <input id="eq-min" type="number" step="0.1" value="33" required />
          <label for="eq-max">Max Temp (F)</label>
          <input id="eq-max" type="number" step="0.1" value="40" required />
          <label for="eq-staff">Configured By</label>
          <input id="eq-staff" required placeholder="qa-lead" />
          <button type="submit">Save Equipment</button>
          <div id="eq-msg" class="status-msg"></div>
        </form>
      </section>

      <section class="card">
        <h2>Record Temperature Reading</h2>
        <form id="temp-form">
          <label for="tmp-eq">Equipment</label>
          <select id="tmp-eq" required></select>
          <label for="tmp-val">Temperature (F)</label>
          <input id="tmp-val" type="number" step="0.1" required placeholder="37.5" />
          <label for="tmp-staff">Recorded By</label>
          <input id="tmp-staff" required placeholder="staff-member" />
          <label for="tmp-notes">Notes</label>
          <input id="tmp-notes" placeholder="Morning check" />
          <button type="submit">Log Temperature</button>
          <div id="tmp-msg" class="status-msg"></div>
        </form>
      </section>

      <section class="card">
        <h2>Check Lot Distribution Eligibility</h2>
        <form id="lot-form">
          <label for="lot-id">Inventory Lot ID</label>
          <input id="lot-id" required placeholder="LOT-2026-001" />
          <button type="submit">Check Eligibility</button>
          <div id="lot-msg" class="status-msg"></div>
        </form>
      </section>
    </div>

    <section class="card" style="margin-bottom: 20px;">
      <h2>Active Food Safety Alerts</h2>
      <table>
        <thead>
          <tr><th>Severity</th><th>Type</th><th>Message</th><th>Status</th></tr>
        </thead>
        <tbody id="alerts-body">
          <tr><td colspan="4">Loading alerts...</td></tr>
        </tbody>
      </table>
    </section>

    <section class="card">
      <h2>Recent Temperature Readings</h2>
      <table>
        <thead>
          <tr><th>Equipment</th><th>Temp (F)</th><th>Range</th><th>Staff</th><th>Status</th></tr>
        </thead>
        <tbody id="temps-body">
          <tr><td colspan="5">Loading readings...</td></tr>
        </tbody>
      </table>
    </section>
  </main>

  <script>
    async function refreshData() {
      const [eqRes, tmpRes, altRes] = await Promise.all([
        fetch('/api/v1/food-safety/equipment'),
        fetch('/api/v1/food-safety/temperatures'),
        fetch('/api/v1/food-safety/alerts')
      ]);
      const equipment = await eqRes.json();
      const temps = await tmpRes.json();
      const alerts = await altRes.json();

      const sel = document.getElementById('tmp-eq');
      sel.innerHTML = equipment.length
        ? equipment.map(e => `<option value="${e.id}">${e.name} (${e.equipment_type})</option>`).join('')
        : '<option value="">No equipment registered</option>';

      const altBody = document.getElementById('alerts-body');
      altBody.innerHTML = alerts.length
        ? alerts.map(a => `
            <tr>
              <td><span class="badge ${a.severity === 'critical' ? 'badge-danger' : 'badge-warn'}">${a.severity}</span></td>
              <td>${a.alert_type}</td>
              <td>${a.message}</td>
              <td>${a.acknowledged ? 'Acknowledged' : 'Open'}</td>
            </tr>`).join('')
        : '<tr><td colspan="4">No alerts recorded.</td></tr>';

      const tmpBody = document.getElementById('temps-body');
      tmpBody.innerHTML = temps.length
        ? temps.map(t => `
            <tr>
              <td>${t.equipment_id}</td>
              <td>${t.temperature_f.toFixed(1)}F</td>
              <td>${t.min_temp_f}F - ${t.max_temp_f}F</td>
              <td>${t.recorded_by}</td>
              <td><span class="badge ${t.out_of_range ? 'badge-danger' : 'badge-ok'}">${t.out_of_range ? 'OUT OF RANGE' : 'OK'}</span></td>
            </tr>`).join('')
        : '<tr><td colspan="5">No readings recorded.</td></tr>';
    }

    document.getElementById('equipment-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const res = await fetch('/api/v1/food-safety/equipment', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: document.getElementById('eq-name').value,
          equipment_type: document.getElementById('eq-type').value,
          location: document.getElementById('eq-loc').value,
          min_temp_f: parseFloat(document.getElementById('eq-min').value),
          max_temp_f: parseFloat(document.getElementById('eq-max').value),
          created_by: document.getElementById('eq-staff').value
        })
      });
      document.getElementById('eq-msg').textContent = res.ok ? 'Equipment registered.' : 'Failed to register equipment.';
      await refreshData();
    });

    document.getElementById('temp-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const res = await fetch('/api/v1/food-safety/temperatures', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          equipment_id: document.getElementById('tmp-eq').value,
          temperature_f: parseFloat(document.getElementById('tmp-val').value),
          recorded_by: document.getElementById('tmp-staff').value,
          notes: document.getElementById('tmp-notes').value
        })
      });
      document.getElementById('tmp-msg').textContent = res.ok ? 'Temperature logged.' : 'Failed to log temperature.';
      await refreshData();
    });

    document.getElementById('lot-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const lotId = encodeURIComponent(document.getElementById('lot-id').value);
      const res = await fetch(`/api/v1/food-safety/lots/${lotId}/distribution-eligibility`);
      const data = await res.json();
      document.getElementById('lot-msg').textContent = data.eligible
        ? `Lot ${data.lot_id} is ELIGIBLE for distribution.`
        : `Lot ${data.lot_id} is BLOCKED: ${data.reasons.join('; ')}`;
    });

    refreshData();
  </script>
</body>
</html>
"""


@ui_router.get("/", response_class=HTMLResponse)
@ui_router.get("/ui", response_class=HTMLResponse)
def food_safety_dashboard() -> HTMLResponse:
    return HTMLResponse(content=FOOD_SAFETY_HTML)
