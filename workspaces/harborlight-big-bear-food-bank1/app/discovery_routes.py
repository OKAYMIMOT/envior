"""FastAPI router for PR QA-23 — Big Bear Food Bank Operational Discovery."""

from __future__ import annotations

from html import escape
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse

from app.discovery import (
    DISCOVERY_REQUIREMENTS,
    IMPLEMENTATION_GAPS,
    OPEN_QUESTIONS,
    VERIFICATION_PUBLIC,
    get_discovery_document,
    get_discovery_summary,
    list_discovery_documents,
)

router = APIRouter(tags=["Operational Discovery (PR QA-23)"])


@router.get("/api/v1/discovery/summary")
def discovery_summary() -> dict[str, Any]:
    return get_discovery_summary()


@router.get("/api/v1/discovery/documents")
def discovery_documents() -> dict[str, Any]:
    docs = list_discovery_documents()
    return {"count": len(docs), "documents": docs}


@router.get("/api/v1/discovery/documents/{slug}")
def discovery_document_detail(slug: str) -> dict[str, Any]:
    doc = get_discovery_document(slug)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Discovery document '{slug}' not found")
    return doc


@router.get("/api/v1/discovery/requirements")
def discovery_requirements(
    status: str | None = Query(
        default=None,
        description="Filter by verification_status (publicly_documented or unverified_requires_org_confirmation)",
    ),
    domain: str | None = Query(default=None, description="Filter by operational domain"),
) -> dict[str, Any]:
    items = DISCOVERY_REQUIREMENTS
    if status:
        items = [r for r in items if r["verification_status"] == status]
    if domain:
        items = [r for r in items if r["domain"] == domain]
    return {"count": len(items), "requirements": items}


@router.get("/api/v1/discovery/gaps")
def discovery_gaps() -> dict[str, Any]:
    return {"count": len(IMPLEMENTATION_GAPS), "gaps": IMPLEMENTATION_GAPS}


@router.get("/api/v1/discovery/open-questions")
def discovery_open_questions() -> dict[str, Any]:
    return {"count": len(OPEN_QUESTIONS), "open_questions": OPEN_QUESTIONS}


