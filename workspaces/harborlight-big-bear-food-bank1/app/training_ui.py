"""HTML UI view for PR QA-30 — Staff and Volunteer Training Management."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

training_ui_router = APIRouter(tags=["UI"])

TRAINING_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear Food Bank — Staff &amp; Volunteer Training (PR QA-30)</title>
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
      padding: 16px 24px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }
    header h1 { margin: 0; font-size: 1.25rem; color: var(--primary); }
    header .subtitle { font-size: 0.85rem; color: var(--muted); }
    main { max-width: 1280px; margin: 24px auto; padding: 0 20px; }
    .status-banner {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 10px 14px;
      margin-bottom: 18px;
      font-size: 0.875rem;
      color: var(--muted);
    }
    .grid-2 {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
      gap: 20px;
      margin-bottom: 24px;
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 18px;
      margin-bottom: 20px;
    }
    .card h2 { margin: 0 0 12px 0; font-size: 1rem; color: var(--primary); }
    label { display: block; font-size: 0.82rem; color: var(--muted); margin-top: 10px; }
    input, select {
      width: 100%;
      padding: 8px 10px;
      margin-top: 4px;
      background: var(--bg);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      font-size: 0.875rem;
    }
    button {
      margin-top: 14px;
      padding: 8px 14px;
      border: none;
      border-radius: 6px;
      background: var(--primary);
      color: #0f172a;
      font-weight: 600;
      font-size: 0.875rem;
      cursor: pointer;
    }
    button.secondary {
      background: var(--surface-alt);
      color: var(--text);
      margin-top: 0;
    }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.85rem;
    }
    th, td {
      text-align: left;
      padding: 10px 8px;
      border-bottom: 1px solid var(--border);
    }
    th { color: var(--muted); font-weight: 600; }
    .badge {
      display: inline-block;
      padding: 2px 10px;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }
    .badge-ok { background: rgba(34, 197, 94, 0.2); color: var(--success); }
    .badge-warn { background: rgba(245, 158, 11, 0.2); color: var(--warning); }
    .badge-danger { background: rgba(239, 68, 68, 0.2); color: var(--danger); }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight Big Bear Food Bank</h1>
      <div class="subtitle">PR QA-30 — Staff &amp; Volunteer Training Management (Privacy-Minimized)</div>
    </div>
    <button class="secondary" onclick="refreshAll()">Refresh Data</button>
  </header>
  <main>
    <div id="status" class="status-banner" role="status">
      Ready. Operational views exclude personal contact details (email, phone, emergency contact).
    </div>

    <div class="grid-2">
      <section class="card">
        <h2>Register Staff / Volunteer</h2>
        <form id="personForm">
          <label>Display Name<input id="pName" required placeholder="Alex Rivera" /></label>
          <label>Type
            <select id="pType">
              <option value="volunteer">Volunteer</option>
              <option value="staff">Staff</option>
            </select>
          </label>
          <label>Operational Role
            <select id="pRole">
              <option value="distribution_volunteer">Distribution Volunteer</option>
              <option value="intake_volunteer">Intake Volunteer</option>
              <option value="inventory_specialist">Inventory Specialist</option>
              <option value="food_safety_lead">Food Safety Lead</option>
              <option value="coordinator">Coordinator</option>
              <option value="admin">Admin</option>
            </select>
          </label>
          <button type="submit">Add Personnel</button>
        </form>
      </section>

      <section class="card">
        <h2>Log Training Record</h2>
        <form id="trainingForm">
          <label>Person ID<input id="tPersonId" required placeholder="per-..." /></label>
          <label>Training Title<input id="tTitle" required placeholder="Food Handler Safety" /></label>
          <label>Category
            <select id="tCategory">
              <option value="food_safety">Food Safety</option>
              <option value="civil_rights">Civil Rights</option>
              <option value="intake_privacy">Intake Privacy</option>
              <option value="inventory_fefo">Inventory FEFO</option>
              <option value="safety_emergency">Safety &amp; Emergency</option>
              <option value="orientation">Orientation</option>
            </select>
          </label>
          <label>Completion Date<input id="tCompleted" type="date" required /></label>
          <label>Expiration Date (Optional)<input id="tExpires" type="date" /></label>
          <button type="submit">Save Training Record</button>
        </form>
      </section>
    </div>

    <section class="card">
      <h2>Personnel Directory (Privacy-Minimized)</h2>
      <table>
        <thead>
          <tr><th>ID</th><th>Name</th><th>Type</th><th>Role</th><th>Status</th></tr>
        </thead>
        <tbody id="personnelBody"></tbody>
      </table>
    </section>

    <section class="card">
      <h2>Training Reminders (Expired, Expiring Soon &amp; Missing Required)</h2>
      <table>
        <thead>
          <tr><th>Person</th><th>Role</th><th>Type</th><th>Category</th><th>Detail</th></tr>
        </thead>
        <tbody id="remindersBody"></tbody>
      </table>
    </section>
  </main>

  <script>
    const statusEl = document.getElementById("status");
    async function refreshAll() {
      try {
        const [pRes, rRes] = await Promise.all([
          fetch("/api/v1/training/personnel"),
          fetch("/api/v1/training/reminders")
        ]);
        const personnel = await pRes.json();
        const reminders = await rRes.json();
        document.getElementById("personnelBody").innerHTML = personnel.map(p => `
          <tr>
            <td>${p.person_id}</td>
            <td>${p.display_name}</td>
            <td>${p.person_type}</td>
            <td>${p.role}</td>
            <td><span class="badge ${p.active ? 'badge-ok' : 'badge-warn'}">${p.active ? 'active' : 'inactive'}</span></td>
          </tr>
        `).join("") || '<tr><td colspan="5">No personnel registered yet.</td></tr>';

        document.getElementById("remindersBody").innerHTML = reminders.map(r => `
          <tr>
            <td>${r.display_name} (${r.person_id})</td>
            <td>${r.role}</td>
            <td><span class="badge ${r.reminder_type === 'expired' ? 'badge-danger' : 'badge-warn'}">${r.reminder_type}</span></td>
            <td>${r.category}</td>
            <td>${r.title}</td>
          </tr>
        `).join("") || '<tr><td colspan="5">No active training reminders.</td></tr>';
      } catch (err) {
        statusEl.textContent = "Error loading training data: " + err;
      }
    }

    document.getElementById("personForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const res = await fetch("/api/v1/training/personnel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          display_name: document.getElementById("pName").value,
          person_type: document.getElementById("pType").value,
          role: document.getElementById("pRole").value
        })
      });
      const data = await res.json();
      statusEl.textContent = res.ok ? `Added ${data.display_name} (${data.person_id})` : (data.detail || "Failed");
      refreshAll();
    });

    document.getElementById("trainingForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const exp = document.getElementById("tExpires").value || null;
      const res = await fetch("/api/v1/training/records", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          person_id: document.getElementById("tPersonId").value,
          title: document.getElementById("tTitle").value,
          category: document.getElementById("tCategory").value,
          completion_date: document.getElementById("tCompleted").value,
          expiration_date: exp
        })
      });
      const data = await res.json();
      statusEl.textContent = res.ok ? `Saved training record ${data.record_id}` : (data.detail || "Failed");
      refreshAll();
    });

    refreshAll();
  </script>
</body>
</html>
"""


@training_ui_router.get("/training", response_class=HTMLResponse)
@training_ui_router.get("/ui/training", response_class=HTMLResponse)
def training_dashboard() -> HTMLResponse:
    return HTMLResponse(content=TRAINING_UI_HTML)
