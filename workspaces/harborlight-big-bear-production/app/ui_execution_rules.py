"""UI view for PR 1.25 — Mandatory execution rules & PR compliance governance."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.execution_rules import execution_rules_service

router = APIRouter(tags=["execution-rules-ui"])


@router.get("/ui/execution-rules", response_class=HTMLResponse)
def execution_rules_ui() -> HTMLResponse:
    rules = execution_rules_service.list_rules()
    evaluations = execution_rules_service.list_evaluations()
    compliant_count = sum(1 for e in evaluations if e.compliant)
    blocked_count = len(evaluations) - compliant_count

    rule_rows = "".join(
        "<tr>"
        f"<td><strong>#{r.number}</strong></td>"
        f"<td><code>{escape(r.rule_id)}</code></td>"
        f"<td>{escape(r.title)}</td>"
        f"<td>{escape(r.category)}</td>"
        f"<td>{escape(r.description)}</td>"
        "</tr>"
        for r in rules
    )

    if evaluations:
        eval_rows = "".join(
            "<tr>"
            f"<td><code>{escape(e.evaluation_id)}</code></td>"
            f"<td>{escape(e.pr_code)}</td>"
            f"<td><code>{escape(e.branch_name)}</code></td>"
            f"<td>{e.passed_count}/{e.total_rules}</td>"
            f"<td><span class='badge {'ok' if e.compliant else 'warn'}'>"
            f"{'COMPLIANT' if e.compliant else 'BLOCKED'}</span></td>"
            f"<td>{escape(e.readiness_label)}</td>"
            "</tr>"
            for e in evaluations
        )
    else:
        eval_rows = (
            "<tr><td colspan='6' class='muted'>"
            "No PR compliance evaluations recorded yet. POST to "
            "<code>/api/v1/execution-rules/evaluate</code> to evaluate a PR."
            "</td></tr>"
        )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight · Mandatory Execution Rules (PR 1.25)</title>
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
    main {{
      max-width: 1120px;
      margin: 1.25rem auto;
      padding: 0 1rem 2rem;
      display: grid;
      gap: 1.25rem;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 1rem;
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
    .muted {{
      color: var(--muted);
      font-size: 0.9rem;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.92rem;
    }}
    th, td {{
      text-align: left;
      padding: 0.55rem 0.65rem;
      border-bottom: 1px solid var(--border);
      vertical-align: top;
    }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.5rem;
      border-radius: 6px;
      font-size: 0.8rem;
      font-weight: 600;
    }}
    .badge.ok {{
      background: var(--accent-soft);
      color: var(--accent);
    }}
    .badge.warn {{
      background: var(--warn-soft);
      color: var(--warn);
    }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry · PR 1.25 Mandatory Execution Rules</h1>
  </header>
  <main>
    <section class="kpi-grid">
      <div class="card">
        <div class="muted">Canonical Rules</div>
        <div class="kpi-value">{len(rules)}</div>
      </div>
      <div class="card">
        <div class="muted">Evaluations Recorded</div>
        <div class="kpi-value">{len(evaluations)}</div>
      </div>
      <div class="card">
        <div class="muted">Compliant PRs</div>
        <div class="kpi-value">{compliant_count}</div>
      </div>
      <div class="card">
        <div class="muted">Blocked PRs</div>
        <div class="kpi-value {'warn' if blocked_count else ''}">{blocked_count}</div>
      </div>
    </section>

    <section class="card">
      <h2>Mandatory Execution Rules Registry (Rules 1–10)</h2>
      <table>
        <thead>
          <tr><th>#</th><th>Rule ID</th><th>Title</th><th>Category</th><th>Requirement</th></tr>
        </thead>
        <tbody>{rule_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Recorded PR Compliance Evaluations</h2>
      <table>
        <thead>
          <tr><th>Evaluation ID</th><th>PR</th><th>Branch</th><th>Score</th><th>Status</th><th>Readiness</th></tr>
        </thead>
        <tbody>{eval_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=html)