def _render_dashboard_html() -> str:
    summary = get_discovery_summary()
    docs = list_discovery_documents()

    doc_rows = "\n".join(
        f"""
        <tr>
          <td><strong>{escape(d['title'])}</strong><br><span class="muted">{escape(d['path'])}</span></td>
          <td><span class="badge badge-info">{escape(d['category'])}</span></td>
          <td><span class="badge {'badge-ok' if d['exists'] else 'badge-warn'}">{'Present' if d['exists'] else 'Missing'}</span></td>
          <td><a class="link" href="/api/v1/discovery/documents/{escape(d['slug'])}">Inspect JSON</a></td>
        </tr>
        """
        for d in docs
    )

    req_rows = "\n".join(
        f"""
        <tr>
          <td><code>{escape(r['id'])}</code></td>
          <td>{escape(r['domain'])}</td>
          <td>{escape(r['statement'])}</td>
          <td><span class="badge {'badge-ok' if r['verification_status'] == VERIFICATION_PUBLIC else 'badge-warn'}">{'Publicly Documented' if r['verification_status'] == VERIFICATION_PUBLIC else 'Unverified — Org Confirmation'}</span></td>
          <td class="muted">{escape(r['source'])}</td>
        </tr>
        """
        for r in DISCOVERY_REQUIREMENTS
    )

    gap_rows = "\n".join(
        f"""
        <tr>
          <td><code>{escape(g['id'])}</code></td>
          <td><strong>{escape(g['area'])}</strong> ({escape(g['target_pr'])})</td>
          <td><span class="badge badge-danger">{escape(g['severity'].upper())}</span></td>
          <td>{escape(g['target_state'])}</td>
          <td class="muted">{escape(g['blocker'])}</td>
        </tr>
        """
        for g in IMPLEMENTATION_GAPS
    )

    q_rows = "\n".join(
        f"""
        <tr>
          <td><code>{escape(q['id'])}</code></td>
          <td>{escape(q['blocking_pr'])}</td>
          <td>{escape(q['owner'])}</td>
          <td>{escape(q['question'])}</td>
        </tr>
        """
        for q in OPEN_QUESTIONS
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Big Bear Food Bank Operational Discovery (PR QA-23)</title>
  <style>
    :root {{
      --bg: #f6f8fa;
      --surface: #ffffff;
      --text: #14212e;
      --muted: #546575;
      --border: #d8e1e8;
      --primary: #1b5e4a;
      --ok-bg: #e6f4ea;
      --ok-text: #137333;
      --warn-bg: #fef7e0;
      --warn-text: #9a6700;
      --danger-bg: #fce8e6;
      --danger-text: #b3261e;
      --info-bg: #e8f0fe;
      --info-text: #1967d2;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    header {{ background: var(--primary); color: #ffffff; padding: 24px 32px; }}
    header h1 {{ margin: 0 0 6px 0; font-size: 1.5rem; }}
    header p {{ margin: 0; opacity: 0.9; font-size: 0.95rem; }}
    main {{ max-width: 1180px; margin: 24px auto; padding: 0 20px 48px; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; margin-bottom: 24px; }}
    .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 18px 20px; margin-bottom: 20px; }}
    .kpi-label {{ font-size: 0.82rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
    .kpi-value {{ font-size: 1.8rem; font-weight: 700; margin-top: 6px; color: var(--primary); }}
    h2 {{ margin: 0 0 12px 0; font-size: 1.15rem; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: top; }}
    th {{ background: #f1f5f8; font-weight: 600; }}
    .muted {{ color: var(--muted); font-size: 0.86rem; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; white-space: nowrap; }}
    .badge-ok {{ background: var(--ok-bg); color: var(--ok-text); }}
    .badge-warn {{ background: var(--warn-bg); color: var(--warn-text); }}
    .badge-danger {{ background: var(--danger-bg); color: var(--danger-text); }}
    .badge-info {{ background: var(--info-bg); color: var(--info-text); }}
    .link {{ color: var(--primary); font-weight: 600; text-decoration: none; }}
    .link:hover {{ text-decoration: underline; }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight — Big Bear Food Bank Operational Discovery</h1>
    <p>{escape(summary['phase'])} &middot; {escape(summary['pr_code'])} &middot; Source-Verified &amp; Gap-Tracked Baseline</p>
  </header>
  <main>
    <section class="kpi-grid">
      <div class="card"><div class="kpi-label">Discovery Documents</div><div class="kpi-value">{summary['documents_present']} / {summary['documents_total']}</div></div>
      <div class="card"><div class="kpi-label">Publicly Documented</div><div class="kpi-value">{summary['requirements_publicly_documented']}</div></div>
      <div class="card"><div class="kpi-label">Unverified (Needs Org Confirmation)</div><div class="kpi-value">{summary['requirements_unverified']}</div></div>
      <div class="card"><div class="kpi-label">Open Blockers &amp; Questions</div><div class="kpi-value">{summary['open_questions_total']}</div></div>
    </section>
    <section class="card">
      <h2>Discovery Artifacts (docs/production/)</h2>
      <table><thead><tr><th>Document</th><th>Category</th><th>Status</th><th>API</th></tr></thead><tbody>{doc_rows}</tbody></table>
    </section>
    <section class="card">
      <h2>Operational Requirements &amp; Verification Status</h2>
      <table><thead><tr><th>ID</th><th>Domain</th><th>Requirement</th><th>Verification</th><th>Source</th></tr></thead><tbody>{req_rows}</tbody></table>
    </section>
    <section class="card">
      <h2>Implementation Gap Analysis (PR QA-24 to PR QA-29)</h2>
      <table><thead><tr><th>ID</th><th>Capability Area</th><th>Severity</th><th>Target State</th><th>Blocking Dependency</th></tr></thead><tbody>{gap_rows}</tbody></table>
    </section>
    <section class="card">
      <h2>Open Questions Requiring Organization Confirmation</h2>
      <table><thead><tr><th>ID</th><th>Blocking PR</th><th>Owner</th><th>Question</th></tr></thead><tbody>{q_rows}</tbody></table>
    </section>
  </main>
</body>
</html>
"""


@router.get("/discovery", response_class=HTMLResponse)
def discovery_dashboard() -> HTMLResponse:
    return HTMLResponse(content=_render_dashboard_html())
