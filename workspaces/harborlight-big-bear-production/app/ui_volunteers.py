"""Operational UI view for Harborlight Big Bear Volunteers & Daily Roster (PR 1.10 / Roadmap 6.7)."""

from __future__ import annotations

from datetime import date
from html import escape
from typing import Optional

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse

from app.volunteers import ActorRole, volunteer_service

router = APIRouter(tags=["volunteers-ui"])


def _render_volunteers_html(roster_date: date) -> str:
    volunteers = volunteer_service.list_volunteers(viewer_role=ActorRole.VIEWER)
    roster = volunteer_service.get_daily_roster(roster_date=roster_date)
    hours_summary = volunteer_service.get_hours_summary()
    total_hours = round(sum(h.total_hours for h in hours_summary), 2)

    warnings_html = ""
    if roster.understaffed_warnings:
        items = "".join(f"<li>{escape(w)}</li>" for w in roster.understaffed_warnings)
        warnings_html = (
            '<section class="warn-banner" role="alert">'
            f"<strong>Understaffed Shift Warnings ({roster.understaffed_count})</strong>"
            f"<ul>{items}</ul>"
            "</section>"
        )

    shift_rows = ""
    for entry in roster.shifts:
        s = entry.shift
        status_cls = "badge-warn" if entry.is_understaffed else "badge-ok"
        status_text = (
            f"Understaffed (-{entry.staffing_gap})" if entry.is_understaffed else s.status.value
        )
        names = ", ".join(escape(a.volunteer_name) for a in entry.assignments) or "None assigned"
        shift_rows += (
            "<tr>"
            f"<td><code>{escape(s.shift_id)}</code></td>"
            f"<td>{escape(s.title)}</td>"
            f"<td>{escape(s.start_time)}–{escape(s.end_time)}</td>"
            f"<td>{escape(s.required_role)}</td>"
            f"<td>{entry.assigned_count} / {entry.capacity} (min {entry.min_volunteers})</td>"
            f'<td><span class="badge {status_cls}">{escape(status_text)}</span></td>'
            f"<td>{names}</td>"
            "</tr>"
        )
    if not shift_rows:
        shift_rows = (
            '<tr><td colspan="7" class="muted">No shifts scheduled for '
            f"{escape(roster_date.isoformat())}. Use POST /api/v1/volunteers/shifts to schedule shifts.</td></tr>"
        )

    vol_rows = ""
    for v in volunteers:
        skills = ", ".join(escape(sk) for sk in v.skills) or "general"
        avail = ", ".join(escape(av) for av in v.availability) or "unspecified"
        vol_rows += (
            "<tr>"
            f"<td><code>{escape(v.volunteer_id)}</code></td>"
            f"<td>{escape(v.display_name)}</td>"
            f"<td>{skills}</td>"
            f"<td>{avail}</td>"
            f"<td><span class='muted'>Redacted (coordinator role required)</span></td>"
            "</tr>"
        )
    if not vol_rows:
        vol_rows = (
            '<tr><td colspan="5" class="muted">No volunteer profiles recorded yet. '
            "Use POST /api/v1/volunteers to register a volunteer.</td></tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear — Volunteers &amp; Daily Roster (PR 1.10)</title>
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
    }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    header {{
      background: var(--accent);
      color: #ffffff;
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 0.5rem;
    }}
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    .scope {{ font-size: 0.875rem; opacity: 0.9; }}
    main {{
      max-width: 1120px;
      margin: 1.5rem auto;
      padding: 0 1.25rem;
      display: grid;
      gap: 1.25rem;
    }}
    .stats {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 1rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.25rem;
    }}
    .card h2 {{ margin: 0 0 0.75rem 0; font-size: 1.1rem; }}
    .stat-label {{ font-size: 0.8rem; text-transform: uppercase; color: var(--muted); }}
    .stat-value {{ font-size: 1.65rem; font-weight: 700; color: var(--accent); }}
    .warn-banner {{
      background: var(--warn-soft);
      border: 1px solid var(--warn);
      color: var(--warn);
      border-radius: 6px;
      padding: 0.85rem 1.1rem;
    }}
    .warn-banner ul {{ margin: 0.4rem 0 0 1.2rem; padding: 0; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 0.6rem 0.5rem; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; }}
    .muted {{ color: var(--muted); }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.5rem;
      border-radius: 6px;
      font-size: 0.8rem;
      font-weight: 600;
    }}
    .badge-ok {{ background: var(--accent-soft); color: var(--accent); }}
    .badge-warn {{ background: var(--warn-soft); color: var(--warn); }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry — Volunteers</h1>
    <span class="scope">PR 1.10 &middot; 6.7 Volunteer Scheduling, Roster &amp; Attendance</span>
  </header>
  <main>
    <section class="stats" aria-label="Volunteer summary metrics">
      <div class="card">
        <div class="stat-label">Active Volunteers</div>
        <div class="stat-value">{len(volunteers)}</div>
      </div>
      <div class="card">
        <div class="stat-label">Shifts ({escape(roster_date.isoformat())})</div>
        <div class="stat-value">{roster.total_shifts}</div>
      </div>
      <div class="card">
        <div class="stat-label">Understaffed Warnings</div>
        <div class="stat-value">{roster.understaffed_count}</div>
      </div>
      <div class="card">
        <div class="stat-label">Total Hours Logged</div>
        <div class="stat-value">{total_hours}</div>
      </div>
    </section>

    {warnings_html}

    <section class="card">
      <h2>Daily Shift Roster ({escape(roster_date.isoformat())})</h2>
      <table>
        <thead>
          <tr>
            <th>Shift ID</th>
            <th>Title</th>
            <th>Window</th>
            <th>Role</th>
            <th>Staffing</th>
            <th>Status</th>
            <th>Assigned Volunteers</th>
          </tr>
        </thead>
        <tbody>{shift_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Volunteer Directory (Privacy-Minimized)</h2>
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>Name</th>
            <th>Skills / Roles</th>
            <th>Availability</th>
            <th>Contact Details</th>
          </tr>
        </thead>
        <tbody>{vol_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""


@router.get("/ui/volunteers", response_class=HTMLResponse)
def volunteers_ui(roster_date: Optional[date] = Query(default=None)) -> HTMLResponse:
    target_date = roster_date or date.today()
    return HTMLResponse(content=_render_volunteers_html(target_date))
