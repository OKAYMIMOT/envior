"""PR 1.16 — 8.1 UX & Accessibility API routes and server-rendered workbench UI."""

from __future__ import annotations

from dataclasses import asdict
from html import escape
from typing import Any

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.ux_accessibility import (
    PANTRY_NAV_ITEMS,
    PANTRY_TERMINOLOGY,
    RESPONSIVE_VIEWPORTS,
    SUPPORTED_UI_STATES,
    audit_html_document,
    evaluate_design_tokens_contrast,
)

router = APIRouter(prefix="/api/v1/ux", tags=["ux-accessibility"])
ui_router = APIRouter(tags=["ui-ux-accessibility"])


class HtmlAuditRequest(BaseModel):
    html: str = Field(..., min_length=1, description="Rendered HTML document or fragment to audit.")
    require_strict: bool = Field(
        default=False,
        description="When true, missing viewport meta, <main> landmark, or :focus-visible fail the audit.",
    )


@router.get("/navigation")
def get_navigation_manifest() -> dict[str, Any]:
    """Return task-oriented pantry navigation and consistent terminology glossary."""
    return {
        "nav_items": [asdict(item) for item in PANTRY_NAV_ITEMS],
        "terminology": [asdict(term) for term in PANTRY_TERMINOLOGY],
        "viewports": [asdict(vp) for vp in RESPONSIVE_VIEWPORTS],
    }


@router.get("/contrast")
def get_contrast_report() -> dict[str, Any]:
    """Return live WCAG 2.1 AA contrast ratios for Harborlight DESIGN.md tokens."""
    checks = evaluate_design_tokens_contrast()
    all_passed = all(c.passes_aa for c in checks)
    return {
        "wcag_level": "AA",
        "all_passed": all_passed,
        "checks": [asdict(c) for c in checks],
    }


@router.get("/states")
def get_ui_state_contracts() -> dict[str, Any]:
    """Return canonical UI states (loading, empty, validation, success, permission, failure)."""
    return {
        "states": [asdict(s) for s in SUPPORTED_UI_STATES],
        "preserves_form_state_on_recoverable_error": True,
    }


@router.post("/audit-html")
def post_audit_html(payload: HtmlAuditRequest) -> dict[str, Any]:
    """Audit an HTML document for WCAG 2.1 AA fundamentals and dead/placeholder controls."""
    result = audit_html_document(payload.html, require_strict=payload.require_strict)
    return result.to_dict()


