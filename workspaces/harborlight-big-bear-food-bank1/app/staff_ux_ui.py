"""Accessible, responsive Staff Hub UI for PR QA-40 — Big Bear Staff Experience."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

staff_ux_ui_router = APIRouter(tags=["staff-ux-ui"])

STAFF_HUB_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Big Bear Food Bank — Staff Home</title>
  <style>
    :root {
      --bg: #0f172a;
      --surface: #1e293b;
      --surface-alt: #334155;
      --border: #475569;
      --text: #f8fafc;
      --muted: #cbd5e1;
      --primary: #38bdf8;
      --primary-text: #0f172a;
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
    .skip-link {
      position: absolute;
      left: -9999px;
      top: 0;
      background: var(--primary);
      color: var(--primary-text);
      padding: 0.75rem 1rem;
      font-weight: 700;
      z-index: 1000;
      border-radius: 0 0 6px 0;
      text-decoration: none;
    }
    .skip-link:focus {
      left: 0;
    }
    :focus-visible {
      outline: 3px solid var(--primary);
      outline-offset: 2px;
    }
    header {
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      padding: 1rem 1.5rem;
    }
    .header-inner {
      max-width: 1200px;
      margin: 0 auto;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
    }
    h1 {
      margin: 0;
      font-size: 1.35rem;
      color: var(--text);
    }
    .subtitle {
      margin: 0.15rem 0 0;
      font-size: 0.9rem;
      color: var(--muted);
    }
    .role-bar {
      display: flex;
      align-items: center;
      gap: 0.5rem;
    }
    label {
      display: block;
      font-size: 0.9rem;
      font-weight: 600;
      color: var(--text);
      margin-bottom: 0.25rem;
    }
    select, input, button {
      font: inherit;
      font-size: 0.95rem;
      min-height: 44px;
      border-radius: 6px;
    }
    select, input {
      width: 100%;
      padding: 0.5rem 0.75rem;
      background: var(--bg);
      color: var(--text);
      border: 1px solid var(--border);
    }
    button {
      padding: 0.6rem 1.1rem;
      border: none;
      cursor: pointer;
      font-weight: 600;
    }
    .btn-primary {
      background: var(--primary);
      color: var(--primary-text);
    }
    .btn-secondary {
      background: var(--surface-alt);
      color: var(--text);
      border: 1px solid var(--border);
    }
    nav {
      background: #162033;
      border-bottom: 1px solid var(--border);
      padding: 0.5rem 1.5rem;
    }
    .nav-list {
      max-width: 1200px;
      margin: 0 auto;
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
      list-style: none;
      padding: 0;
    }
    .nav-list a {
      display: inline-flex;
      align-items: center;
      gap: 0.4rem;
      min-height: 44px;
      padding: 0.4rem 0.85rem;
      border-radius: 6px;
      color: var(--text);
      text-decoration: none;
      background: var(--surface);
      border: 1px solid var(--border);
      font-weight: 600;
      font-size: 0.9rem;
    }
    .nav-list a:hover {
      border-color: var(--primary);
    }
    .shortcut {
      font-size: 0.75rem;
      color: var(--muted);
      background: var(--bg);
      padding: 0.1rem 0.35rem;
      border-radius: 4px;
    }
    main {
      max-width: 1200px;
      margin: 1.5rem auto;
      padding: 0 1.5rem 3rem;
    }
    .banner {
      padding: 0.85rem 1rem;
      border-radius: 8px;
      margin-bottom: 1.25rem;
      border: 1px solid var(--border);
      background: var(--surface);
    }
    .banner-success { border-color: var(--success); }
    .banner-error { border-color: var(--danger); }
    .grid-3 {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 1rem;
      margin-bottom: 1.5rem;
    }
    .grid-2 {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 1.25rem;
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.25rem;
    }
    .card h2 {
      margin: 0 0 0.5rem;
      font-size: 1.1rem;
      color: var(--primary);
    }
    .hint {
      font-size: 0.82rem;
      color: var(--muted);
      margin: 0.25rem 0 0.75rem;
    }
    .field { margin-bottom: 0.85rem; }
    .badge {
      display: inline-block;
      padding: 0.15rem 0.6rem;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 700;
      background: var(--surface-alt);
      color: var(--text);
    }
    .badge-ok { background: #14532d; color: #bbf7d0; }
    .workflow-item {
      border-top: 1px solid var(--border);
      padding: 0.75rem 0;
    }
    .workflow-item:first-child { border-top: none; padding-top: 0; }
    @media (max-width: 768px) {
      .grid-3, .grid-2 { grid-template-columns: 1fr; }
      .header-inner { flex-direction: column; align-items: flex-start; }
    }
  </style>
</head>
<body>
  <a href="#main-content" class="skip-link">Skip to main content</a>

  <header>
    <div class="header-inner">
      <div>
        <h1>Harborlight — Big Bear Food Bank</h1>
        <p class="subtitle">Staff Home — Simple daily tasks, clear feedback, keyboard &amp; screen-reader ready</p>
      </div>
      <div class="role-bar">
        <label for="role-select" style="margin:0;">Your Role:</label>
        <select id="role-select" aria-label="Select your staff role" style="width:auto;">
          <option value="pantry_staff">Pantry Staff</option>
          <option value="intake_worker">Intake Worker</option>
          <option value="distribution_lead">Distribution Lead</option>
          <option value="inventory_clerk">Inventory Clerk</option>
          <option value="case_manager">Case Manager</option>
          <option value="volunteer">Volunteer</option>
          <option value="admin">Administrator</option>
        </select>
      </div>
    </div>
  </header>

  <nav aria-label="Primary staff navigation">
    <ul id="nav-list" class="nav-list">
      <li><a href="/staff">Staff Home <span class="shortcut">Alt+1</span></a></li>
      <li><a href="/ui/intake">Check In Household <span class="shortcut">Alt+2</span></a></li>
      <li><a href="/ui">Food Inventory <span class="shortcut">Alt+3</span></a></li>
      <li><a href="/ui/distributions">Pack &amp; Distribute <span class="shortcut">Alt+4</span></a></li>
      <li><a href="/referrals">Partner Referrals <span class="shortcut">Alt+5</span></a></li>
      <li><a href="/ui/training">Staff &amp; Training <span class="shortcut">Alt+6</span></a></li>
    </ul>
  </nav>

  <main id="main-content" tabindex="-1">
    <div id="status-banner" class="banner" role="status" aria-live="polite" aria-busy="false">
      Ready. Choose a task below or press Alt+1 through Alt+6 to move between screens.
    </div>
    <div id="error-banner" class="banner banner-error" role="alert" style="display:none;"></div>

    <section aria-labelledby="quick-actions-heading">
      <h2 id="quick-actions-heading" style="margin-top:0;">Most Common Pantry Tasks</h2>
      <div id="primary-actions" class="grid-3">
        <div class="card">
          <h2>Check In Household</h2>
          <p class="hint">Register or check in a visiting household with pre-filled site and date.</p>
          <a class="btn-primary" href="/ui/intake" style="display:inline-flex;align-items:center;min-height:44px;padding:0.5rem 1rem;border-radius:6px;text-decoration:none;font-weight:700;">Open Check-In</a>
        </div>
        <div class="card">
          <h2>Food Inventory</h2>
          <p class="hint">Receive incoming food lots and see what expires soonest (FEFO).</p>
          <a class="btn-primary" href="/ui" style="display:inline-flex;align-items:center;min-height:44px;padding:0.5rem 1rem;border-radius:6px;text-decoration:none;font-weight:700;">Open Inventory</a>
        </div>
        <div class="card">
          <h2>Pack &amp; Distribute</h2>
          <p class="hint">Build a standard food box and mark pickup complete in two clicks.</p>
          <a class="btn-primary" href="/ui/distributions" style="display:inline-flex;align-items:center;min-height:44px;padding:0.5rem 1rem;border-radius:6px;text-decoration:none;font-weight:700;">Open Distribution</a>
        </div>
      </div>
    </section>

    <div class="grid-2">
      <section class="card" aria-labelledby="quick-checkin-heading">
        <h2 id="quick-checkin-heading">Quick Check-In (Smart Defaults)</h2>
        <p class="hint">Routine fields are filled in automatically so you only type what is needed.</p>
        <form id="quick-checkin-form" novalidate>
          <div class="field">
            <label for="household-name">Household Name or ID (Required)</label>
            <input id="household-name" name="household_name" type="text" required aria-required="true" aria-describedby="household-name-hint" placeholder="e.g., Maria Lopez or HH-104" />
            <p id="household-name-hint" class="hint">Enter first and last name, or the household ID card number.</p>
          </div>
          <div class="field">
            <label for="household-size">People in Household</label>
            <input id="household-size" name="household_size" type="number" min="1" value="1" aria-describedby="household-size-hint" />
            <p id="household-size-hint" class="hint">Defaults to 1 — change only if more people are in the household.</p>
          </div>
          <div class="field">
            <label for="site-location">Pantry Location (Auto-filled)</label>
            <input id="site-location" name="site_location" type="text" value="Big Bear Main Pantry" aria-describedby="site-location-hint" />
            <p id="site-location-hint" class="hint">Pre-filled for Big Bear Main Pantry.</p>
          </div>
          <button id="save-checkin-btn" type="submit" class="btn-primary" aria-busy="false">Save Check-In</button>
        </form>
      </section>

      <section class="card" aria-labelledby="workflows-heading">
        <h2 id="workflows-heading">Step-by-Step Staff Guides</h2>
        <p class="hint">Short checklists for everyday pantry work — no technical setup needed.</p>
        <div id="workflows-list">
          <div class="workflow-item">
            <strong>Check In a Visiting Household</strong> <span class="badge badge-ok">~35 sec</span>
            <p class="hint">Pre-fills today's date, Big Bear Main Pantry site, and household size = 1.</p>
          </div>
          <div class="workflow-item">
            <strong>Receive a Food Delivery</strong> <span class="badge badge-ok">~40 sec</span>
            <p class="hint">Pre-fills Dry Pantry location, unit = lbs, and today's receive date.</p>
          </div>
          <div class="workflow-item">
            <strong>Pack &amp; Hand Off a Food Box</strong> <span class="badge badge-ok">~35 sec</span>
            <p class="hint">Pre-selects standard family template and active distribution event.</p>
          </div>
        </div>
      </section>
    </div>
  </main>

  <script>
    const statusBanner = document.getElementById("status-banner");
    const errorBanner = document.getElementById("error-banner");
    const roleSelect = document.getElementById("role-select");
    const navList = document.getElementById("nav-list");
    const form = document.getElementById("quick-checkin-form");
    const saveBtn = document.getElementById("save-checkin-btn");

    function setLoading(isLoading, message) {
      statusBanner.setAttribute("aria-busy", String(isLoading));
      saveBtn.setAttribute("aria-busy", String(isLoading));
      saveBtn.disabled = isLoading;
      if (message) statusBanner.textContent = message;
    }

    async function loadDashboard(role) {
      setLoading(true, "Loading your staff workspace...");
      errorBanner.style.display = "none";
      try {
        const res = await fetch(`/api/v1/staff-ux/dashboard?role=${encodeURIComponent(role)}`);
        if (!res.ok) throw new Error("load_failed");
        const data = await res.json();
        navList.innerHTML = data.simplified_nav.map(
          (item) => `<li><a href="${item.href}">${item.label} <span class="shortcut">${item.shortcut_key}</span></a></li>`
        ).join("");
        statusBanner.className = "banner";
        statusBanner.textContent = data.greeting;
      } catch {
        errorBanner.textContent = "Connection hiccup — your screen is still ready to use. Try refreshing in a moment.";
        errorBanner.style.display = "block";
      } finally {
        setLoading(false);
      }
    }

    roleSelect.addEventListener("change", () => loadDashboard(roleSelect.value));

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      errorBanner.style.display = "none";
      const nameInput = document.getElementById("household-name");
      const nameVal = nameInput.value.trim();
      if (!nameVal) {
        const res = await fetch("/api/v1/staff-ux/feedback/error", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ error_code: "missing_required_field", field: "household_name" })
        });
        const msg = await res.json();
        errorBanner.textContent = `${msg.title}: ${msg.plain_language_message} ${msg.next_step}`;
        errorBanner.style.display = "block";
        nameInput.focus();
        return;
      }
      setLoading(true, "Saving household check-in...");
      try {
        const res = await fetch("/api/v1/staff-ux/feedback/confirm", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: "household_checkin", subject: nameVal })
        });
        const msg = await res.json();
        statusBanner.className = "banner banner-success";
        statusBanner.textContent = `${msg.title}: ${msg.plain_language_message} ${msg.next_step}`;
        nameInput.value = "";
      } finally {
        setLoading(false);
      }
    });
  </script>
</body>
</html>
"""


@staff_ux_ui_router.get("/staff", response_class=HTMLResponse)
@staff_ux_ui_router.get("/ui/staff", response_class=HTMLResponse)
def staff_hub_page() -> HTMLResponse:
    """Serve the accessible, simplified Big Bear Staff Home page."""
    return HTMLResponse(content=STAFF_HUB_HTML)
