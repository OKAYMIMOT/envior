"""Civic pantry HTML UI for Communications and Consent (PR 1.12 / Roadmap 6.9)."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.communications import CommRole, ConsentStatus, DeliveryStatus, communications_service

router = APIRouter(tags=["ui"])


@router.get("/ui/communications", response_class=HTMLResponse)
def communications_ui() -> HTMLResponse:
    """Render the Communications & Consent operational dashboard."""
    metrics = communications_service.summary_metrics()
    consents = communications_service.list_consents()
    templates = communications_service.list_templates()
    messages = communications_service.list_messages(viewer_role=CommRole.VIEWER)

    consent_rows = "".join(
        f"<tr>"
        f"<td><code>{escape(c.recipient_id)}</code></td>"
        f"<td>{escape(c.channel.value.upper())}</td>"
        f"<td>{escape(c.purpose.value)}</td>"
        f"<td><span class='badge {'badge-ok' if c.status == ConsentStatus.GRANTED else 'badge-warn'}'>{escape(c.status.value)}</span></td>"
        f"<td>{escape(c.source)}</td>"
        f"<td>{escape(c.recorded_by)}</td>"
        f"</tr>"
        for c in consents
    ) or "<tr><td colspan='6' class='muted'>No consent records yet.</td></tr>"

    template_rows = "".join(
        f"<tr>"
        f"<td><code>{escape(t.template_id)}</code></td>"
        f"<td>{escape(t.name)}</td>"
        f"<td>{escape(t.channel.value.upper())}</td>"
        f"<td>{escape(t.purpose.value)}</td>"
        f"<td><span class='badge {'badge-ok' if t.approved else 'badge-warn'}'>{'approved' if t.approved else 'pending_approval'}</span></td>"
        f"</tr>"
        for t in templates
    ) or "<tr><td colspan='5' class='muted'>No message templates yet.</td></tr>"

    message_rows = "".join(
        f"<tr>"
        f"<td><code>{escape(m.message_id)}</code></td>"
        f"<td><code>{escape(m.recipient_id)}</code></td>"
        f"<td>{escape(m.destination)}</td>"
        f"<td>{escape(m.channel.value.upper())}</td>"
        f"<td>{escape(m.environment.value)}</td>"
        f"<td><span class='badge {'badge-ok' if m.status == DeliveryStatus.SENT else 'badge-warn'}'>{escape(m.status.value)}</span></td>"
        f"<td>{m.attempt_count}/{m.max_retries}</td>"
        f"<td>{escape(m.last_error or '—')}</td>"
        f"</tr>"
        for m in messages
    ) or "<tr><td colspan='8' class='muted'>No outbound messages queued.</td></tr>"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Communications &amp; Consent (PR 1.12)</title>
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
      opacity: 0.9;
      font-size: 0.9rem;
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
    .card h2 {{
      margin: 0 0 0.75rem;
      font-size: 1.1rem;
    }}
    .kpi-label {{
      color: var(--muted);
      font-size: 0.85rem;
    }}
    .kpi-value {{
      font-size: 1.6rem;
      font-weight: 700;
      color: var(--accent);
    }}
    .kpi-value.warn {{
      color: var(--warn);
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
      font-size: 0.92rem;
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
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.5rem;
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
    .muted {{
      color: var(--muted);
    }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <p>PR 1.12 &middot; 6.9 Communications, Consent &amp; Delivery Governance</p>
  </header>
  <main>
    <div class="callout">
      <strong>Consent &amp; Human Authorization Policy:</strong>
      Outbound messages require active channel/purpose consent, an approved template, and explicit human staff authorization.
      Opt-outs are enforced on every draft, authorization, send, and retry path.
    </div>

    <section class="kpi-grid" aria-label="Communications Summary">
      <div class="card">
        <div class="kpi-label">Active Consents</div>
        <div class="kpi-value">{metrics["active_consents"]}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Revocations / Opt-Outs</div>
        <div class="kpi-value warn">{metrics["revoked_consents"] + metrics["channel_opt_outs"]}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Approved Templates</div>
        <div class="kpi-value">{metrics["approved_templates"]}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Pending Authorization</div>
        <div class="kpi-value">{metrics["pending_authorization"]}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Failed / Bounced</div>
        <div class="kpi-value warn">{metrics["failed_or_bounced"]}</div>
      </div>
    </section>

    <section class="card">
      <h2>Consent Register</h2>
      <table>
        <thead>
          <tr><th>Recipient</th><th>Channel</th><th>Purpose</th><th>Status</th><th>Source</th><th>Recorded By</th></tr>
        </thead>
        <tbody>{consent_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Message Templates</h2>
      <table>
        <thead>
          <tr><th>ID</th><th>Name</th><th>Channel</th><th>Purpose</th><th>Approval</th></tr>
        </thead>
        <tbody>{template_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Outbound Delivery &amp; Exception Queue (Privacy-Masked)</h2>
      <table>
        <thead>
          <tr><th>Message ID</th><th>Recipient</th><th>Destination</th><th>Channel</th><th>Env</th><th>Status</th><th>Attempts</th><th>Error</th></tr>
        </thead>
        <tbody>{message_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>
"""
    return HTMLResponse(content=html)