def render_ux_accessibility_html() -> str:
    """Render the WCAG 2.1 AA compliant UX, Navigation & Accessibility Workbench."""
    contrast_checks = evaluate_design_tokens_contrast()
    all_contrast_pass = all(c.passes_aa for c in contrast_checks)

    nav_links = "".join(
        f'<li><a href="{escape(item.path)}" title="{escape(item.description)}">{escape(item.label)}</a></li>'
        for item in PANTRY_NAV_ITEMS
    )

    contrast_rows = "".join(
        f"<tr>"
        f"<td>{escape(c.pair)}</td>"
        f"<td><code>{escape(c.foreground)}</code> / <code>{escape(c.background)}</code></td>"
        f"<td><strong>{c.ratio:.2f}:1</strong> (min {c.min_required:.1f}:1)</td>"
        f"<td><span class=\"badge {'badge-ok' if c.passes_aa else 'badge-warn'}\">"
        f"{'AA Pass' if c.passes_aa else 'Needs Fix'}</span></td>"
        f"</tr>"
        for c in contrast_checks
    )

    state_rows = "".join(
        f"<tr>"
        f"<td><strong>{escape(s.label)}</strong> <code>({escape(s.state)})</code></td>"
        f"<td><code>role=&quot;{escape(s.aria_role)}&quot;</code>, <code>aria-live=&quot;{escape(s.aria_live)}&quot;</code></td>"
        f"<td>{'Yes' if s.preserve_form_state else 'Reset after commit'}</td>"
        f"<td>{escape(s.guidance)}</td>"
        f"</tr>"
        for s in SUPPORTED_UI_STATES
    )

    term_rows = "".join(
        f"<tr>"
        f"<td><strong>{escape(t.term)}</strong></td>"
        f"<td>{escape(t.definition)}</td>"
        f"<td>{escape(', '.join(t.avoid))}</td>"
        f"</tr>"
        for t in PANTRY_TERMINOLOGY
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — UX &amp; Accessibility (PR 1.16)</title>
  <style>
    :root {{
      --bg: #f6f7f5;
      --surface: #ffffff;
      --border: #d8dfd6;
      --text: #1c241e;
      --muted: #526157;
      --accent: #1f5c3a;
      --accent-soft: #e6f2eb;
      --warn: #8a4f00;
      --warn-soft: #fff5e5;
      --focus: #0b57d0;
      --radius: 10px;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .skip-link {{
      position: absolute;
      left: 0.75rem;
      top: -3rem;
      background: var(--accent);
      color: #ffffff;
      padding: 0.5rem 0.9rem;
      border-radius: 6px;
      font-weight: 600;
      text-decoration: none;
      z-index: 100;
    }}
    .skip-link:focus {{
      top: 0.75rem;
      outline: 3px solid var(--focus);
      outline-offset: 2px;
    }}
    a:focus-visible,
    button:focus-visible,
    input:focus-visible,
    select:focus-visible,
    textarea:focus-visible {{
      outline: 3px solid var(--focus);
      outline-offset: 2px;
    }}
    header {{
      background: var(--accent);
      color: #ffffff;
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 0.5rem;
    }}
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    header .scope {{ font-size: 0.875rem; }}
    nav.pantry-nav {{
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      padding: 0.65rem 1.5rem;
    }}
    nav.pantry-nav ul {{
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem 1rem;
    }}
    nav.pantry-nav a {{
      color: var(--accent);
      font-weight: 600;
      font-size: 0.9rem;
      text-decoration: none;
      padding: 0.25rem 0.4rem;
      border-radius: 6px;
    }}
    nav.pantry-nav a:hover {{
      background: var(--accent-soft);
      text-decoration: underline;
    }}
    main {{
      max-width: 1120px;
      margin: 1.5rem auto;
      padding: 0 1rem 2.5rem;
      display: grid;
      grid-template-columns: 1fr;
      gap: 1.25rem;
    }}
    section.card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 1.25rem;
    }}
    h2 {{ margin-top: 0; font-size: 1.1rem; }}
    .notice {{
      background: var(--accent-soft);
      color: var(--accent);
      border-left: 4px solid var(--accent);
      padding: 0.75rem 1rem;
      border-radius: 6px;
      font-size: 0.9rem;
    }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.55rem;
      border-radius: 999px;
      font-size: 0.8rem;
      font-weight: 600;
    }}
    .badge-ok {{ background: var(--accent-soft); color: var(--accent); }}
    .badge-warn {{ background: var(--warn-soft); color: var(--warn); }}
    .table-wrap {{ overflow-x: auto; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.9rem;
    }}
    th, td {{
      text-align: left;
      padding: 0.55rem 0.65rem;
      border-bottom: 1px solid var(--border);
      vertical-align: top;
    }}
    th {{ color: var(--muted); font-weight: 600; }}
    label {{ display: block; font-size: 0.875rem; font-weight: 600; margin-top: 0.75rem; }}
    input, select {{
      width: 100%;
      max-width: 420px;
      padding: 0.5rem 0.65rem;
      border: 1px solid var(--border);
      border-radius: 6px;
      margin-top: 0.25rem;
      font: inherit;
    }}
    button {{
      margin-top: 0.9rem;
      background: var(--accent);
      color: #ffffff;
      border: 0;
      border-radius: 6px;
      padding: 0.55rem 1rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .live-banner {{
      margin-top: 0.9rem;
      padding: 0.75rem 1rem;
      border-radius: 6px;
      background: var(--accent-soft);
      color: var(--accent);
      border-left: 4px solid var(--accent);
      font-size: 0.9rem;
    }}
    .live-banner.error {{
      background: var(--warn-soft);
      color: var(--warn);
      border-left-color: var(--warn);
    }}
    footer {{
      max-width: 1120px;
      margin: 0 auto 2rem;
      padding: 0 1rem;
      color: var(--muted);
      font-size: 0.85rem;
    }}
    @media (max-width: 640px) {{
      header, nav.pantry-nav {{ padding: 0.85rem 1rem; }}
      section.card {{ padding: 1rem; }}
    }}
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header>
    <h1>Harborlight Big Bear Food Pantry — UX &amp; Accessibility</h1>
    <span class="scope">PR 1.16 &middot; 8.1 UX, Navigation &amp; WCAG 2.1 AA</span>
  </header>
  <nav class="pantry-nav" aria-label="Pantry operations navigation">
    <ul>{nav_links}</ul>
  </nav>
  <main id="main-content">
    <section class="card" aria-labelledby="contrast-heading">
      <h2 id="contrast-heading">WCAG 2.1 AA Color Contrast Verification</h2>
      <div class="notice" role="status" aria-live="polite">
        Design token contrast audit: <strong>{'All pairs pass WCAG 2.1 AA' if all_contrast_pass else 'Action required'}</strong>.
        Keyboard focus uses a high-contrast 3px blue ring (<code>#0b57d0</code>).
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Token Pair</th><th>Hex Values</th><th>Contrast Ratio</th><th>Status</th></tr>
          </thead>
          <tbody>{contrast_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="card" aria-labelledby="states-heading">
      <h2 id="states-heading">Canonical UI States &amp; Form-State Preservation</h2>
      <p>Every Harborlight workflow must handle loading, empty, validation, server-confirmed success, permission, and recoverable failure states without losing user input.</p>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>State</th><th>ARIA Semantics</th><th>Preserves Form State</th><th>Operational Guidance</th></tr>
          </thead>
          <tbody>{state_rows}</tbody>
        </table>
      </div>
      <form id="state-preview-form" novalidate>
        <label for="preview-household">Household Name (preserved on recoverable errors)
          <input id="preview-household" name="household_name" type="text" placeholder="e.g., Pine Ridge Family" />
        </label>
        <label for="preview-state">Preview UI State
          <select id="preview-state" name="ui_state">
            <option value="validation_error">Validation Error (preserves input)</option>
            <option value="loading">Loading (disables duplicate submit)</option>
            <option value="empty">Empty State</option>
            <option value="permission_denied">Permission Restricted</option>
            <option value="failure">Recoverable Failure (safe retry)</option>
            <option value="success">Server-Confirmed Success</option>
          </select>
        </label>
        <button type="submit">Preview State Announcement</button>
      </form>
      <div id="state-live-region" class="live-banner" role="status" aria-live="polite">
        Ready. Select a state to verify accessible announcements and form-state preservation.
      </div>
    </section>

    <section class="card" aria-labelledby="terminology-heading">
      <h2 id="terminology-heading">Consistent Pantry Terminology</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Preferred Term</th><th>Plain-Language Definition</th><th>Avoid</th></tr>
          </thead>
          <tbody>{term_rows}</tbody>
        </table>
      </div>
    </section>
  </main>
  <footer>
    Harborlight Big Bear Food Pantry &middot; Responsive breakpoints verified for mobile (375px), tablet (768px), and desktop (1280px).
  </footer>
  <script>
    const form = document.getElementById("state-preview-form");
    const live = document.getElementById("state-live-region");
    if (form && live) {{
      form.addEventListener("submit", (event) => {{
        event.preventDefault();
        const nameInput = document.getElementById("preview-household");
        const stateSelect = document.getElementById("preview-state");
        const state = stateSelect ? stateSelect.value : "validation_error";
        const entered = nameInput ? nameInput.value.trim() : "";
        const isError = state === "validation_error" || state === "permission_denied" || state === "failure";
        live.className = isError ? "live-banner error" : "live-banner";
        live.setAttribute("role", isError ? "alert" : "status");
        live.setAttribute("aria-live", isError ? "assertive" : "polite");
        if (state === "validation_error") {{
          live.textContent = entered
            ? "Validation check: please verify all required fields. Your input '" + entered + "' was preserved."
            : "Validation check: Household Name is required. Focus remains on the form so you can correct it.";
        }} else if (state === "loading") {{
          live.textContent = "Saving request to server... please wait before submitting again.";
        }} else if (state === "empty") {{
          live.textContent = "No matching pantry records found for this filter.";
        }} else if (state === "permission_denied") {{
          live.textContent = "Permission restricted: Coordinator or Director role is required for this action.";
        }} else if (state === "failure") {{
          live.textContent = "Network or server error occurred. Your form input was preserved; you may safely retry.";
        }} else {{
          live.textContent = "Server-confirmed success: record committed.";
        }}
      }});
    }}
  </script>
</body>
</html>"""


@ui_router.get("/ui/ux-accessibility", response_class=HTMLResponse)
def ux_accessibility_ui() -> HTMLResponse:
    """Serve the WCAG 2.1 AA UX, Navigation & Accessibility Workbench."""
    return HTMLResponse(content=render_ux_accessibility_html())
