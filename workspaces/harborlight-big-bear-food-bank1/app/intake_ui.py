"""Staff Intake Console UI for PR QA-25 — Household and Walk-In Intake Improvements."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

intake_ui_router = APIRouter(tags=["intake-ui"])

INTAKE_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Big Bear Food Bank | Intake Console</title>
  <style>
    :root {
      --bg: #f6f8f7;
      --surface: #ffffff;
      --border: #d8e1dc;
      --text: #1b2a24;
      --muted: #5a6d65;
      --primary: #1f6f54;
      --primary-hover: #175640;
      --warn: #b45309;
      --radius: 10px;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.45;
    }
    header {
      background: var(--primary);
      color: #fff;
      padding: 16px 24px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    header h1 { margin: 0; font-size: 1.2rem; }
    header .badge {
      background: rgba(255,255,255,0.18);
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.8rem;
    }
    main {
      max-width: 1180px;
      margin: 24px auto;
      padding: 0 16px;
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
      gap: 20px;
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 18px;
    }
    .card h2 { margin: 0 0 12px; font-size: 1.05rem; }
    .notice {
      background: #edf7f2;
      border: 1px solid #c5e3d5;
      border-radius: 8px;
      padding: 10px 12px;
      font-size: 0.85rem;
      color: #164e3b;
      margin-bottom: 12px;
    }
    label { display: block; font-size: 0.85rem; font-weight: 600; margin: 10px 0 4px; }
    input, select, textarea {
      width: 100%;
      padding: 8px 10px;
      border: 1px solid var(--border);
      border-radius: 6px;
      font-size: 0.9rem;
    }
    .row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    .checkbox-row { display: flex; align-items: center; gap: 8px; margin-top: 8px; font-size: 0.85rem; }
    .checkbox-row input { width: auto; }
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
    button.secondary { background: #475569; }
    button.warn { background: var(--warn); }
    .status-msg { margin-top: 10px; font-size: 0.85rem; color: var(--muted); }
    .list-item {
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 10px;
      margin-top: 10px;
      font-size: 0.88rem;
    }
    .pill {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 0.75rem;
      background: #e2e8f0;
      margin-left: 6px;
    }
  </style>
</head>
<body>
  <header>
    <h1>Harborlight — Big Bear Food Bank | Household &amp; Walk-In Intake</h1>
    <span class="badge">PR QA-25 · Minimal PII · No ID Required</span>
  </header>

  <main>
    <section class="card">
      <h2>Walk-In Intake</h2>
      <div class="notice">
        No government ID or documentation is required for walk-in intake. Collect only minimal household details.
      </div>
      <form id="walkInForm">
        <label for="wiName">Primary Contact Name</label>
        <input id="wiName" required placeholder="e.g., Maria Lopez" />

        <div class="row">
          <div>
            <label for="wiSize">Household Size</label>
            <input id="wiSize" type="number" min="1" max="30" value="1" required />
          </div>
          <div>
            <label for="wiZip">ZIP Code (optional)</label>
            <input id="wiZip" placeholder="92315" />
          </div>
        </div>

        <div class="row">
          <div>
            <label for="wiPhone">Phone (optional)</label>
            <input id="wiPhone" placeholder="909-555-0100" />
          </div>
          <div>
            <label for="wiPref">Contact Preference</label>
            <select id="wiPref">
              <option value="in_person">In Person</option>
              <option value="phone">Phone</option>
              <option value="sms">SMS</option>
              <option value="email">Email</option>
              <option value="none">No Contact</option>
            </select>
          </div>
        </div>

        <div class="checkbox-row">
          <input id="wiConsent" type="checkbox" />
          <label for="wiConsent" style="margin:0;font-weight:400;">Household consents to follow-up contact</label>
        </div>

        <label for="wiNotes">Intake Notes (optional)</label>
        <textarea id="wiNotes" rows="2" placeholder="Dietary needs or walk-in notes"></textarea>

        <button type="submit">Submit Walk-In Intake</button>
        <div id="walkInStatus" class="status-msg"></div>
      </form>
    </section>

    <section class="card">
      <h2>Household Lookup &amp; Duplicate Check</h2>
      <label for="lookupQuery">Search by Name, Phone, ZIP, or Household ID</label>
      <input id="lookupQuery" placeholder="Type to search..." />
      <button type="button" id="lookupBtn">Search Households</button>
      <div id="lookupResults"></div>
    </section>

    <section class="card">
      <h2>Intake Queue &amp; Staff Review</h2>
      <button type="button" class="secondary" id="refreshQueueBtn">Refresh Queue</button>
      <div id="queueList"></div>
    </section>
  </main>

  <script>
    async function refreshQueue() {
      const res = await fetch('/api/v1/intake/requests');
      const items = await res.json();
      const container = document.getElementById('queueList');
      if (!items.length) {
        container.innerHTML = '<p class="status-msg">No intake requests yet.</p>';
        return;
      }
      container.innerHTML = items.map(r => `
        <div class="list-item">
          <strong>${r.id}</strong> · ${r.household_id}
          <span class="pill">${r.intake_method}</span>
          <span class="pill">${r.status}</span>
          <div>Size: ${r.household_size_at_intake}</div>
          <div>
            <button type="button" onclick="reviewReq('${r.id}', 'approved')">Approve</button>
            <button type="button" class="warn" onclick="requestInfo('${r.id}')">Request Info</button>
          </div>
        </div>
      `).join('');
    }

    async function reviewReq(id, decision) {
      await fetch(`/api/v1/intake/requests/${id}/review`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ decision, reviewer: 'staff-console', review_notes: 'Reviewed in console' })
      });
      refreshQueue();
    }

    async function requestInfo(id) {
      await fetch(`/api/v1/intake/requests/${id}/request-info`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          missing_fields: ['household_size'],
          note: 'Please confirm household size',
          requested_by: 'staff-console'
        })
      });
      refreshQueue();
    }

    document.getElementById('walkInForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const statusEl = document.getElementById('walkInStatus');
      const payload = {
        primary_contact_name: document.getElementById('wiName').value,
        household_size: Number(document.getElementById('wiSize').value),
        zip_code: document.getElementById('wiZip').value || null,
        phone: document.getElementById('wiPhone').value || null,
        notes: document.getElementById('wiNotes').value || null,
        consent: {
          contact_consent: document.getElementById('wiConsent').checked,
          preferred_contact: document.getElementById('wiPref').value
        }
      };
      const res = await fetch('/api/v1/intake/walk-in', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (res.ok) {
        statusEl.textContent = `Created ${data.intake_request.id} for ${data.household.id}`;
        e.target.reset();
        refreshQueue();
      } else {
        statusEl.textContent = data.detail?.message || JSON.stringify(data.detail);
      }
    });

    document.getElementById('lookupBtn').addEventListener('click', async () => {
      const q = encodeURIComponent(document.getElementById('lookupQuery').value);
      const res = await fetch(`/api/v1/households?q=${q}`);
      const items = await res.json();
      const container = document.getElementById('lookupResults');
      if (!items.length) {
        container.innerHTML = '<p class="status-msg">No matching households.</p>';
        return;
      }
      container.innerHTML = items.map(h => `
        <div class="list-item">
          <strong>${h.primary_contact_name}</strong> (${h.id}) · Size ${h.household_size}
          <div>${h.phone || 'No phone'} · ZIP ${h.zip_code || 'N/A'}</div>
        </div>
      `).join('');
    });

    document.getElementById('refreshQueueBtn').addEventListener('click', refreshQueue);
    refreshQueue();
  </script>
</body>
</html>
"""


@intake_ui_router.get("/intake", response_class=HTMLResponse)
@intake_ui_router.get("/ui/intake", response_class=HTMLResponse)
def intake_console() -> HTMLResponse:
    return HTMLResponse(content=INTAKE_UI_HTML)
