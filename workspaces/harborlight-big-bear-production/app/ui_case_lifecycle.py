"""Operational UI view for Harborlight Big Bear Case Lifecycle (PR 1.5)."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.case_lifecycle import QueueType, case_service

router = APIRouter(tags=["case-lifecycle-ui"])


def _render_dashboard_html() -> str:
    unassigned = len(case_service.get_queue(QueueType.UNASSIGNED))
    urgent = len(case_service.get_queue(QueueType.URGENT))
    overdue = len(case_service.get_queue(QueueType.OVERDUE))
    waiting = len(case_service.get_queue(QueueType.WAITING))
    cases = case_service.list_cases()

    rows_html = ""
    for c in cases:
        advisory_badge = (
            f'<span class="badge badge-ai">AI Advisory ({len(c.ai_advisories)})</span>'
            if c.ai_advisories
            else '<span class="muted">None</span>'
        )
        rows_html += (
            f"<tr>"
            f"<td><code>{c.case_id}</code></td>"
            f"<td>{c.household_ref}</td>"
            f'<td><span class="badge badge-status">{c.status.value}</span></td>'
            f'<td><span class="badge badge-priority-{c.priority.value}">{c.priority.value}</span></td>'
            f"<td>{c.eligibility_decision.value}</td>"
            f"<td>{c.assigned_to or 'Unassigned'}</td>"
            f"<td>{advisory_badge}</td>"
            f"</tr>"
        )

    if not rows_html:
        rows_html = (
            '<tr><td colspan="7" class="muted">No cases recorded yet. '
            "Use POST /api/v1/cases to create an intake case.</td></tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear — Assessment &amp; Case Lifecycle</title>
  <style>
    :root {{
      --bg: #f8fafc;
      --surface: #ffffff;
      --border: #e2e8f0;
      --text: #0f172a;
      --muted: #64748b;
      --primary: #1d4ed8;
      --urgent: #b91c1c;
      --warning: #b45309;
      --ai-bg: #eff6ff;
      --ai-text: #1e40af;
    }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    header {{
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      padding: 1rem 2rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    header h1 {{
      margin: 0;
      font-size: 1.25rem;
    }}
    .policy-banner {{
      background: var(--ai-bg);
      color: var(--ai-text);
      padding: 0.65rem 2rem;
      font-size: 0.875rem;
      border-bottom: 1px solid #bfdbfe;
    }}
    main {{
      max-width: 1120px;
      margin: 1.5rem auto;
      padding: 0 1.5rem;
    }}
    .queues {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 1rem;
      margin-bottom: 1.5rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 0.5rem;
      padding: 1rem 1.25rem;
    }}
    .card-label {{
      font-size: 0.8rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
    }}
    .card-value {{
      font-size: 1.75rem;
      font-weight: 700;
      margin-top: 0.25rem;
    }}
    .card-urgent .card-value {{ color: var(--urgent); }}
    .card-overdue .card-value {{ color: var(--warning); }}
    table {{
      width: 100%;
      border-collapse: collapse;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 0.5rem;
      overflow: hidden;
    }}
    th, td {{
      text-align: left;
      padding: 0.75rem 1rem;
      border-bottom: 1px solid var(--border);
      font-size: 0.9rem;
    }}
    th {{
      background: #f1f5f9;
      font-weight: 600;
    }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.5rem;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }}
    .badge-status {{ background: #e2e8f0; color: #1e293b; }}
    .badge-priority-urgent {{ background: #fee2e2; color: #991b1b; }}
    .badge-priority-high {{ background: #ffedd5; color: #9a3412; }}
    .badge-priority-normal {{ background: #e0f2fe; color: #075985; }}
    .badge-priority-low {{ background: #f1f5f9; color: #475569; }}
    .badge-ai {{ background: var(--ai-bg); color: var(--ai-text); }}
    .muted {{ color: var(--muted); }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear — Assessment &amp; Case Lifecycle</h1>
    <span class="muted">PR 1.5 / Roadmap 6.2</span>
  </header>
  <div class="policy-banner" role="note">
    <strong>Human-in-the-Loop Policy:</strong> Eligibility and priority decisions require authorized human staff approval. AI recommendations are strictly advisory.
  </div>
  <main>
    <section class="queues" aria-label="Operational Queues">
      <div class="card">
        <div class="card-label">Unassigned</div>
        <div class="card-value">{unassigned}</div>
      </div>
      <div class="card card-urgent">
        <div class="card-label">Urgent</div>
        <div class="card-value">{urgent}</div>
      </div>
      <div class="card card-overdue">
        <div class="card-label">Overdue</div>
        <div class="card-value">{overdue}</div>
      </div>
      <div class="card">
        <div class="card-label">Waiting (Info Needed)</div>
        <div class="card-value">{waiting}</div>
      </div>
    </section>

    <section aria-label="Active Cases">
      <table>
        <thead>
          <tr>
            <th>Case ID</th>
            <th>Household Ref</th>
            <th>Status</th>
            <th>Priority</th>
            <th>Eligibility</th>
            <th>Assigned To</th>
            <th>AI Advisory</th>
          </tr>
        </thead>
        <tbody>
          {rows_html}
        </tbody>
      </table>
    </section>
  </main>
</body>
</html>"""


@router.get("/ui/cases", response_class=HTMLResponse)
def cases_ui_view() -> HTMLResponse:
    return HTMLResponse(content=_render_dashboard_html())
