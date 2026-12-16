"""UI view for PR 1.31 (PR 03) — Household Identity, Privacy-Minimized Records & Duplicate Handling."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.household_identity import household_identity_service


router = APIRouter(tags=["ui-household-identity"])


@router.get("/ui/household-identity", response_class=HTMLResponse)
def household_identity_ui() -> HTMLResponse:
    policy = household_identity_service.get_policy()
    approved_chips = "".join(
        f"<span class='chip ok'>{escape(f)}</span>" for f in policy.approved_fields
    )
    prohibited_chips = "".join(
        f"<span class='chip warn'>{escape(f)}</span>" for f in policy.prohibited_fields
    )
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear · Household Identity &amp; Privacy (PR 1.31)</title>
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
      color: #fff;
      padding: 1rem 1.5rem;
    }}
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    header p {{ margin: 0.25rem 0 0; opacity: 0.9; font-size: 0.9rem; }}
    main {{
      max-width: 1100px;
      margin: 1.5rem auto;
      padding: 0 1rem;
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 1.25rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.25rem;
    }}
    .card h2 {{ margin-top: 0; font-size: 1.1rem; }}
    .banner {{
      padding: 0.75rem 1rem;
      border-radius: 6px;
      font-size: 0.9rem;
      margin-bottom: 0.75rem;
    }}
    .banner.ok {{ background: var(--accent-soft); color: var(--accent); }}
    .banner.warn {{ background: var(--warn-soft); color: var(--warn); }}
    .chips {{ display: flex; flex-wrap: wrap; gap: 0.4rem; margin-top: 0.5rem; }}
    .chip {{
      font-size: 0.8rem;
      padding: 0.2rem 0.55rem;
      border-radius: 6px;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }}
    .chip.ok {{ background: var(--accent-soft); color: var(--accent); }}
    .chip.warn {{ background: var(--warn-soft); color: var(--warn); }}
    ul {{ padding-left: 1.1rem; color: var(--muted); }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <p>PR 1.31 (PR 03) · Household Identity, Privacy-Minimized Records &amp; Duplicate Handling</p>
  </header>
  <main>
    <section class="card">
      <h2>Privacy-Minimized Data Policy</h2>
      <div class="banner ok">Policy Version: <strong>{escape(policy.policy_version)}</strong> · Retention Window: <strong>{policy.retention_days} days</strong></div>
      <p><strong>Approved Pantry Fields:</strong></p>
      <div class="chips">{approved_chips}</div>
      <p style="margin-top:1rem;"><strong>Prohibited Sensitive Fields (Rejected by API):</strong></p>
      <div class="chips">{prohibited_chips}</div>
    </section>

    <section class="card">
      <h2>Duplicate Warnings &amp; Reviewed Merge</h2>
      <div class="banner warn"><strong>No Silent Merge:</strong> Duplicate candidates always surface warnings and require a two-step coordinator review with explicit confirmation.</div>
      <ul>
        <li><code>POST /api/v1/household-identity/duplicates/check</code> — Authorized pre-check</li>
        <li><code>POST /api/v1/household-identity/merges/propose</code> — Staff merge proposal</li>
        <li><code>POST /api/v1/household-identity/merges/{{id}}/review</code> — Coordinator approve/reject</li>
        <li><code>PATCH /api/v1/household-identity/households/{{id}}/correct</code> — Audited correction</li>
      </ul>
    </section>

    <section class="card">
      <h2>Retention, Export &amp; Access Controls</h2>
      <div class="banner ok">Role &amp; tenant isolation enforced on every endpoint. Public and volunteer roles cannot search or export household PII.</div>
      <ul>
        <li><code>GET /api/v1/household-identity/households</code> — Tenant-scoped staff search</li>
        <li><code>GET /api/v1/household-identity/households/{{id}}/export</code> — Privacy-minimized JSON export</li>
        <li><code>POST /api/v1/household-identity/households/{{id}}/retention-action</code> — Anonymize or delete with audit</li>
        <li><code>GET /api/v1/household-identity/audit</code> — Immutable identity audit log</li>
      </ul>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=html)
