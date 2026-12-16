"""Server-rendered operational UI for PR 1.4 — Household & Intake."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.store import PRIVACY_NOTICE


ui_router = APIRouter(tags=["ui"])


def _render_dashboard_html() -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Household &amp; Intake</title>
  <style>
    :root {{
      --bg: #f6f7f5;
      --surface: #ffffff;
      --border: #d8dfd6;
      --text: #1c241e;
      --muted: #526157;
      --accent: #1f5c3a;
      --accent-soft: #e6f2eb;
      --warn: #9a5b00;
      --warn-soft: #fff5e5;
      --radius: 10px;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    header {{
      background: var(--accent);
      color: #fff;
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 0.5rem;
    }}
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    header span {{ font-size: 0.875rem; opacity: 0.9; }}
    main {{
      max-width: 1120px;
      margin: 1.5rem auto;
      padding: 0 1rem 2rem;
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 1.25rem;
    }}
    section.card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 1.25rem;
    }}
    h2 {{ margin-top: 0; font-size: 1.1rem; }}
    .notice {{
      background: var(--accent-soft);
      border-left: 4px solid var(--accent);
      padding: 0.75rem;
      border-radius: 6px;
      font-size: 0.875rem;
      margin-bottom: 1rem;
    }}
    .warn {{
      background: var(--warn-soft);
      border-left: 4px solid var(--warn);
      padding: 0.75rem;
      border-radius: 6px;
      font-size: 0.875rem;
      margin-top: 0.75rem;
      display: none;
    }}
    label {{ display: block; font-size: 0.85rem; font-weight: 600; margin-top: 0.65rem; }}
    input, select, textarea {{
      width: 100%;
      padding: 0.5rem 0.6rem;
      border: 1px solid var(--border);
      border-radius: 6px;
      margin-top: 0.25rem;
      font: inherit;
    }}
    button {{
      margin-top: 0.9rem;
      background: var(--accent);
      color: #fff;
      border: 0;
      border-radius: 6px;
      padding: 0.55rem 1rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .hp {{ position: absolute; left: -9999px; }}
    pre {{
      background: #f0f3f0;
      padding: 0.75rem;
      border-radius: 6px;
      font-size: 0.8rem;
      overflow-x: auto;
    }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <span>PR 1.4 &middot; 6.1 Household Identity &amp; Intake</span>
  </header>
  <main>
    <section class="card" id="public-intake">
      <h2>Public Assistance Request</h2>
      <div class="notice">
        <strong>{PRIVACY_NOTICE.title} (v{PRIVACY_NOTICE.version})</strong><br />
        {PRIVACY_NOTICE.summary} {PRIVACY_NOTICE.ai_advisory_notice}
      </div>
      <form id="public-form">
        <label>Contact Name <input name="contact_name" required /></label>
        <label>Household Size <input name="household_size" type="number" min="1" max="25" value="2" /></label>
        <label>ZIP Code <input name="zip_code" placeholder="92315" /></label>
        <label>Phone or Email <input name="phone" placeholder="555-0100" /></label>
        <label>Preferred Language <input name="preferred_language" value="en" /></label>
        <label>Urgency
          <select name="urgency">
            <option value="normal">Normal</option>
            <option value="high">High</option>
            <option value="urgent">Urgent</option>
            <option value="low">Low</option>
          </select>
        </label>
        <label class="hp">Website <input name="website" tabindex="-1" autocomplete="off" /></label>
        <label><input type="checkbox" name="privacy_acknowledged" checked /> I acknowledge the privacy notice</label>
        <button type="submit">Submit Private Request</button>
      </form>
      <pre id="public-result">No submission yet.</pre>
    </section>

    <section class="card" id="staff-households">
      <h2>Staff Household Registry &amp; Duplicate Check</h2>
      <form id="household-form">
        <label>Primary Name <input name="primary_name" required /></label>
        <label>Household Size <input name="household_size" type="number" min="1" max="25" value="3" /></label>
        <label>ZIP Code <input name="zip_code" placeholder="92315" /></label>
        <label>Phone <input name="phone" placeholder="555-0142" /></label>
        <label>Preferred Language <input name="preferred_language" value="en" /></label>
        <button type="submit">Register Household</button>
      </form>
      <div class="warn" id="dup-warning"></div>
      <pre id="household-result">Ready for staff lookup or creation.</pre>
    </section>

    <section class="card" id="intake-queue">
      <h2>Staff Intake Queue &amp; Audit</h2>
      <p style="font-size:0.875rem;color:var(--muted);">
        View active drafts, missing-information requests, and recent audit events.
      </p>
      <button type="button" id="refresh-queue">Refresh Queue</button>
      <pre id="queue-output">Click Refresh Queue to load intakes.</pre>
    </section>
  </main>
  <script>
    const staffHeaders = {{
      "Content-Type": "application/json",
      "X-Tenant-Id": "big-bear-main",
      "X-Actor-Id": "staff-ui",
      "X-Actor-Role": "staff"
    }};

    document.getElementById("public-form").addEventListener("submit", async (e) => {{
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {{
        contact_name: fd.get("contact_name"),
        household_size: Number(fd.get("household_size") || 1),
        zip_code: fd.get("zip_code") || null,
        phone: fd.get("phone") || null,
        preferred_language: fd.get("preferred_language") || "en",
        urgency: fd.get("urgency") || "normal",
        privacy_acknowledged: fd.get("privacy_acknowledged") === "on",
        website: fd.get("website") || ""
      }};
      const res = await fetch("/api/v1/public/intake", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(body)
      }});
      document.getElementById("public-result").textContent = JSON.stringify(await res.json(), null, 2);
    }});

    document.getElementById("household-form").addEventListener("submit", async (e) => {{
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {{
        primary_name: fd.get("primary_name"),
        household_size: Number(fd.get("household_size") || 1),
        zip_code: fd.get("zip_code") || null,
        phone: fd.get("phone") || null,
        accessibility: {{ preferred_language: fd.get("preferred_language") || "en" }}
      }};
      const res = await fetch("/api/v1/households", {{
        method: "POST",
        headers: staffHeaders,
        body: JSON.stringify(body)
      }});
      const data = await res.json();
      const warn = document.getElementById("dup-warning");
      if (data.duplicate_warnings && data.duplicate_warnings.length) {{
        warn.style.display = "block";
        warn.textContent = "Duplicate warning: " + data.duplicate_warnings.length + " possible match(es) detected. Review before merging.";
      }} else {{
        warn.style.display = "none";
      }}
      document.getElementById("household-result").textContent = JSON.stringify(data, null, 2);
    }});

    document.getElementById("refresh-queue").addEventListener("click", async () => {{
      const res = await fetch("/api/v1/intakes", {{ headers: staffHeaders }});
      document.getElementById("queue-output").textContent = JSON.stringify(await res.json(), null, 2);
    }});
  </script>
</body>
</html>
"""


@ui_router.get("/", response_class=HTMLResponse)
def index_view() -> HTMLResponse:
    return HTMLResponse(content=_render_dashboard_html())


@ui_router.get("/ui", response_class=HTMLResponse)
def ui_view() -> HTMLResponse:
    return HTMLResponse(content=_render_dashboard_html())
