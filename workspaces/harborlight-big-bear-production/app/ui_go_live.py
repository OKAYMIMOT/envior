"""UI view for PR 1.24 — Go-live gates & production release certification."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.go_live_gates import go_live_gate_service


router = APIRouter(tags=["go-live-ui"])


@router.get("/ui/go-live", response_class=HTMLResponse)
def go_live_ui() -> HTMLResponse:
    readiness = go_live_gate_service.evaluate_readiness()
    rel = readiness["release_record"]
    authorized = readiness["authorized"]
    blockers = readiness["blockers"]

    status_badge_class = "badge-ok" if authorized else "badge-warn"
    status_badge_text = (
        "GO-LIVE AUTHORIZED" if authorized else "BLOCKED — DO NOT AUTHORIZE"
    )

    blocker_html = ""
    if blockers:
        items = "".join(f"<li>{html.escape(b)}</li>" for b in blockers)
        blocker_html = (
            "<section class='banner-warn' role='alert'>"
            f"<strong>Open Release Blockers ({len(blockers)}):</strong>"
            f"<ul>{items}</ul>"
            "</section>"
        )

    gate_rows = []
    for g in readiness["gates"]:
        badge_cls = "badge-ok" if g["status"] == "passed" else "badge-warn"
        gate_rows.append(
            "<tr>"
            f"<td><code>{html.escape(g['gate_id'])}</code></td>"
            f"<td><strong>{html.escape(g['title'])}</strong><br/><span class='muted'>{html.escape(g['description'])}</span></td>"
            f"<td><span class='{badge_cls}'>{html.escape(g['status'].upper())}</span></td>"
            f"<td>{html.escape(g['verified_by'] or '—')}</td>"
            f"<td>{html.escape(g['evidence_summary'] or 'Pending evidence')}</td>"
            "</tr>"
        )

    limitations_html = (
        "".join(f"<li>{html.escape(lim)}</li>" for lim in rel["known_limitations"])
        if rel["known_limitations"]
        else "<li class='muted'>None recorded.</li>"
    )

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Go-Live Gates (PR 1.24)</title>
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
      line-height: 1.5;
      background: var(--bg);
      color: var(--text);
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
    main {{
      max-width: 1120px;
      margin: 1.5rem auto;
      padding: 0 1rem 2rem;
      display: grid;
      gap: 1.25rem;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 1rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.25rem;
    }}
    .card h2 {{
      margin: 0 0 0.75rem;
      font-size: 1.1rem;
    }}
    .kpi-label {{
      font-size: 0.85rem;
      color: var(--muted);
    }}
    .kpi-value {{
      font-size: 1.4rem;
      font-weight: 700;
      margin-top: 0.25rem;
    }}
    .badge-ok {{
      display: inline-block;
      padding: 0.2rem 0.6rem;
      border-radius: 6px;
      background: var(--accent-soft);
      color: var(--accent);
      font-weight: 600;
      font-size: 0.85rem;
    }}
    .badge-warn {{
      display: inline-block;
      padding: 0.2rem 0.6rem;
      border-radius: 6px;
      background: var(--warn-soft);
      color: var(--warn);
      font-weight: 600;
      font-size: 0.85rem;
    }}
    .banner-warn {{
      background: var(--warn-soft);
      border: 1px solid var(--warn);
      color: var(--warn);
      border-radius: 6px;
      padding: 0.9rem 1.1rem;
    }}
    .banner-warn ul {{
      margin: 0.5rem 0 0;
      padding-left: 1.25rem;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.92rem;
    }}
    th, td {{
      text-align: left;
      padding: 0.6rem 0.5rem;
      border-bottom: 1px solid var(--border);
      vertical-align: top;
    }}
    .muted {{
      color: var(--muted);
      font-size: 0.85rem;
    }}
    dl {{
      display: grid;
      grid-template-columns: max-content 1fr;
      gap: 0.4rem 1.25rem;
      margin: 0;
    }}
    dt {{
      font-weight: 600;
      color: var(--muted);
    }}
    dd {{
      margin: 0;
    }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear · PR 1.24 Go-Live Gates &amp; Release Certification</h1>
    <span class="{status_badge_class}">{status_badge_text}</span>
  </header>
  <main>
    {blocker_html}
    <section class="kpi-grid" aria-label="Go-live readiness summary">
      <div class="card">
        <div class="kpi-label">Gates Passed</div>
        <div class="kpi-value">{readiness['passed_count']} / {readiness['total_gates']}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Open Blockers</div>
        <div class="kpi-value">{len(blockers)}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Release Commit</div>
        <div class="kpi-value"><code>{html.escape(rel['release_commit_sha'] or 'UNSET')}</code></div>
      </div>
      <div class="card">
        <div class="kpi-label">Leadership Sign-Off</div>
        <div class="kpi-value">{html.escape(rel['leadership_approver'] or 'PENDING')}</div>
      </div>
    </section>

    <section class="card">
      <h2>Release Certification &amp; Recovery Owners</h2>
      <dl>
        <dt>Environment</dt><dd>{html.escape(rel['environment'] or 'UNSET')}</dd>
        <dt>Rollback Owner</dt><dd>{html.escape(rel['rollback_owner'] or 'UNASSIGNED')}</dd>
        <dt>Incident Owner</dt><dd>{html.escape(rel['incident_owner'] or 'UNASSIGNED')}</dd>
        <dt>Recovery Owner</dt><dd>{html.escape(rel['recovery_owner'] or 'UNASSIGNED')}</dd>
        <dt>Rollback Plan</dt><dd>{html.escape(rel['rollback_plan'] or 'Not yet recorded.')}</dd>
      </dl>
      <h3 style="margin: 1rem 0 0.4rem; font-size: 0.95rem;">Known Limitations</h3>
      <ul style="margin: 0; padding-left: 1.25rem;">{limitations_html}</ul>
    </section>

    <section class="card">
      <h2>Mandatory Go-Live Gates</h2>
      <table>
        <thead>
          <tr>
            <th>Gate ID</th>
            <th>Requirement</th>
            <th>Status</th>
            <th>Verified By</th>
            <th>Evidence</th>
          </tr>
        </thead>
        <tbody>
          {''.join(gate_rows)}
        </tbody>
      </table>
    </section>
  </main>
</body>
</html>
"""
    return HTMLResponse(content=page)
