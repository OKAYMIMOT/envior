"""Operational UI for PR QA-32 Referral and Partner Management."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

referral_ui_router = APIRouter(tags=["referrals-ui"])

REFERRALS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Referral & Partner Management (PR QA-32)</title>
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
    main { max-width: 1280px; margin: 1.5rem auto; padding: 0 1.5rem 2rem; display: grid; gap: 1.5rem; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 1.5rem; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.25rem;
    }
    .card h2 { margin: 0 0 1rem; font-size: 1rem; color: var(--primary); }
    label { display: block; font-size: 0.8rem; color: var(--muted); margin-bottom: 0.25rem; }
    input, select, textarea {
      width: 100%;
      padding: 0.5rem 0.65rem;
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 6px;
      color: var(--text);
      font-size: 0.875rem;
      margin-bottom: 0.75rem;
    }
    button {
      background: var(--primary);
      color: #0f172a;
      border: none;
      border-radius: 6px;
      padding: 0.55rem 1rem;
      font-weight: 600;
      font-size: 0.875rem;
      cursor: pointer;
    }
    button.secondary { background: var(--surface-alt); color: var(--text); }
    .status-banner {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 0.75rem 1rem;
      font-size: 0.875rem;
      color: var(--muted);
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
      background: var(--surface-alt);
    }
    .badge.active, .badge.completed, .badge.closed { background: rgba(34,197,94,0.2); color: var(--success); }
    .badge.pending_consent, .badge.follow_up_scheduled { background: rgba(245,158,11,0.2); color: var(--warning); }
    .badge.declined, .badge.cancelled { background: rgba(239,68,68,0.2); color: var(--danger); }
    .inline-check { display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.75rem; font-size: 0.85rem; }
    .inline-check input { width: auto; margin: 0; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight — Referral & Partner Management</h1>
      <p>PR QA-32 · External Partner Coordination, Consent Controls & Outcome Tracking</p>
    </div>
    <div style="display:flex;gap:0.75rem;align-items:center;">
      <select id="actorRole" style="width:auto;margin:0;">
        <option value="case_manager">Role: Case Manager</option>
        <option value="admin">Role: Admin</option>
        <option value="staff">Role: Staff</option>
        <option value="intake_worker">Role: Intake Worker</option>
        <option value="readonly">Role: Read-Only</option>
        <option value="volunteer">Role: Volunteer</option>
      </select>
      <button class="secondary" onclick="refreshAll()">Refresh Data</button>
    </div>
  </header>

  <main>
    <div id="statusBanner" class="status-banner" role="status">Ready.</div>

    <div class="grid-2">
      <section class="card">
        <h2>Create Referral</h2>
        <form id="referralForm">
          <label>Household ID</label>
          <input id="refHousehold" required placeholder="HH-1042" />
          <label>Client Name</label>
          <input id="refClient" required placeholder="Jordan Rivera" />
          <label>Partner</label>
          <select id="refPartner" required></select>
          <label>Category</label>
          <select id="refCategory" required></select>
          <label>Follow-Up Date</label>
          <input id="refFollowUp" type="date" />
          <label>Assigned Staff ID</label>
          <input id="refStaff" placeholder="case-mgr-01" />
          <div class="inline-check">
            <input id="refConsent" type="checkbox" checked />
            <span>Client consent obtained & external sharing permitted</span>
          </div>
          <button type="submit">Create Referral</button>
        </form>
      </section>

      <section class="card">
        <h2>Partner Directory</h2>
        <table>
          <thead>
            <tr><th>Partner</th><th>Categories</th><th>Contact</th><th>Status</th></tr>
          </thead>
          <tbody id="partnersBody"></tbody>
        </table>
      </section>
    </div>

    <section class="card">
      <h2>Active & Closed Referrals</h2>
      <table>
        <thead>
          <tr>
            <th>ID</th><th>Client / Household</th><th>Partner</th><th>Category</th>
            <th>Status</th><th>Follow-Up</th><th>Staff</th><th>Consent</th>
          </tr>
        </thead>
        <tbody id="referralsBody"></tbody>
      </table>
    </section>
  </main>

  <script>
    function headers() {
      return {
        "Content-Type": "application/json",
        "X-Actor-Role": document.getElementById("actorRole").value,
        "X-Actor-Id": "ui-operator"
      };
    }
    function setStatus(msg) {
      document.getElementById("statusBanner").textContent = msg;
    }
    async function refreshAll() {
      const [pRes, cRes, rRes] = await Promise.all([
        fetch("/api/v1/partners", { headers: headers() }),
        fetch("/api/v1/referrals/categories"),
        fetch("/api/v1/referrals", { headers: headers() })
      ]);
      if (pRes.ok) {
        const partners = await pRes.json();
        document.getElementById("partnersBody").innerHTML = partners.map(p =>
          `<tr><td>${p.name}</td><td>${p.categories.join(", ")}</td><td>${p.contact_name}</td><td><span class="badge ${p.status}">${p.status}</span></td></tr>`
        ).join("");
        document.getElementById("refPartner").innerHTML = partners.map(p =>
          `<option value="${p.id}">${p.name}</option>`
        ).join("");
      }
      if (cRes.ok) {
        const cats = await cRes.json();
        document.getElementById("refCategory").innerHTML = cats.map(c =>
          `<option value="${c}">${c}</option>`
        ).join("");
      }
      if (rRes.ok) {
        const refs = await rRes.json();
        document.getElementById("referralsBody").innerHTML = refs.map(r =>
          `<tr>
            <td>${r.id}</td>
            <td>${r.client_name} (${r.household_id})</td>
            <td>${r.partner_name}</td>
            <td>${r.category}</td>
            <td><span class="badge ${r.status}">${r.status}</span></td>
            <td>${r.follow_up_date || "—"}</td>
            <td>${r.assigned_staff_id || "—"}</td>
            <td>${r.consent.consent_obtained && !r.consent.consent_revoked ? "Granted" : "Missing/Revoked"}</td>
          </tr>`
        ).join("");
        setStatus(`Loaded ${refs.length} referrals.`);
      } else {
        const err = await rRes.json();
        document.getElementById("referralsBody").innerHTML = "";
        setStatus(`Access notice: ${err.detail || rRes.statusText}`);
      }
    }
    document.getElementById("referralForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const consent = document.getElementById("refConsent").checked;
      const body = {
        household_id: document.getElementById("refHousehold").value,
        client_name: document.getElementById("refClient").value,
        partner_id: document.getElementById("refPartner").value,
        category: document.getElementById("refCategory").value,
        follow_up_date: document.getElementById("refFollowUp").value || null,
        assigned_staff_id: document.getElementById("refStaff").value || null,
        consent: {
          consent_obtained: consent,
          external_sharing_permitted: consent,
          allowed_share_fields: ["household_id", "client_name", "category", "urgency"]
        }
      };
      const res = await fetch("/api/v1/referrals", {
        method: "POST",
        headers: headers(),
        body: JSON.stringify(body)
      });
      const data = await res.json();
      if (res.ok) {
        setStatus(`Created referral ${data.id} (${data.status}).`);
        refreshAll();
      } else {
        setStatus(`Error: ${data.detail}`);
      }
    });
    document.getElementById("actorRole").addEventListener("change", refreshAll);
    refreshAll();
  </script>
</body>
</html>
"""


@referral_ui_router.get("/referrals", response_class=HTMLResponse)
def referrals_ui() -> HTMLResponse:
    return HTMLResponse(content=REFERRALS_HTML)
