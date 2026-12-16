"""UI view for PR 1.21 — 9.3 Backup, restore, and disaster recovery (/ui/backup-dr)."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.backup_dr import backup_dr_service

router = APIRouter(tags=["backup-dr-ui"])


@router.get("/ui/backup-dr", response_class=HTMLResponse)
def backup_dr_ui() -> HTMLResponse:
    summary = backup_dr_service.get_monitoring_summary()
    policy = backup_dr_service.get_policy()
    backups = list(backup_dr_service.backups.values())
    drills = backup_dr_service.drills

    alert_count = len(summary["alerts"])
    alert_badge_class = "badge-warn" if alert_count > 0 else "badge-ok"
    alert_label = f"{alert_count} Active Alert(s)" if alert_count > 0 else "All Backups Healthy"

    backup_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(b.backup_id)}</code></td>"
        f"<td>{html.escape(b.source_environment)}</td>"
        f"<td>{html.escape(b.encryption_algorithm)}</td>"
        f"<td><code>{html.escape(b.credential_scope)}</code></td>"
        f"<td>{b.retention_days}d / {'Versioned' if b.versioning_enabled else 'Unversioned'}</td>"
        f"<td><span class='badge {'badge-ok' if b.integrity_valid else 'badge-warn'}'>"
        f"{'Verified' if b.integrity_valid else html.escape(b.status.upper())}</span></td>"
        f"</tr>"
        for b in backups
    )

    drill_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(d.drill_id)}</code></td>"
        f"<td><code>{html.escape(d.backup_id)}</code></td>"
        f"<td>{html.escape(d.source_environment)} &rarr; {html.escape(d.target_environment)}</td>"
        f"<td>{d.elapsed_seconds:.1f}s / {d.rto_target_seconds}s</td>"
        f"<td><span class='badge {'badge-ok' if d.overall_passed else 'badge-warn'}'>"
        f"{'PASSED' if d.overall_passed else 'FAILED'}</span></td>"
        f"</tr>"
        for d in drills
    ) or "<tr><td colspan='5'>No restore drills recorded yet. Trigger via <code>POST /api/v1/backup-dr/restore-drills</code>.</td></tr>"

    escalation_items = "".join(
        f"<li>{html.escape(contact)}</li>" for contact in policy.escalation_contacts
    )

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Backup, Restore &amp; Disaster Recovery</title>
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
      color: var(--accent);
    }}
    .kpi-label {{
      font-size: 0.85rem;
      color: var(--muted);
    }}
    .kpi-value {{
      font-size: 1.5rem;
      font-weight: 700;
      margin-top: 0.25rem;
    }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.55rem;
      border-radius: 6px;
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
      font-size: 0.92rem;
    }}
    th, td {{
      text-align: left;
      padding: 0.6rem 0.5rem;
      border-bottom: 1px solid var(--border);
    }}
    th {{
      color: var(--muted);
      font-weight: 600;
    }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear &mdash; PR 1.21 &middot; 9.3 Backup, Restore &amp; Disaster Recovery</h1>
    <span class="badge {alert_badge_class}">{html.escape(alert_label)}</span>
  </header>
  <main>
    <div class="banner-warn" role="status">
      <strong>Environment Isolation Policy:</strong> Real production backups are encrypted at rest and must
      <strong>never</strong> be copied or restored into <code>demo</code> or <code>development</code> environments.
      Restore drills run exclusively in <code>isolated_restore_drill</code>.
    </div>

    <section class="kpi-grid" aria-label="Backup and DR Summary">
      <div class="card">
        <div class="kpi-label">Encrypted Backups</div>
        <div class="kpi-value">{summary['total_backups']}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Verified Integrity</div>
        <div class="kpi-value">{summary['verified_backups']}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Failed / Corrupted</div>
        <div class="kpi-value">{summary['failed_or_corrupted_backups']}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Restore Drills Passed</div>
        <div class="kpi-value">{summary['restore_drills_passed']} / {summary['restore_drills_total']}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Target RPO / RTO</div>
        <div class="kpi-value">{policy.rpo_minutes}m / {policy.rto_minutes}m</div>
      </div>
    </section>

    <section class="card">
      <h2>Disaster Recovery Policy &amp; Ownership</h2>
      <p><strong>Restore Owner:</strong> {html.escape(policy.restore_owner)}</p>
      <p><strong>Schedule:</strong> {html.escape(policy.backup_schedule)}</p>
      <p><strong>Retention &amp; Versioning:</strong> {policy.retention_days} days &middot; Versioning {'Enabled' if policy.versioning_enabled else 'Disabled'} &middot; {html.escape(policy.encryption_algorithm)}</p>
      <p><strong>Escalation Contacts:</strong></p>
      <ul>{escalation_items}</ul>
    </section>

    <section class="card">
      <h2>Encrypted Backup Snapshots</h2>
      <table>
        <thead>
          <tr>
            <th>Backup ID</th>
            <th>Environment</th>
            <th>Encryption</th>
            <th>Credential Scope</th>
            <th>Retention / Versioning</th>
            <th>Integrity</th>
          </tr>
        </thead>
        <tbody>{backup_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Isolated Restore Drills</h2>
      <table>
        <thead>
          <tr>
            <th>Drill ID</th>
            <th>Backup ID</th>
            <th>Source &rarr; Target</th>
            <th>Elapsed / RTO</th>
            <th>Result</th>
          </tr>
        </thead>
        <tbody>{drill_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=page)
