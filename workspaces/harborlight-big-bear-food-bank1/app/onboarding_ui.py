"""Onboarding & User Documentation UI routes (PR QA-41)."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.onboarding_routes import DOCS_USER_DIR, GUIDE_CATALOG, ROLE_CHECKLISTS

onboarding_ui_router = APIRouter(tags=["onboarding-ui"])


def _render_onboarding_html() -> str:
    guide_cards = []
    for g in GUIDE_CATALOG:
        exists = (DOCS_USER_DIR / g["filename"]).is_file()
        badge = "Available" if exists else "Missing"
        guide_cards.append(
            f"""
            <article class="card">
              <div class="card-header">
                <h3>{g['title']}</h3>
                <span class="badge">{badge}</span>
              </div>
              <p class="meta"><strong>Audience:</strong> {g['audience']}</p>
              <p class="meta"><strong>Routes:</strong> <code>{g['primary_routes']}</code></p>
              <a class="btn" href="/api/v1/onboarding/guides/{g['slug']}">Read Guide (JSON)</a>
            </article>
            """
        )

    checklist_blocks = []
    for role, steps in ROLE_CHECKLISTS.items():
        items_html = "".join(f"<li>{step}</li>" for step in steps)
        checklist_blocks.append(
            f"""
            <div class="checklist-card">
              <h4>{role.title()} Onboarding</h4>
              <ol>{items_html}</ol>
            </div>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Training, Documentation &amp; Onboarding</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 0; background: #f8fafc; color: #0f172a; }}
    header {{ background: #0f172a; color: #f8fafc; padding: 1.5rem 2rem; }}
    header h1 {{ margin: 0 0 0.25rem 0; font-size: 1.5rem; }}
    header p {{ margin: 0; color: #cbd5e1; }}
    main {{ max-width: 1100px; margin: 2rem auto; padding: 0 1.5rem 3rem; }}
    h2 {{ margin-top: 2rem; border-bottom: 2px solid #e2e8f0; padding-bottom: 0.4rem; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 1rem; }}
    .card, .checklist-card {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 1rem 1.25rem; }}
    .card-header {{ display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; }}
    .card-header h3 {{ margin: 0; font-size: 1.05rem; }}
    .badge {{ background: #dcfce7; color: #166534; font-size: 0.75rem; font-weight: 600; padding: 0.15rem 0.5rem; border-radius: 999px; }}
    .meta {{ font-size: 0.875rem; color: #475569; margin: 0.4rem 0; }}
    .btn {{ display: inline-block; margin-top: 0.5rem; padding: 0.4rem 0.75rem; background: #0284c7; color: #ffffff; text-decoration: none; border-radius: 6px; font-size: 0.85rem; }}
    ol {{ padding-left: 1.25rem; margin: 0.5rem 0 0; font-size: 0.9rem; color: #334155; }}
    li {{ margin-bottom: 0.35rem; }}
    nav a {{ color: #38bdf8; margin-right: 1rem; text-decoration: none; font-size: 0.9rem; }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight — Big Bear Food Bank: Onboarding &amp; Documentation</h1>
    <p>Role-based staff guides, training checklists, and emergency procedures (PR QA-41)</p>
    <nav style="margin-top:0.75rem;">
      <a href="/">Home</a>
      <a href="/intake">Intake</a>
      <a href="/distributions">Distributions</a>
      <a href="/training">Training</a>
      <a href="/monitoring">Monitoring</a>
      <a href="/disaster-recovery">Disaster Recovery</a>
    </nav>
  </header>
  <main>
    <h2>User Documentation Guides</h2>
    <div class="grid">
      {''.join(guide_cards)}
    </div>
    <h2>Role Onboarding Checklists</h2>
    <div class="grid">
      {''.join(checklist_blocks)}
    </div>
  </main>
</body>
</html>"""


@onboarding_ui_router.get("/onboarding", response_class=HTMLResponse)
@onboarding_ui_router.get("/ui/onboarding", response_class=HTMLResponse)
def onboarding_portal() -> HTMLResponse:
    """Serve the staff onboarding and documentation portal."""
    return HTMLResponse(content=_render_onboarding_html())
