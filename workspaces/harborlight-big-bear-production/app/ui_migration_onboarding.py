"""HTML UI view for PR 1.23 — 9.5 Migration and onboarding."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.migration_onboarding import migration_onboarding_service

router = APIRouter(tags=["migration-onboarding-ui"])


@router.get("/ui/migration-onboarding", response_class=HTMLResponse)
def migration_onboarding_ui() -> HTMLResponse:
    summary = migration_onboarding_service.get_summary()
    mappings = list(migration_onboarding_service.mappings.values())
    batches = list(migration_onboarding_service.batches.values())
    accounts = list(migration_onboarding_service.accounts.values())
    handover_items = list(migration_onboarding_service.handover_items.values())

    mapping_rows = "".join(
        f"<tr><td><code>{html.escape(m.mapping_id)}</code></td>"
        f"<td>{html.escape(m.name)}</td>"
        f"<td>{html.escape(m.source_system)}</td>"
        f"<td>{len(m.entries)}</td>"
        f"<td>{html.escape(m.created_by)}</td></tr>"
        for m in mappings
    ) or "<tr><td colspan='5' class='muted'>No field mappings registered yet.</td></tr>"

    batch_rows = "".join(
        f"<tr><td><code>{html.escape(b.batch_id)}</code></td>"
        f"<td>{html.escape(b.source_name)}</td>"
        f"<td><span class='badge'>{html.escape(b.status)}</span></td>"
        f"<td>{len(b.original_records)}</td>"
        f"<td>{sum(1 for r in b.cleaned_records if r.status == 'valid')}</td>"
        f"<td>{sum(1 for r in b.cleaned_records if r.status == 'duplicate')}</td>"
        f"<td>{html.escape(b.approved_by or 'Pending')}</td></tr>"
        for b in batches
    ) or "<tr><td colspan='7' class='muted'>No migration batches staged yet.</td></tr>"

    account_rows = "".join(
        f"<tr><td><code>{html.escape(a.user_id)}</code></td>"
        f"<td>{html.escape(a.display_name)}</td>"
        f"<td>{html.escape(a.role)}</td>"
        f"<td><span class='badge'>{html.escape(a.status)}</span></td>"
        f"<td>{'Yes' if a.mfa_enrolled else 'No'}</td>"
        f"<td>{'Complete' if a.training_completed else 'Pending'}</td></tr>"
        for a in accounts
    ) or "<tr><td colspan='6' class='muted'>No staff accounts provisioned yet.</td></tr>"

    handover_rows = "".join(
        f"<tr><td><code>{html.escape(h.item_id)}</code></td>"
        f"<td>{html.escape(h.title)}</td>"
        f"<td>{html.escape(h.category)}</td>"
        f"<td><span class='badge {'ok' if h.completed else 'warn'}'>"
        f"{'Complete' if h.completed else 'Pending'}</span></td>"
        f"<td>{html.escape(h.completed_by or '—')}</td></tr>"
        for h in handover_items
    )

    content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Migration &amp; Onboarding (PR 1.23)</title>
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
    .callout {{
      background: var(--accent-soft);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.75rem 1rem;
      font-size: 0.95rem;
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
    .card h2 {{
      margin: 0 0 0.75rem;
      font-size: 1.1rem;
    }}
    .kpi-value {{
      font-size: 1.5rem;
      font-weight: 700;
      color: var(--accent);
    }}
    .muted {{
      color: var(--muted);
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.92rem;
    }}
    th, td {{
      text-align: left;
      padding: 0.5rem 0.6rem;
      border-bottom: 1px solid var(--border);
    }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.5rem;
      border-radius: 6px;
      background: var(--accent-soft);
      color: var(--accent);
      font-weight: 600;
      font-size: 0.82rem;
    }}
    .badge.warn {{
      background: var(--warn-soft);
      color: var(--warn);
    }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry · PR 1.23 · 9.5 Migration &amp; Onboarding</h1>
  </header>
  <main>
    <div class="callout">
      <strong>Data Minimization &amp; Preservation Policy:</strong>
      Import only necessary historical personal information. Prohibited excess PII columns are blocked from mapping.
      Original source records and SHA-256 checksums are preserved immutably for rollback and export.
    </div>

    <section class="kpi-grid" aria-label="Migration and onboarding summary">
      <div class="card">
        <div class="muted">Field Mappings</div>
        <div class="kpi-value">{summary['mappings_count']}</div>
      </div>
      <div class="card">
        <div class="muted">Migration Batches</div>
        <div class="kpi-value">{summary['batches_count']}</div>
      </div>
      <div class="card">
        <div class="muted">Active Staff Accounts</div>
        <div class="kpi-value">{summary['accounts_active']} / {summary['accounts_total']}</div>
      </div>
      <div class="card">
        <div class="muted">Admin Handover</div>
        <div class="kpi-value">{summary['handover_completed']} / {summary['handover_total']}</div>
      </div>
    </section>

    <section class="card">
      <h2>Field Mappings &amp; PII Guardrails</h2>
      <table>
        <thead>
          <tr><th>ID</th><th>Name</th><th>Source System</th><th>Entries</th><th>Created By</th></tr>
        </thead>
        <tbody>{mapping_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Migration Batches (Sample Test, Approval &amp; Rollback)</h2>
      <table>
        <thead>
          <tr><th>Batch ID</th><th>Source</th><th>Status</th><th>Total</th><th>Valid</th><th>Duplicates</th><th>Approved By</th></tr>
        </thead>
        <tbody>{batch_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Staff Accounts, Roles, Training &amp; Offboarding</h2>
      <table>
        <thead>
          <tr><th>User ID</th><th>Name</th><th>Role</th><th>Status</th><th>MFA</th><th>Training</th></tr>
        </thead>
        <tbody>{account_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Admin Handover Checklist</h2>
      <table>
        <thead>
          <tr><th>Item ID</th><th>Requirement</th><th>Category</th><th>Status</th><th>Signed Off By</th></tr>
        </thead>
        <tbody>{handover_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>
"""
    return HTMLResponse(content=content)
