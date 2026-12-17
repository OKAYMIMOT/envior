"""Operational Web UI for Donor and Donation Management (PR QA-31)."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

donation_ui_router = APIRouter(tags=["donations-ui"])

DONATIONS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear Food Bank — Donor &amp; Donation Management</title>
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
    input, select {
      width: 100%;
      padding: 0.5rem 0.75rem;
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 6px;
      color: var(--text);
      font-size: 0.875rem;
    }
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
    .disclaimer {
      font-size: 0.8rem;
      color: var(--warning);
      margin-top: 0.5rem;
    }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight Big Bear Food Bank</h1>
      <p>PR QA-31 — Donor &amp; Donation Management (Separated from Household Records)</p>
    </div>
    <div>
      <button class="secondary" onclick="refreshAll()">Refresh Data</button>
    </div>
  </header>

  <main>
    <div id="status" class="status-banner" role="status">
      Ready. Donor records are isolated in the donor registry and reconciled with inventory movements.
    </div>

    <div class="grid-2">
      <section class="card">
        <h2>Register Donor</h2>
        <label for="donor-name">Donor Name</label>
        <input id="donor-name" placeholder="Big Bear Mountain Market" />
        <label for="donor-type">Donor Type</label>
        <select id="donor-type">
          <option value="individual">Individual</option>
          <option value="corporate">Corporate</option>
          <option value="grocery_partner">Grocery Partner</option>
          <option value="community_group">Community Group</option>
          <option value="foundation">Foundation</option>
          <option value="faith_organization">Faith Organization</option>
        </select>
        <label for="donor-email">Contact Email</label>
        <input id="donor-email" placeholder="donations@example.org" />
        <button onclick="createDonor()">Create Donor</button>
      </section>

      <section class="card">
        <h2>Record Donation</h2>
        <label for="don-donor">Donor</label>
        <select id="don-donor"></select>
        <label for="don-type">Donation Type</label>
        <select id="don-type">
          <option value="food">Food Donation</option>
          <option value="non_food">Non-Food Donation</option>
          <option value="monetary">Monetary Donation</option>
        </select>
        <label for="don-source">Donation Source</label>
        <select id="don-source">
          <option value="individual_drop_off">Individual Drop-Off</option>
          <option value="grocery_rescue">Grocery Rescue</option>
          <option value="corporate_sponsor">Corporate Sponsor</option>
          <option value="community_drive">Community Drive</option>
          <option value="online_campaign">Online Campaign</option>
        </select>
        <label for="don-item">Item Name (or Monetary USD Amount)</label>
        <input id="don-item" placeholder="Canned Pinto Beans or 250.00" />
        <button onclick="createDonation()">Record &amp; Receive Donation</button>
        <p class="disclaimer">
          Note: Tax receipts and tax-deductibility determinations are disabled unless an approved organizational process is explicitly verified.
        </p>
      </section>
    </div>

    <section class="card">
      <h2>Donations &amp; Inventory Reconciliation</h2>
      <div id="report-summary" style="font-size: 0.875rem; color: var(--muted); margin-bottom: 0.5rem;"></div>
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>Donor</th>
            <th>Type</th>
            <th>Source</th>
            <th>Status</th>
            <th>Details</th>
          </tr>
        </thead>
        <tbody id="donations-body"></tbody>
      </table>
    </section>
  </main>

  <script>
    function setStatus(msg) {
      document.getElementById("status").textContent = msg;
    }

    async function refreshAll() {
      const [donorsRes, donationsRes, reportRes] = await Promise.all([
        fetch("/api/v1/donors"),
        fetch("/api/v1/donations"),
        fetch("/api/v1/donations/report"),
      ]);
      const donors = await donorsRes.json();
      const donations = await donationsRes.json();
      const report = await reportRes.json();

      const select = document.getElementById("don-donor");
      select.innerHTML = donors.map(d => `<option value="${d.id}">${d.name} (${d.donor_type})</option>`).join("");

      document.getElementById("report-summary").textContent =
        `Donors: ${report.total_donors} | Donations: ${report.total_donations} | Monetary: $${report.total_monetary_usd.toFixed(2)} | Food Units: ${report.total_food_units} | Non-Food Units: ${report.total_non_food_units} | Inventory Reconciled: ${report.inventory_reconciled ? "YES" : "NO"}`;

      const tbody = document.getElementById("donations-body");
      tbody.innerHTML = donations.map(d => {
        const detail = d.donation_type === "monetary"
          ? `$${(d.monetary_amount_usd || 0).toFixed(2)} ${d.currency}`
          : d.items.map(i => `${i.item_name} (${i.quantity} ${i.unit_of_measure})`).join(", ");
        const badgeClass = d.status === "converted" || d.status === "received" ? "badge-ok" : "badge-warn";
        return `<tr>
          <td>${d.id}</td>
          <td>${d.donor_name}</td>
          <td>${d.donation_type}</td>
          <td>${d.donation_source}</td>
          <td><span class="badge ${badgeClass}">${d.status}</span></td>
          <td>${detail}</td>
        </tr>`;
      }).join("");
    }

    async function createDonor() {
      const name = document.getElementById("donor-name").value.trim();
      if (!name) return setStatus("Donor name is required.");
      const res = await fetch("/api/v1/donors", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          donor_type: document.getElementById("donor-type").value,
          contact_email: document.getElementById("donor-email").value.trim() || null,
        }),
      });
      if (!res.ok) return setStatus("Failed to create donor.");
      document.getElementById("donor-name").value = "";
      setStatus("Donor registered in isolated donor registry.");
      await refreshAll();
    }

    async function createDonation() {
      const donorId = document.getElementById("don-donor").value;
      const type = document.getElementById("don-type").value;
      const source = document.getElementById("don-source").value;
      const raw = document.getElementById("don-item").value.trim();
      if (!donorId || !raw) return setStatus("Select a donor and enter item or amount.");

      const payload = {
        donor_id: donorId,
        donation_type: type,
        donation_source: source,
        receive_immediately: true,
        received_by: "ui_operator",
      };
      if (type === "monetary") {
        payload.monetary_amount_usd = parseFloat(raw);
      } else {
        payload.items = [{
          sku: "DON-" + Math.random().toString(36).slice(2, 7).toUpperCase(),
          item_name: raw,
          category: type === "food" ? "canned" : "hygiene",
          quantity: 10,
          unit_of_measure: "ea",
          storage_location: "RECEIVING-BAY",
        }];
      }
      const res = await fetch("/api/v1/donations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) return setStatus("Failed to record donation.");
      document.getElementById("don-item").value = "";
      setStatus("Donation recorded and received.");
      await refreshAll();
    }

    refreshAll();
  </script>
</body>
</html>
"""


@donation_ui_router.get("/donations", response_class=HTMLResponse)
def donations_dashboard() -> HTMLResponse:
    return HTMLResponse(content=DONATIONS_HTML)
