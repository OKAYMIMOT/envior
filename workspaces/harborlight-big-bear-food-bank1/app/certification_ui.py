"""Server-rendered UI for PR QA-45 — Final Production Readiness Certification."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app import certification_service

certification_ui_router = APIRouter(tags=["Certification UI (QA-45)"])

_STATUS_COLORS = {
    "PASS": ("#dcfce7", "#166534"),
    "FAIL": ("#fee2e2", "#991b1b"),
    "BLOCKED": ("#ffedd5", "#9a3412"),
    "NOT VERIFIED": ("#fef9c3", "#854d0e"),
    "NOT APPLICABLE": ("#f1f5f9", "#475569"),
}


def _badge(status: str) -> str:
    bg, fg = _STATUS_COLORS.get(status, ("#f1f5f9", "#334155"))
    return (
        f'<span style="display:inline-block;padding:2px 8px;border-radius:999px;'
        f'font-size:12px;font-weight:700;background:{bg};color:{fg};">'
        f"{html.escape(status)}</span>"
    )


@certification_ui_router.get("/ui/certification", response_class=HTMLResponse)
def certification_dashboard() -> HTMLResponse:
    summary = certification_service.get_certification_summary()

    dim_cards = []
    for dim in (
        summary.technical_readiness,
        summary.operational_readiness,
        summary.organizational_authorization,
    ):
        dim_cards.append(
            f"""
            <article style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:16px;">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                <h2 style="margin:0;font-size:16px;color:#0f172a;">{html.escape(dim.label)}</h2>
                {_badge(dim.status)}
              </div>
              <p style="margin:0;font-size:13px;color:#475569;">
                PASS: <strong>{dim.pass_count}</strong> &middot;
                FAIL: <strong>{dim.fail_count}</strong> &middot;
                BLOCKED: <strong>{dim.blocked_count}</strong> &middot;
                NOT VERIFIED: <strong>{dim.not_verified_count}</strong> &middot;
                N/A: <strong>{dim.not_applicable_count}</strong>
              </p>
            </article>
            """
        )

    evidence_rows = []
    for item in summary.evidence_items:
        evidence_rows.append(
            f"""
            <tr>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;font-family:monospace;">{html.escape(item.evidence_id)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;font-weight:600;">{html.escape(item.title)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;">{html.escape(item.dimension)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;">{_badge(item.status)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;font-size:13px;color:#334155;">{html.escape(item.summary)}</td>
            </tr>
            """
        )

    risk_rows = []
    for risk in summary.outstanding_risks:
        risk_rows.append(
            f"""
            <tr>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;font-family:monospace;">{html.escape(risk.risk_id)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;font-weight:600;">{html.escape(risk.title)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;">{html.escape(risk.severity.upper())}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;">{html.escape(risk.status)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;font-size:13px;">{html.escape(risk.mitigation)}</td>
            </tr>
            """
        )

    approval_rows = []
    for apr in summary.external_approvals:
        approval_rows.append(
            f"""
            <tr>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;font-family:monospace;">{html.escape(apr.approval_id)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;font-weight:600;">{html.escape(apr.authority)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;">{html.escape(apr.approver_name)} ({html.escape(apr.approver_title)})</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;">{_badge(apr.status)}</td>
              <td style="padding:10px;border-bottom:1px solid #e2e8f0;font-size:13px;">{html.escape(apr.decision_notes)}</td>
            </tr>
            """
        )

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight — Final Production Readiness Certification (QA-45)</title>
</head>
<body style="margin:0;font-family:system-ui,-apple-system,sans-serif;background:#f8fafc;color:#0f172a;">
  <main style="max-width:1160px;margin:0 auto;padding:24px;">
    <header style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:16px;margin-bottom:24px;">
      <div>
        <p style="margin:0 0 4px;font-size:12px;font-weight:700;letter-spacing:0.06em;color:#b45309;text-transform:uppercase;">
          Harborlight &middot; Big Bear Food Bank &middot; PR QA-45
        </p>
        <h1 style="margin:0;font-size:26px;">Final Production Readiness Certification</h1>
        <p style="margin:6px 0 0;font-size:14px;color:#475569;">
          Candidate SHA: <code>{html.escape(summary.candidate_commit_sha)}</code> &middot;
          Environment: {html.escape(summary.deployment_environment)}
        </p>
      </div>
      <div style="text-align:right;">
        <div style="font-size:12px;color:#475569;margin-bottom:4px;">Final Recommendation</div>
        <div style="font-size:18px;font-weight:800;padding:8px 14px;border-radius:10px;background:#fef3c7;color:#92400e;display:inline-block;">
          {html.escape(summary.final_recommendation)}
        </div>
        <div style="margin-top:8px;">
          <a href="/api/v1/certification/report/markdown" style="font-size:13px;color:#0369a1;font-weight:600;">Download Markdown Report</a>
        </div>
      </div>
    </header>

    <section aria-label="Readiness Dimensions" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px;margin-bottom:24px;">
      {''.join(dim_cards)}
    </section>

    <section aria-label="Recommendation Rationale" style="background:#fffbeb;border:1px solid #fde68a;border-radius:12px;padding:16px;margin-bottom:24px;">
      <strong style="color:#92400e;">Recommendation Rationale:</strong>
      <span style="color:#78350f;">{html.escape(summary.recommendation_rationale)}</span>
    </section>

    <section aria-label="Consolidated Evidence Matrix" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:16px;margin-bottom:24px;overflow-x:auto;">
      <h2 style="margin:0 0 12px;font-size:18px;">Consolidated Evidence Matrix</h2>
      <table style="width:100%;border-collapse:collapse;text-align:left;font-size:14px;">
        <thead>
          <tr style="background:#f8fafc;">
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">ID</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Evidence Area</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Dimension</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Status</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Summary</th>
          </tr>
        </thead>
        <tbody>
          {''.join(evidence_rows)}
        </tbody>
      </table>
    </section>

    <section aria-label="Outstanding Risks" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:16px;margin-bottom:24px;overflow-x:auto;">
      <h2 style="margin:0 0 12px;font-size:18px;">Outstanding Risks ({summary.open_risks_count} Open)</h2>
      <table style="width:100%;border-collapse:collapse;text-align:left;font-size:14px;">
        <thead>
          <tr style="background:#f8fafc;">
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">ID</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Risk</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Severity</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Status</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Mitigation</th>
          </tr>
        </thead>
        <tbody>
          {''.join(risk_rows)}
        </tbody>
      </table>
    </section>

    <section aria-label="External Approvals" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:16px;overflow-x:auto;">
      <h2 style="margin:0 0 12px;font-size:18px;">External Approvals ({summary.external_approvals_pending_count} Pending)</h2>
      <table style="width:100%;border-collapse:collapse;text-align:left;font-size:14px;">
        <thead>
          <tr style="background:#f8fafc;">
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">ID</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Authority</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Approver</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Status</th>
            <th style="padding:10px;border-bottom:2px solid #e2e8f0;">Decision Notes</th>
          </tr>
        </thead>
        <tbody>
          {''.join(approval_rows)}
        </tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=page)
