"""UI route for PR 1.22 — 9.4 Monitoring, Alerts & Incident Response."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.monitoring import AlertState, DependencyStatus, IncidentState, monitoring_service

router = APIRouter(tags=["monitoring-ui"])


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


@router.get("/ui/monitoring", response_class=HTMLResponse)
def monitoring_ui() -> HTMLResponse:
    live = monitoring_service.liveness()
    is_ready, ready_payload = monitoring_service.readiness()
    deps = ready_payload["dependencies"]
    alerts = monitoring_service.list_alerts()
    open_alerts = [a for a in alerts if a["state"] != AlertState.RESOLVED.value]
    runbooks = monitoring_service.list_runbooks()
    incidents = monitoring_service.list_incidents()
    active_incidents = [i for i in incidents if i["state"] != IncidentState.RESOLVED.value]
    logs = monitoring_service.list_logs(limit=20)
    ownership = monitoring_service.get_ownership()

    healthy_count = sum(1 for d in deps if d["status"] == DependencyStatus.HEALTHY.value)
    readiness_badge_class = "badge-ok" if is_ready else "badge-warn"
    readiness_label = "Ready (All Critical Healthy)" if is_ready else "Not Ready (Critical Failure)"

    dep_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(d['name'])}</code></td>"
        f"<td>{'Yes' if d['critical'] else 'No'}</td>"
        f"<td><span class='badge {'badge-ok' if d['status'] == 'healthy' else 'badge-warn'}'>{_esc(d['status'].upper())}</span></td>"
        f"<td>{_esc(d['latency_ms'])} ms</td>"
        f"<td>{_esc(d['detail'])}</td>"
        "</tr>"
        for d in deps
    )

    alert_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(a['alert_id'])}</code></td>"
        f"<td><code>{_esc(a['category'])}</code></td>"
        f"<td><span class='badge {'badge-warn' if a['severity'] in ('critical', 'warning') else 'badge-ok'}'>{_esc(a['severity'].upper())}</span></td>"
        f"<td>{_esc(a['title'])}</td>"
        f"<td>{_esc(a['state'].upper())}</td>"
        f"<td><code>{_esc(a['correlation_id'])}</code></td>"
        "</tr>"
        for a in alerts
    ) or "<tr><td colspan='6' class='muted'>No alerts recorded.</td></tr>"

    runbook_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(rb['runbook_id'])}</code></td>"
        f"<td><strong>{_esc(rb['title'])}</strong><div class='muted'>{_esc(rb['summary'])}</div></td>"
        f"<td>{_esc(rb['owner_role'])}</td>"
        f"<td>{_esc(rb['escalation_trigger'])}</td>"
        "</tr>"
        for rb in runbooks
    )

    incident_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(inc['incident_id'])}</code></td>"
        f"<td>{_esc(inc['title'])}</td>"
        f"<td><span class='badge {'badge-ok' if inc['state'] == 'resolved' else 'badge-warn'}'>{_esc(inc['state'].upper())}</span></td>"
        f"<td>{_esc(inc['commander'])}</td>"
        f"<td><code>{_esc(inc['runbook_id'])}</code></td>"
        f"<td>{'Yes' if inc['credentials_rotated'] else 'No'} / {'Yes' if inc['breach_escalated'] else 'No'}</td>"
        "</tr>"
        for inc in incidents
    ) or "<tr><td colspan='6' class='muted'>No active or historical incidents.</td></tr>"

    log_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(e['timestamp'])}</code></td>"
        f"<td><strong>{_esc(e['level'])}</strong></td>"
        f"<td><code>{_esc(e['event'])}</code></td>"
        f"<td><code>{_esc(e['correlation_id'])}</code></td>"
        f"<td>{_esc(e['message'])}</td>"
        "</tr>"
        for e in reversed(logs)
    ) or "<tr><td colspan='5' class='muted'>No structured logs recorded yet.</td></tr>"

    support_steps = "".join(f"<li>{_esc(step)}</li>" for step in ownership["support_process_steps"])
    sla_items = "".join(
        f"<li><strong>{_esc(k)}</strong>: {_esc(v)}</li>"
        for k, v in ownership["sla_targets"].items()
    )

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Monitoring &amp; Incident Response</title>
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
    * {{ box-sizing: border-box; }}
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
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    .container {{ max-width: 1180px; margin: 1.25rem auto; padding: 0 1rem 2rem; }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 1rem;
      margin-bottom: 1.25rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.25rem;
      margin-bottom: 1.25rem;
    }}
    .kpi-value {{ font-size: 1.5rem; font-weight: 700; color: var(--accent); }}
    .kpi-value.warn {{ color: var(--warn); }}
    .muted {{ color: var(--muted); font-size: 0.9rem; }}
    h2 {{ margin: 0 0 0.75rem; font-size: 1.1rem; }}
    .callout {{
      background: var(--accent-soft);
      border-left: 4px solid var(--accent);
      border-radius: 6px;
      padding: 0.75rem 1rem;
      margin-bottom: 1.25rem;
    }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.55rem;
      border-radius: 6px;
      font-size: 0.8rem;
      font-weight: 600;
    }}
    .badge-ok {{ background: var(--accent-soft); color: var(--accent); }}
    .badge-warn {{ background: var(--warn-soft); color: var(--warn); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{
      text-align: left;
      padding: 0.55rem 0.6rem;
      border-bottom: 1px solid var(--border);
      vertical-align: top;
    }}
    th {{ color: var(--muted); font-weight: 600; }}
    .two-col {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 1.25rem;
    }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight Big Bear Food Pantry</h1>
      <div>PR 1.22 · 9.4 Monitoring, Alerts &amp; Incident Response</div>
    </div>
    <span class="badge {readiness_badge_class}">{_esc(readiness_label)}</span>
  </header>

  <main class="container">
    <div class="callout">
      <strong>Redaction &amp; Safe Error Policy:</strong> All structured logs and error reports strip PII and credentials
      before persistence and attach a traceable <code>X-Correlation-ID</code>.
    </div>

    <section class="kpi-grid" aria-label="Monitoring summary">
      <div class="card">
        <div class="muted">Liveness</div>
        <div class="kpi-value">{_esc(live['status'].upper())}</div>
        <div class="muted">Uptime {_esc(live['uptime_seconds'])}s</div>
      </div>
      <div class="card">
        <div class="muted">Healthy Dependencies</div>
        <div class="kpi-value">{healthy_count} / {len(deps)}</div>
        <div class="muted">Critical &amp; supporting</div>
      </div>
      <div class="card">
        <div class="muted">Open Alerts</div>
        <div class="kpi-value {'warn' if open_alerts else ''}">{len(open_alerts)}</div>
        <div class="muted">Across 5 alert categories</div>
      </div>
      <div class="card">
        <div class="muted">Active Incidents</div>
        <div class="kpi-value {'warn' if active_incidents else ''}">{len(active_incidents)}</div>
        <div class="muted">{len(runbooks)} runbooks ready</div>
      </div>
      <div class="card">
        <div class="muted">Redacted Logs</div>
        <div class="kpi-value">{len(logs)}</div>
        <div class="muted">Recent correlation-tagged</div>
      </div>
    </section>

    <section class="card">
      <h2>Operational Owner &amp; Support Process</h2>
      <div class="two-col">
        <div>
          <p><strong>Primary Owner:</strong> {_esc(ownership['primary_owner_name'])} ({_esc(ownership['primary_owner_role'])})</p>
          <p><strong>Backup Owner:</strong> {_esc(ownership['backup_owner_name'])} ({_esc(ownership['backup_owner_role'])})</p>
          <p><strong>Security Escalation:</strong> <code>{_esc(ownership['security_escalation_contact'])}</code></p>
          <p><strong>Support Channel:</strong> {_esc(ownership['support_channel'])}</p>
          <p><strong>Support Hours:</strong> {_esc(ownership['support_hours'])}</p>
        </div>
        <div>
          <strong>SLA Response Targets</strong>
          <ul>{sla_items}</ul>
          <strong>Support Intake Steps</strong>
          <ol>{support_steps}</ol>
        </div>
      </div>
    </section>

    <section class="card">
      <h2>Dependency Health</h2>
      <table>
        <thead><tr><th>Dependency</th><th>Critical</th><th>Status</th><th>Latency</th><th>Detail</th></tr></thead>
        <tbody>{dep_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Operational Alerts</h2>
      <table>
        <thead><tr><th>ID</th><th>Category</th><th>Severity</th><th>Title</th><th>State</th><th>Correlation ID</th></tr></thead>
        <tbody>{alert_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Incident Runbooks</h2>
      <table>
        <thead><tr><th>Runbook ID</th><th>Title &amp; Summary</th><th>Owner Role</th><th>Escalation Trigger</th></tr></thead>
        <tbody>{runbook_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Active &amp; Recent Incidents</h2>
      <table>
        <thead><tr><th>Incident ID</th><th>Title</th><th>State</th><th>Commander</th><th>Runbook</th><th>Creds Rotated / Breach Escalated</th></tr></thead>
        <tbody>{incident_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Recent Redacted Structured Logs</h2>
      <table>
        <thead><tr><th>Timestamp</th><th>Level</th><th>Event</th><th>Correlation ID</th><th>Message</th></tr></thead>
        <tbody>{log_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=page)
