"""Operational UI view for Harborlight Big Bear Director Dashboard & Reports (PR 1.14 / Roadmap 7.2)."""

from __future__ import annotations

from datetime import date, timedelta
from html import escape
from typing import Optional

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse

from app.director_reports import DEFAULT_TIMEZONE, director_report_service

router = APIRouter(tags=["director-ui"])


def _render_director_html(start_date: date, end_date: date, tz_name: str) -> str:
    report = director_report_service.generate_dashboard(
        start_date=start_date,
        end_date=end_date,
        tz_name=tz_name,
    )
    ec = report.entity_counts
    ful = report.fulfillment
    inv = report.inventory_and_food_safety
    don = report.donations
    vol = report.volunteers
    ref = report.referrals
    comm = report.communication_exceptions
    rec = report.reconciliation

    rec_cls = "badge-ok" if rec.reconciled else "badge-warn"
    rec_label = (
        f"Reconciled ({rec.discrepancy_count} discrepancies)"
        if rec.reconciled
        else f"Discrepancy Detected ({rec.discrepancy_count})"
    )

    metric_rows = "".join(
        "<tr>"
        f"<td><code>{escape(m.metric_id)}</code></td>"
        f"<td>{escape(m.name)}</td>"
        f"<td>{escape(m.numerator)}</td>"
        f"<td>{escape(m.denominator)}</td>"
        f"<td><code>{escape(m.source_system)}</code></td>"
        "</tr>"
        for m in report.metric_definitions
    )

    rec_rows = "".join(
        "<tr>"
        f"<td><code>{escape(c.domain)}</code></td>"
        f"<td>{c.source_count}</td>"
        f"<td>{c.reported_count}</td>"
        f"<td>{c.delta}</td>"
        f'<td><span class="badge {"badge-ok" if c.delta == 0 else "badge-warn"}">{escape(c.status)}</span></td>'
        "</tr>"
        for c in rec.checks
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear — Director Dashboard &amp; Reconciled Reports (PR 1.14)</title>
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
      gap: 0.75rem;
    }}
    header h1 {{
      margin: 0;
      font-size: 1.25rem;
    }}
    .scope {{
      font-size: 0.875rem;
      opacity: 0.92;
    }}
    main {{
      max-width: 1180px;
      margin: 1.25rem auto;
      padding: 0 1.25rem 2rem;
      display: grid;
      gap: 1.25rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.1rem 1.25rem;
    }}
    .card h2 {{
      margin: 0 0 0.75rem;
      font-size: 1.1rem;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 0.9rem;
    }}
    .kpi {{
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 0.85rem;
    }}
    .kpi-label {{
      font-size: 0.8rem;
      color: var(--muted);
    }}
    .kpi-val {{
      font-size: 1.45rem;
      font-weight: 700;
      color: var(--accent);
    }}
    .grid-2 {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 1.25rem;
    }}
    .callout {{
      background: var(--accent-soft);
      border-left: 4px solid var(--accent);
      border-radius: 6px;
      padding: 0.75rem 1rem;
      font-size: 0.9rem;
    }}
    .warn-banner {{
      background: var(--warn-soft);
      border-left: 4px solid var(--warn);
      border-radius: 6px;
      padding: 0.75rem 1rem;
      font-size: 0.9rem;
      color: var(--warn);
    }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.55rem;
      border-radius: 999px;
      font-size: 0.8rem;
      font-weight: 600;
    }}
    .badge-ok {{
      background: var(--accent-soft);
      color: var(--accent);
    }}
    .badge-warn {{
      background: var(--warn-soft);
      color: var(--warn);
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.88rem;
    }}
    th, td {{
      text-align: left;
      padding: 0.5rem 0.6rem;
      border-bottom: 1px solid var(--border);
    }}
    th {{
      color: var(--muted);
      font-weight: 600;
    }}
    .muted {{
      color: var(--muted);
      font-size: 0.85rem;
    }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight Big Bear Food Pantry — Director Dashboard</h1>
      <div class="scope">PR 1.14 · 7.2 Director Dashboard &amp; Reconciled Reports</div>
    </div>
    <div>
      <span class="badge {rec_cls}">{escape(rec_label)}</span>
    </div>
  </header>

  <main>
    <section class="callout">
      <strong>Report Window:</strong> {escape(start_date.isoformat())} to {escape(end_date.isoformat())}
      · <strong>Timezone:</strong> <code>{escape(tz_name)}</code>
      · <strong>Privacy:</strong> {escape(report.privacy_notice)}
    </section>

    <section class="warn-banner" role="note">
      <strong>Finance &amp; Accounting Boundary:</strong> {escape(report.accounting_boundary_notice)}
    </section>

    <section class="card">
      <h2>Distinct Entity Counts (People · Households · Requests · Visits · Distributions)</h2>
      <div class="kpi-grid">
        <div class="kpi"><div class="kpi-label">Households Served</div><div class="kpi-val">{ec["households_served"]}</div></div>
        <div class="kpi"><div class="kpi-label">People Served (Recorded)</div><div class="kpi-val">{ec["people_served_recorded"]}</div><div class="muted">Missing size: {ec["households_with_missing_size"]}</div></div>
        <div class="kpi"><div class="kpi-label">Assistance Requests</div><div class="kpi-val">{ec["requests_total"]}</div></div>
        <div class="kpi"><div class="kpi-label">Pantry Visits</div><div class="kpi-val">{ec["visits_total"]}</div><div class="muted">Appt {ec["visits_appointment"]} · Walk-in {ec["visits_walk_in"]}</div></div>
        <div class="kpi"><div class="kpi-label">Distributions</div><div class="kpi-val">{ec["distributions_total"]}</div></div>
      </div>
    </section>

    <section class="grid-2">
      <div class="card">
        <h2>Fulfillment &amp; Unmet Demand</h2>
        <p>Full: <strong>{ful["full_distributions"]}</strong> · Partial: <strong>{ful["partial_distributions"]}</strong> · Unmet: <strong>{ful["unmet_distributions"]}</strong></p>
        <p>Requested Units: <strong>{ful["requested_units"]}</strong> · Distributed: <strong>{ful["distributed_units"]}</strong> · Unmet Units: <strong>{ful["unmet_demand_units"]}</strong></p>
      </div>
      <div class="card">
        <h2>Inventory, Food Safety &amp; Write-Offs</h2>
        <p>On Hand: <strong>{inv["total_on_hand"]}</strong> · Reserved: <strong>{inv["total_reserved"]}</strong> · Available: <strong>{inv["total_available"]}</strong> · Low-Stock SKUs: <strong>{inv["low_stock_skus"]}</strong></p>
        <p>Near Expiry: <strong>{inv["near_expiry_lots"]}</strong> · Held: <strong>{inv["held_lots"]}</strong> · Expired: <strong>{inv["expired_lots"]}</strong> · Recalled: <strong>{inv["recalled_lots"]}</strong> · Write-Off Units: <strong>{inv["write_off_units"]}</strong></p>
      </div>
      <div class="card">
        <h2>Donations &amp; Volunteers</h2>
        <p>In-Kind Units Posted: <strong>{don["in_kind_units_posted"]}</strong> (Rejected: {don["in_kind_rejected_count"]}) · Monetary Log: <strong>${don["monetary_log_total_usd"]:.2f}</strong></p>
        <p>Volunteer Shifts: <strong>{vol["scheduled_shifts"]}</strong> (Understaffed: {vol["understaffed_shifts"]}) · Hours Logged: <strong>{vol["total_hours_logged"]}</strong></p>
      </div>
      <div class="card">
        <h2>Referrals &amp; Communication Exceptions</h2>
        <p>Referrals Sent: <strong>{ref["referrals_sent"]}</strong> · Service Received: <strong>{ref["referrals_service_received"]}</strong> · Unconfirmed: <strong>{ref["referrals_unconfirmed"]}</strong></p>
        <p>Comm Exceptions: <strong>{comm["total_exceptions"]}</strong> (Failed: {comm["delivery_failed"]}, Opt-Out Blocked: {comm["opt_out_blocked"]}, Retry Pending: {comm["retry_pending"]})</p>
      </div>
    </section>

    <section class="card">
      <h2>Source-Record Reconciliation</h2>
      <table>
        <thead><tr><th>Domain</th><th>Source Count</th><th>Reported Count</th><th>Delta</th><th>Status</th></tr></thead>
        <tbody>{rec_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Metric Semantics &amp; Definitions</h2>
      <table>
        <thead><tr><th>Metric ID</th><th>Name</th><th>Numerator</th><th>Denominator</th><th>Source</th></tr></thead>
        <tbody>{metric_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""


@router.get("/ui/director", response_class=HTMLResponse)
def director_dashboard_ui(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    timezone: str = Query(default=DEFAULT_TIMEZONE),
) -> HTMLResponse:
    today = date.today()
    e = end_date or today
    s = start_date or (e - timedelta(days=30))
    return HTMLResponse(content=_render_director_html(start_date=s, end_date=e, tz_name=timezone))
