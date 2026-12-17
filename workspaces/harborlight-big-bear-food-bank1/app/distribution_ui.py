"""HTML UI views for Harborlight Big Bear Food Bank — Distribution Package Builder (PR QA-28)."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

distribution_ui_router = APIRouter(tags=["UI"])

DISTRIBUTION_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear Food Bank — Distribution Package Builder (PR QA-28)</title>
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
    header p { margin: 0.25rem 0 0; font-size: 0.85rem; color: var(--muted); }
    main { max-width: 1280px; margin: 1.5rem auto; padding: 0 1.25rem; display: grid; gap: 1.5rem; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 1.5rem; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.25rem;
    }
    .card h2 { margin: 0 0 1rem; font-size: 1rem; color: var(--primary); }
    label { display: block; font-size: 0.8rem; color: var(--muted); margin-bottom: 0.25rem; }
    input, select {
      width: 100%;
      padding: 0.5rem 0.65rem;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--text);
      font-size: 0.875rem;
      margin-bottom: 0.75rem;
    }
    button {
      background: var(--primary);
      color: #0f172a;
      border: none;
      border-radius: 6px;
      padding: 0.5rem 0.9rem;
      font-weight: 600;
      font-size: 0.875rem;
      cursor: pointer;
    }
    button.secondary { background: var(--surface-alt); color: var(--text); }
    button.danger { background: var(--danger); color: #fff; }
    .status-banner {
      padding: 0.75rem 1rem;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface);
      font-size: 0.875rem;
    }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td { text-align: left; padding: 0.6rem 0.5rem; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    .badge {
      display: inline-block;
      padding: 0.15rem 0.55rem;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }
    .badge.prepared { background: rgba(56, 189, 248, 0.2); color: var(--primary); }
    .badge.completed { background: rgba(34, 197, 94, 0.2); color: var(--success); }
    .badge.partially_completed { background: rgba(245, 158, 11, 0.2); color: var(--warning); }
    .badge.cancelled { background: rgba(239, 68, 68, 0.2); color: var(--danger); }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight Big Bear Food Bank</h1>
      <p>PR QA-28 — Distribution Package Builder &amp; Event Reconciliation</p>
    </div>
    <div>
      <button class="secondary" type="button" onclick="refreshAll()">Refresh Data</button>
    </div>
  </header>

  <main>
    <div id="status-banner" class="status-banner" role="status" aria-live="polite">
      Ready. Prepare, complete, cancel, or reconcile household distribution packages.
    </div>

    <div class="grid-2">
      <section class="card">
        <h2>Prepare Household Package</h2>
        <form id="prepare-form" onsubmit="preparePackage(event)">
          <label for="event_id">Distribution Event ID</label>
          <input id="event_id" name="event_id" placeholder="evt-..." required />
          <label for="household_id">Household ID</label>
          <input id="household_id" name="household_id" placeholder="HH-1001" required />
          <label for="household_size">Household Size</label>
          <input id="household_size" name="household_size" type="number" min="1" max="30" value="4" required />
          <label for="template_id">Package Template ID (optional)</label>
          <input id="template_id" name="template_id" placeholder="tpl-..." />
          <label for="sku">Custom Item SKU (if no template)</label>
          <input id="sku" name="sku" placeholder="RICE-5LB" />
          <button type="submit">Prepare Package (FEFO Reserve)</button>
        </form>
      </section>

      <section class="card">
        <h2>Event Reconciliation</h2>
        <form id="reconcile-form" onsubmit="reconcileEvent(event)">
          <label for="recon_event_id">Distribution Event ID</label>
          <input id="recon_event_id" name="recon_event_id" placeholder="evt-..." required />
          <label for="recon_actor">Staff Member</label>
          <input id="recon_actor" name="recon_actor" value="pantry-staff" required />
          <label for="recon_notes">Reconciliation Notes</label>
          <input id="recon_notes" name="recon_notes" placeholder="End of shift count verified" />
          <button type="submit">Reconcile Event</button>
        </form>
        <pre id="recon-output" style="margin-top:0.75rem;font-size:0.8rem;color:var(--muted);white-space:pre-wrap;"></pre>
      </section>
    </div>

    <section class="card">
      <h2>Distribution Packages</h2>
      <table>
        <thead>
          <tr>
            <th>Package ID</th>
            <th>Event</th>
            <th>Household</th>
            <th>Size</th>
            <th>Status</th>
            <th>Shortages</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody id="packages-body">
          <tr><td colspan="7" style="color:var(--muted);">No packages prepared yet.</td></tr>
        </tbody>
      </table>
    </section>
  </main>

  <script>
    function setStatus(msg) {
      document.getElementById("status-banner").textContent = msg;
    }

    async function refreshAll() {
      const res = await fetch("/api/v1/distributions/packages");
      const pkgs = await res.json();
      const tbody = document.getElementById("packages-body");
      if (!pkgs.length) {
        tbody.innerHTML = '<tr><td colspan="7" style="color:var(--muted);">No packages prepared yet.</td></tr>';
        return;
      }
      tbody.innerHTML = pkgs.map(p => `
        <tr>
          <td>${p.id}</td>
          <td>${p.event_id}</td>
          <td>${p.household_id}</td>
          <td>${p.household_size}</td>
          <td><span class="badge ${p.status}">${p.status}</span></td>
          <td>${p.has_shortages ? "Yes" : "No"}</td>
          <td>
            ${p.status === "prepared" ? `
              <button type="button" onclick="completePkg('${p.id}')">Complete</button>
              <button type="button" class="danger" onclick="cancelPkg('${p.id}')">Cancel</button>
            ` : "—"}
          </td>
        </tr>
      `).join("");
    }

    async function preparePackage(e) {
      e.preventDefault();
      const payload = {
        event_id: document.getElementById("event_id").value.trim(),
        household_id: document.getElementById("household_id").value.trim(),
        household_size: parseInt(document.getElementById("household_size").value, 10),
        template_id: document.getElementById("template_id").value.trim() || null,
        items: document.getElementById("sku").value.trim() ? [{ sku: document.getElementById("sku").value.trim() }] : [],
        allow_partial: true,
        auto_substitute: true,
        actor: "pantry-staff"
      };
      const res = await fetch("/api/v1/distributions/packages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (!res.ok) { setStatus("Error: " + (data.detail || res.statusText)); return; }
      setStatus("Prepared package " + data.id + " for household " + data.household_id);
      refreshAll();
    }

    async function completePkg(id) {
      const res = await fetch(`/api/v1/distributions/packages/${id}/complete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ actor: "pantry-staff" })
      });
      const data = await res.json();
      setStatus(res.ok ? `Completed package ${id} (${data.status})` : `Error: ${data.detail}`);
      refreshAll();
    }

    async function cancelPkg(id) {
      const res = await fetch(`/api/v1/distributions/packages/${id}/cancel`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ actor: "pantry-staff", reason: "Cancelled by staff" })
      });
      const data = await res.json();
      setStatus(res.ok ? `Cancelled package ${id}` : `Error: ${data.detail}`);
      refreshAll();
    }

    async function reconcileEvent(e) {
      e.preventDefault();
      const eventId = document.getElementById("recon_event_id").value.trim();
      const res = await fetch(`/api/v1/distributions/events/${eventId}/reconcile`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          actor: document.getElementById("recon_actor").value.trim(),
          notes: document.getElementById("recon_notes").value.trim() || null
        })
      });
      const data = await res.json();
      if (!res.ok) { setStatus("Error: " + (data.detail || res.statusText)); return; }
      document.getElementById("recon-output").textContent = JSON.stringify(data, null, 2);
      setStatus("Reconciled event " + eventId);
    }

    refreshAll();
  </script>
</body>
</html>
"""


@distribution_ui_router.get("/distributions", response_class=HTMLResponse)
@distribution_ui_router.get("/ui/distributions", response_class=HTMLResponse)
def distribution_builder_ui() -> HTMLResponse:
    return HTMLResponse(content=DISTRIBUTION_UI_HTML)
