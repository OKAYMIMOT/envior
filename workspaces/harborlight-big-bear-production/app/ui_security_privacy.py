"""Civic-pantry HTML UI view for Security & Privacy Approval (PR 1.20 — 9.2)."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.security_privacy import FlowReviewStatus, security_privacy_service

router = APIRouter(tags=["security-privacy-ui"])


@router.get("/ui/security-privacy", response_class=HTMLResponse)
def security_privacy_ui() -> HTMLResponse:
    readiness = security_privacy_service.evaluate_live_data_readiness()
    flows = security_privacy_service.get_data_flows()
    roles = security_privacy_service.get_access_matrix()
    encryption = security_privacy_service.get_encryption_posture()
    threats = security_privacy_service.get_threat_model()
    notice = security_privacy_service.get_privacy_notice()
    approvals = security_privacy_service.get_approvals()

    gate_class = "banner-ok" if readiness["live_records_permitted"] else "banner-warn"
    gate_label = (
        "APPROVED FOR LIVE RECORDS"
        if readiness["live_records_permitted"]
        else f"LIVE RECORDS BLOCKED ({readiness['blocker_count']} blocker(s))"
    )
    blockers_html = "".join(
        f"<li>{html.escape(b)}</li>" for b in readiness["blockers"]
    ) or "<li>All security, privacy, and organizational approval gates satisfied.</li>"

    flow_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(f.flow_id)}</code></td>"
        f"<td>{html.escape(f.category)}</td>"
        f"<td>{html.escape(f.vendor)}</td>"
        f"<td>{'External' if f.external_transfer else 'Internal'}</td>"
        f"<td><span class='badge {'badge-ok' if f.review_status == FlowReviewStatus.APPROVED else 'badge-warn'}'>"
        f"{html.escape(f.review_status.value)}</span></td>"
        f"<td>{'Yes' if f.dpa_in_place else 'Pending'}</td>"
        f"</tr>"
        for f in flows
    )

    role_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(r.role)}</code></td>"
        f"<td>{'Yes' if r.privileged else 'No'}</td>"
        f"<td><span class='badge {'badge-ok' if r.mfa_required else 'badge-muted'}'>"
        f"{'Required' if r.mfa_required else 'Optional'}</span></td>"
        f"<td>{r.max_session_minutes} min</td>"
        f"<td>{html.escape(r.pii_access_level)}</td>"
        f"</tr>"
        for r in roles
    )

    enc_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(e.component)}</code></td>"
        f"<td>{html.escape(e.in_transit_protocol)}</td>"
        f"<td>{html.escape(e.at_rest_algorithm)}</td>"
        f"<td><span class='badge badge-ok'>{'Verified' if e.verified else 'Unverified'}</span></td>"
        f"</tr>"
        for e in encryption
    )

    threat_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(t.threat_id)}</code></td>"
        f"<td>{html.escape(t.category)}</td>"
        f"<td>{html.escape(t.title)}</td>"
        f"<td>{html.escape(t.severity.upper())}</td>"
        f"<td>{html.escape(t.mitigation)}</td>"
        f"</tr>"
        for t in threats
    )

    approval_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(a.approval_type.value)}</code></td>"
        f"<td>{html.escape(a.approver_name)} ({html.escape(a.approver_role)})</td>"
        f"<td>{html.escape(a.organization)}</td>"
        f"<td><span class='badge {'badge-ok' if a.approved else 'badge-warn'}'>"
        f"{'Approved' if a.approved else 'Rejected'}</span></td>"
        f"</tr>"
        for a in approvals
    ) or "<tr><td colspan='4'>No written approvals recorded yet.</td></tr>"

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Security &amp; Privacy Approval (PR 1.20)</title>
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
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    header p {{ margin: 0.25rem 0 0; opacity: 0.9; font-size: 0.9rem; }}
    main {{ max-width: 1120px; margin: 1.25rem auto; padding: 0 1rem 2rem; display: grid; gap: 1.25rem; }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.25rem;
    }}
    .card h2 {{ margin: 0 0 0.75rem; font-size: 1.1rem; }}
    .banner-ok {{ background: var(--accent-soft); border: 1px solid var(--accent); border-radius: 6px; padding: 0.75rem 1rem; }}
    .banner-warn {{ background: var(--warn-soft); border: 1px solid var(--warn); border-radius: 6px; padding: 0.75rem 1rem; color: var(--warn); }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 0.75rem; }}
    .kpi {{ background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 0.75rem; }}
    .kpi-val {{ font-size: 1.35rem; font-weight: 700; color: var(--accent); }}
    .kpi-lbl {{ font-size: 0.85rem; color: var(--muted); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; }}
    th, td {{ text-align: left; padding: 0.5rem; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; }}
    .badge {{ display: inline-block; padding: 0.15rem 0.5rem; border-radius: 6px; font-size: 0.8rem; font-weight: 600; }}
    .badge-ok {{ background: var(--accent-soft); color: var(--accent); }}
    .badge-warn {{ background: var(--warn-soft); color: var(--warn); }}
    .badge-muted {{ background: var(--bg); color: var(--muted); }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <p>PR 1.20 · 9.2 Security &amp; Privacy Approval Governance</p>
  </header>
  <main>
    <section class="card">
      <div class="{gate_class}">
        <strong>{html.escape(gate_label)}</strong>
        <ul>{blockers_html}</ul>
      </div>
      <div class="kpi-grid" style="margin-top: 1rem;">
        <div class="kpi"><div class="kpi-val">{readiness['approved_data_flows']}/{readiness['total_data_flows']}</div><div class="kpi-lbl">Approved Data Flows</div></div>
        <div class="kpi"><div class="kpi-val">{readiness['verified_threats']}/{readiness['total_threats']}</div><div class="kpi-lbl">Verified Threats</div></div>
        <div class="kpi"><div class="kpi-val">{'Yes' if readiness['independent_review_approved'] else 'Pending'}</div><div class="kpi-lbl">Independent Review</div></div>
        <div class="kpi"><div class="kpi-val">{'Yes' if readiness['organizational_approval_recorded'] else 'Pending'}</div><div class="kpi-lbl">Org Approval</div></div>
      </div>
    </section>

    <section class="card">
      <h2>Data Flows &amp; Vendor/Subprocessor Review</h2>
      <table>
        <thead><tr><th>Flow ID</th><th>Category</th><th>Vendor</th><th>Boundary</th><th>Status</th><th>DPA</th></tr></thead>
        <tbody>{flow_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Least-Privilege Roles, MFA &amp; Session Limits</h2>
      <table>
        <thead><tr><th>Role</th><th>Privileged</th><th>MFA</th><th>Max Session</th><th>PII Access</th></tr></thead>
        <tbody>{role_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Encryption in Transit &amp; At Rest</h2>
      <table>
        <thead><tr><th>Component</th><th>In Transit</th><th>At Rest</th><th>Status</th></tr></thead>
        <tbody>{enc_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Threat Model Register</h2>
      <table>
        <thead><tr><th>ID</th><th>STRIDE</th><th>Threat</th><th>Severity</th><th>Mitigation</th></tr></thead>
        <tbody>{threat_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Privacy Notice ({html.escape(notice.version)}) &amp; Written Approvals</h2>
      <p>{html.escape(notice.summary)}</p>
      <table>
        <thead><tr><th>Approval Type</th><th>Approver</th><th>Organization</th><th>Status</th></tr></thead>
        <tbody>{approval_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=page)
