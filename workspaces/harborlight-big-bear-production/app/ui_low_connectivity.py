"""Civic pantry UI for Low-Connectivity Behavior & Safe Retries (PR 1.17 — 8.2)."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.low_connectivity import SubmissionState, low_connectivity_service

router = APIRouter(tags=["low-connectivity-ui"])


@router.get("/ui/connectivity", response_class=HTMLResponse)
def connectivity_ui() -> HTMLResponse:
    probe = low_connectivity_service.connectivity_probe()
    policy = low_connectivity_service.get_policy()
    submissions = low_connectivity_service.list_submissions()
    drafts = low_connectivity_service.list_drafts()
    counts = probe["counts"]

    submission_rows = ""
    for item in submissions:
        badge_class = (
            "badge-saved"
            if item.state == SubmissionState.SAVED
            else "badge-warn"
        )
        committed_label = "Yes (Server Committed)" if item.server_committed else "No"
        submission_rows += (
            "<tr>"
            f"<td><code>{html.escape(item.idempotency_key)}</code></td>"
            f"<td>{html.escape(item.operation_type)}</td>"
            f"<td><span class='badge {badge_class}'>{html.escape(item.state.value.upper())}</span></td>"
            f"<td>{committed_label}</td>"
            f"<td>{item.attempt_count}</td>"
            f"<td>{html.escape(item.error_message or '—')}</td>"
            "</tr>"
        )
    if not submission_rows:
        submission_rows = "<tr><td colspan='6' class='muted'>No submissions recorded yet.</td></tr>"

    draft_rows = ""
    for draft in drafts:
        stripped = ", ".join(draft.stripped_sensitive_fields) if draft.stripped_sensitive_fields else "None"
        draft_rows += (
            "<tr>"
            f"<td><code>{html.escape(draft.draft_id)}</code></td>"
            f"<td>{html.escape(draft.form_type)}</td>"
            f"<td>{html.escape(draft.actor_id)}</td>"
            f"<td>{len(draft.safe_fields)} safe fields</td>"
            f"<td>{html.escape(stripped)}</td>"
            "</tr>"
        )
    if not draft_rows:
        draft_rows = "<tr><td colspan='5' class='muted'>No active safe drafts.</td></tr>"

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Low-Connectivity &amp; Safe Retries</title>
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
    main {{
      max-width: 1120px;
      margin: 1.25rem auto;
      padding: 0 1rem 2rem;
      display: grid;
      gap: 1.25rem;
    }}
    .banner-warn {{
      background: var(--warn-soft);
      border: 1px solid var(--warn);
      color: var(--warn);
      border-radius: 6px;
      padding: 0.85rem 1rem;
      font-size: 0.95rem;
    }}
    .kpi-grid {{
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
    .card h2 {{
      margin: 0 0 0.75rem;
      font-size: 1.1rem;
    }}
    .kpi-label {{
      color: var(--muted);
      font-size: 0.85rem;
    }}
    .kpi-value {{
      font-size: 1.4rem;
      font-weight: 700;
      color: var(--accent);
    }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.5rem;
      border-radius: 6px;
      font-size: 0.8rem;
      font-weight: 600;
    }}
    .badge-saved {{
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
      font-size: 0.92rem;
    }}
    th, td {{
      text-align: left;
      padding: 0.55rem 0.6rem;
      border-bottom: 1px solid var(--border);
    }}
    th {{
      color: var(--muted);
      font-weight: 600;
    }}
    .muted {{
      color: var(--muted);
    }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <span>PR 1.17 &middot; 8.2 Low-Connectivity Behavior &amp; Safe Retries</span>
  </header>
  <main>
    <div class="banner-warn" role="status">
      <strong>Server-Authoritative Policy:</strong>
      Inventory-changing operations remain strictly server-authoritative.
      Offline mutation queues are disabled (<code>offline_mutation_queue_allowed={str(policy.offline_mutation_queue_allowed).lower()}</code>).
      Submissions show <strong>SAVED</strong> only after server commit; failed or timed-out requests can be retried safely with the same idempotency key.
    </div>

    <section class="kpi-grid" aria-label="Connectivity Summary">
      <div class="card">
        <div class="kpi-label">Connectivity Status</div>
        <div class="kpi-value">Online &middot; Authoritative</div>
      </div>
      <div class="card">
        <div class="kpi-label">Saved (Server Committed)</div>
        <div class="kpi-value">{counts["saved_submissions"]}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Pending / Failed Retries</div>
        <div class="kpi-value">{counts["pending_submissions"] + counts["failed_submissions"]}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Active Safe Drafts</div>
        <div class="kpi-value">{counts["active_safe_drafts"]}</div>
      </div>
    </section>

    <section class="card">
      <h2>Idempotent Submissions (Pending / Saved / Failed)</h2>
      <table>
        <thead>
          <tr>
            <th>Idempotency Key</th>
            <th>Operation</th>
            <th>State</th>
            <th>Server Committed</th>
            <th>Attempts</th>
            <th>Error / Retry Guidance</th>
          </tr>
        </thead>
        <tbody>
          {submission_rows}
        </tbody>
      </table>
    </section>

    <section class="card">
      <h2>Safe Local Drafts (Sensitive Fields Stripped)</h2>
      <table>
        <thead>
          <tr>
            <th>Draft ID</th>
            <th>Form Type</th>
            <th>Actor</th>
            <th>Preserved</th>
            <th>Stripped Sensitive Fields</th>
          </tr>
        </thead>
        <tbody>
          {draft_rows}
        </tbody>
      </table>
    </section>
  </main>
</body>
</html>
"""
    return HTMLResponse(content=page)
