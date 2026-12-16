"""Server-rendered HTML UI for Daily Operations Brief & Exception Queue (PR 1.15 / Roadmap 7.3)."""

from __future__ import annotations

from datetime import date
from html import escape
from typing import Optional

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse

from app.daily_ops import ExceptionSeverity, daily_ops_service

router = APIRouter(tags=["daily-ops-ui"])


@router.get("/ui/daily-ops", response_class=HTMLResponse)
def daily_ops_ui(
    brief_date: Optional[date] = Query(default=None),
    include_ai_summary: bool = Query(default=False),
) -> HTMLResponse:
    """Render the Daily Operations Brief and Exception Queue view."""
    brief = daily_ops_service.build_daily_brief(
        brief_date=brief_date,
        include_resolved=False,
        include_ai_summary=include_ai_summary,
    )
    c = brief.counts

    dist_rows = ""
    for d in brief.scheduled_distributions:
        dist_rows += (
            "<tr>"
            f"<td><strong>{escape(d.title)}</strong></td>"
            f"<td>{escape(d.session_date)}</td>"
            f"<td>{d.booked}/{d.capacity}</td>"
            f"<td><span class='badge'>{escape(d.status)}</span></td>"
            f"<td><a href='{escape(d.source.source_link)}'>Open Manifest</a></td>"
            "</tr>"
        )
    if not dist_rows:
        dist_rows = "<tr><td colspan='5' class='muted'>No distribution sessions scheduled for this date.</td></tr>"

    exc_rows = ""
    for exc in brief.exceptions:
        badge_cls = (
            "badge warn"
            if exc.severity in {ExceptionSeverity.CRITICAL, ExceptionSeverity.HIGH}
            else "badge"
        )
        owner_label = escape(exc.owner) if exc.owner else "<em>Unassigned</em>"
        exc_rows += (
            "<tr>"
            f"<td><span class='{badge_cls}'>{escape(exc.severity.value.upper())}</span></td>"
            f"<td><code>{escape(exc.category.value)}</code></td>"
            f"<td><strong>{escape(exc.title)}</strong><div class='muted'>{escape(exc.summary)}</div></td>"
            f"<td>{owner_label}</td>"
            f"<td>{exc.age_hours:.1f}h</td>"
            f"<td>{escape(exc.status.value)}</td>"
            f"<td>{escape(exc.next_action)}</td>"
            f"<td><a href='{escape(exc.source.source_link)}'>{escape(exc.source.source_id)}</a></td>"
            "</tr>"
        )
    if not exc_rows:
        exc_rows = "<tr><td colspan='8' class='muted'>No open operational exceptions for this date.</td></tr>"

    ai_banner = ""
    if brief.ai_summary is not None:
        ai_banner = (
            "<div class='callout'>"
            "<strong>Advisory AI Summary (Does Not Replace Deterministic Counts):</strong> "
            f"{escape(brief.ai_summary.summary_text)}"
            "</div>"
        )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>Harborlight Daily Operations &amp; Exception Queue (PR 1.15)</title>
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
    }}
    header h1 {{
      margin: 0;
      font-size: 1.25rem;
    }}
    header p {{
      margin: 0.25rem 0 0;
      font-size: 0.9rem;
      opacity: 0.92;
    }}
    main {{
      max-width: 1180px;
      margin: 1.25rem auto;
      padding: 0 1rem 2rem;
      display: grid;
      gap: 1.25rem;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 0.75rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.25rem;
    }}
    .kpi-value {{
      font-size: 1.5rem;
      font-weight: 700;
      color: var(--accent);
    }}
    .kpi-value.warn {{
      color: var(--warn);
    }}
    .kpi-label {{
      font-size: 0.85rem;
      color: var(--muted);
    }}
    .callout {{
      background: var(--accent-soft);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.75rem 1rem;
      font-size: 0.92rem;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.9rem;
    }}
    th, td {{
      text-align: left;
      padding: 0.6rem 0.5rem;
      border-bottom: 1px solid var(--border);
      vertical-align: top;
    }}
    th {{
      color: var(--muted);
      font-weight: 600;
    }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.5rem;
      border-radius: 6px;
      background: var(--accent-soft);
      color: var(--accent);
      font-size: 0.78rem;
      font-weight: 600;
    }}
    .badge.warn {{
      background: var(--warn-soft);
      color: var(--warn);
    }}
    .muted {{
      color: var(--muted);
      font-size: 0.85rem;
    }}
    a {{
      color: var(--accent);
      text-decoration: underline;
    }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <p>PR 1.15 · 7.3 Daily Operations Brief &amp; Exception Queue ({escape(brief.brief_date.isoformat())})</p>
  </header>
  <main>
    {ai_banner}
    <section class="kpi-grid" aria-label="Deterministic Daily Operations Counts">
      <div class="card"><div class="kpi-value">{c.scheduled_distributions}</div><div class="kpi-label">Scheduled Distributions</div></div>
      <div class="card"><div class="kpi-value {'warn' if c.urgent_unassigned_requests else ''}">{c.urgent_unassigned_requests}</div><div class="kpi-label">Urgent / Unassigned Requests</div></div>
      <div class="card"><div class="kpi-value {'warn' if c.low_stock_items else ''}">{c.low_stock_items}</div><div class="kpi-label">Low Stock Items</div></div>
      <div class="card"><div class="kpi-value {'warn' if c.expiry_or_hold_lots else ''}">{c.expiry_or_hold_lots}</div><div class="kpi-label">Expiry / Hold Lots</div></div>
      <div class="card"><div class="kpi-value {'warn' if c.volunteer_gaps else ''}">{c.volunteer_gaps}</div><div class="kpi-label">Volunteer Gaps</div></div>
      <div class="card"><div class="kpi-value {'warn' if c.overdue_followups else ''}">{c.overdue_followups}</div><div class="kpi-label">Overdue Follow-ups</div></div>
      <div class="card"><div class="kpi-value {'warn' if c.failed_communications else ''}">{c.failed_communications}</div><div class="kpi-label">Failed Communications</div></div>
    </section>

    <section class="card">
      <h2>Scheduled Distributions</h2>
      <table>
        <thead>
          <tr><th>Session</th><th>Date</th><th>Booked / Capacity</th><th>Status</th><th>Source</th></tr>
        </thead>
        <tbody>{dist_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Operational Exception Queue ({c.total_open_exceptions} Open)</h2>
      <table>
        <thead>
          <tr>
            <th>Severity</th>
            <th>Category</th>
            <th>Exception</th>
            <th>Owner</th>
            <th>Age</th>
            <th>Status</th>
            <th>Next Action</th>
            <th>Source</th>
          </tr>
        </thead>
        <tbody>{exc_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=html)
