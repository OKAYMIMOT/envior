"""UI view for PR 1.32 (PR 04) — Intake workflow completion."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.intake_workflow import intake_workflow_service


router = APIRouter(tags=["intake-workflow-ui-pr04"])


@router.get("/ui/intake-workflow", response_class=HTMLResponse)
def intake_workflow_ui() -> HTMLResponse:
    notice = intake_workflow_service.get_privacy_notice()
    categories = "".join(
        f"<option value='{escape(c)}'>{escape(c.replace('_', ' ').title())}</option>"
        for c in notice.allowed_categories
    )
    urgencies = "".join(
        f"<option value='{escape(u)}'>{escape(u.title())}</option>"
        for u in notice.allowed_urgency_levels
    )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Intake Workflow (PR 04)</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 0; background: #f6f8fa; color: #1f2937; }}
    header {{ background: #1e3a5f; color: #ffffff; padding: 1.25rem 1.5rem; }}
    main {{ max-width: 960px; margin: 1.5rem auto; padding: 0 1rem; display: grid; gap: 1.25rem; }}
    section {{ background: #ffffff; border: 1px solid #d1d5db; border-radius: 8px; padding: 1.25rem; }}
    .notice {{ background: #eff6ff; border-left: 4px solid #1d4ed8; padding: 0.75rem 1rem; border-radius: 4px; margin-bottom: 1rem; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 0.75rem; }}
    label {{ display: block; font-weight: 600; font-size: 0.9rem; margin-bottom: 0.25rem; }}
    input, select, textarea {{ width: 100%; padding: 0.5rem; border: 1px solid #9ca3af; border-radius: 4px; box-sizing: border-box; }}
    .hp {{ display: none; }}
    .badge {{ display: inline-block; padding: 0.15rem 0.5rem; border-radius: 999px; font-size: 0.8rem; background: #e5e7eb; }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear — Intake Workflow (PR 04)</h1>
    <p>Privacy-minimized public and staff intake with draft/resume, missing-information tracking, and enumeration protection.</p>
  </header>
  <main>
    <section aria-labelledby="privacy-heading">
      <h2 id="privacy-heading">Public Privacy Notice <span class="badge">{escape(notice.version)}</span></h2>
      <div class="notice">{escape(notice.notice_text)}</div>
      <form id="public-intake-form" action="/api/v1/intake/public/submit" method="post">
        <div class="grid">
          <div><label for="primary_name">Primary Name</label><input id="primary_name" name="primary_name" type="text" required /></div>
          <div><label for="household_size">Household Size</label><input id="household_size" name="household_size" type="number" min="1" max="25" value="1" required /></div>
          <div><label for="phone">Phone</label><input id="phone" name="phone" type="tel" /></div>
          <div><label for="email">Email</label><input id="email" name="email" type="email" /></div>
          <div><label for="category">Category</label><select id="category" name="category">{categories}</select></div>
          <div><label for="urgency">Urgency</label><select id="urgency" name="urgency">{urgencies}</select></div>
        </div>
        <div class="hp"><label for="website_url">Website</label><input id="website_url" name="website_url" type="text" tabindex="-1" autocomplete="off" /></div>
        <p><label><input type="checkbox" name="privacy_notice_acknowledged" required /> I acknowledge the Big Bear Food Pantry privacy notice.</label></p>
      </form>
    </section>
    <section aria-labelledby="staff-heading">
      <h2 id="staff-heading">Staff Intake &amp; Review Endpoints</h2>
      <ul>
        <li><code>POST /api/v1/intake/public/drafts</code> &amp; <code>PATCH /api/v1/intake/public/drafts/{{request_id}}</code> — Draft &amp; resume with private token</li>
        <li><code>POST /api/v1/intake/public/submit</code> — Private reviewable submission (no household enumeration)</li>
        <li><code>POST /api/v1/intake/staff/submit</code> — Staff walk-in/phone/partner intake with household linking &amp; duplicate indicators</li>
        <li><code>POST /api/v1/intake/staff/requests/{{request_id}}/request-info</code> — Flag missing information</li>
        <li><code>POST /api/v1/intake/staff/requests/{{request_id}}/link-household</code> — Link intake request to household record</li>
      </ul>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=html)
