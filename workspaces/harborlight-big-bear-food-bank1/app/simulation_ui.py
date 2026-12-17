"""Server-rendered UI for PR QA-43 — Complete Big Bear Pantry-Day Simulation."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.simulation_service import pantry_simulation_service

simulation_ui_router = APIRouter(tags=["pantry-simulation-ui"])


@simulation_ui_router.get("/simulation", response_class=HTMLResponse)
@simulation_ui_router.get("/ui/simulation", response_class=HTMLResponse)
def render_simulation_dashboard() -> str:
    """Render the Big Bear Pantry-Day Simulation dashboard."""
    latest = pantry_simulation_service.get_latest_run()
    if latest is None:
        latest = pantry_simulation_service.run_pantry_day_simulation()

    step_rows = []
    for s in latest.steps:
        badge_class = "badge-pass" if s.status.value == "passed" else "badge-fail"
        step_rows.append(
            f"<tr>"
            f"<td>{s.step_number}</td>"
            f"<td><strong>{escape(s.name)}</strong></td>"
            f"<td><span class='tag'>{escape(s.domain)}</span></td>"
            f"<td><span class='{badge_class}'>{escape(s.status.value.upper())}</span></td>"
            f"<td>{escape(s.summary)}</td>"
            f"<td>{s.duration_ms:.2f} ms</td>"
            f"</tr>"
        )

    assertion_rows = []
    for a in latest.assertions:
        badge_class = "badge-pass" if a.passed else "badge-fail"
        assertion_rows.append(
            f"<tr>"
            f"<td><code>{escape(a.assertion_id)}</code></td>"
            f"<td>{escape(a.category)}</td>"
            f"<td>{escape(a.description)}</td>"
            f"<td><span class='{badge_class}'>{'PASS' if a.passed else 'FAIL'}</span></td>"
            f"<td>{escape(a.actual)}</td>"
            f"</tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Big Bear Pantry-Day Simulation — Harborlight</title>
  <style>
    body {{ font-family: Inter, system-ui, -apple-system, sans-serif; background: #f8fafc; color: #0f172a; margin: 0; padding: 24px; }}
    .container {{ max-width: 1120px; margin: 0 auto; }}
    .header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px; }}
    .title {{ font-size: 1.75rem; font-weight: 700; color: #1e3a5f; margin: 0; }}
    .subtitle {{ color: #475569; margin: 4px 0 0; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; margin-bottom: 24px; }}
    .card {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px; }}
    .card-label {{ font-size: 0.85rem; color: #64748b; text-transform: uppercase; letter-spacing: 0.04em; }}
    .card-value {{ font-size: 1.5rem; font-weight: 700; color: #0f172a; margin-top: 6px; }}
    .panel {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 20px; margin-bottom: 24px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid #e2e8f0; }}
    th {{ background: #f1f5f9; color: #334155; font-weight: 600; }}
    .badge-pass {{ background: #dcfce7; color: #166534; padding: 3px 8px; border-radius: 999px; font-weight: 600; font-size: 0.78rem; }}
    .badge-fail {{ background: #fee2e2; color: #991b1b; padding: 3px 8px; border-radius: 999px; font-weight: 600; font-size: 0.78rem; }}
    .tag {{ background: #e2e8f0; color: #334155; padding: 2px 8px; border-radius: 6px; font-size: 0.78rem; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <div>
        <h1 class="title">Big Bear Pantry-Day Simulation (PR QA-43)</h1>
        <p class="subtitle">Run ID: <code>{escape(latest.run_id)}</code> &middot; {escape(latest.pantry_name)}</p>
      </div>
      <span class="{'badge-pass' if latest.overall_status.value == 'passed' else 'badge-fail'}">
        {escape(latest.overall_status.value.upper())}
      </span>
    </div>

    <div class="cards">
      <div class="card">
        <div class="card-label">Workflow Steps</div>
        <div class="card-value">{latest.passed_steps} / {latest.total_steps}</div>
      </div>
      <div class="card">
        <div class="card-label">Assertions</div>
        <div class="card-value">{'ALL PASSED' if latest.all_assertions_passed else 'FAILED'}</div>
      </div>
      <div class="card">
        <div class="card-label">Audit Entries</div>
        <div class="card-value">{latest.audit_trail_count}</div>
      </div>
      <div class="card">
        <div class="card-label">Backup &amp; Recovery</div>
        <div class="card-value">{'VERIFIED' if latest.backup_verified and latest.recovery_verified else 'PENDING'}</div>
      </div>
    </div>

    <div class="panel">
      <h2>Database, Inventory &amp; Audit Assertions</h2>
      <table>
        <thead>
          <tr><th>ID</th><th>Category</th><th>Assertion</th><th>Status</th><th>Observed</th></tr>
        </thead>
        <tbody>
          {''.join(assertion_rows)}
        </tbody>
      </table>
    </div>

    <div class="panel">
      <h2>28-Step Integrated Pantry-Day Execution Log</h2>
      <table>
        <thead>
          <tr><th>#</th><th>Step</th><th>Domain</th><th>Status</th><th>Summary</th><th>Duration</th></tr>
        </thead>
        <tbody>
          {''.join(step_rows)}
        </tbody>
      </table>
    </div>
  </div>
</body>
</html>
"""
