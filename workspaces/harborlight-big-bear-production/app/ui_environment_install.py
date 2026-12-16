"""UI view for PR 1.19 (9.1): Environment, Installation & Operator Runbook."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.environment_install import (
    evaluate_readiness,
    get_operator_runbook,
    get_supported_platforms,
)

router = APIRouter(tags=["environment-install-ui"])


@router.get("/ui/environment", response_class=HTMLResponse)
def environment_install_ui() -> HTMLResponse:
    """Render accessible, secret-safe environment and operator runbook view."""
    readiness = evaluate_readiness()
    platforms = get_supported_platforms()
    runbook = get_operator_runbook()
    redacted = readiness["redacted_config"]

    status_label = "READY" if readiness["status"] == "ready" else "NOT READY"
    status_color = "#166534" if readiness["status"] == "ready" else "#991b1b"

    config_rows = "".join(
        f"<tr><th scope='row'>{html.escape(str(k))}</th><td><code>{html.escape(str(v))}</code></td></tr>"
        for k, v in redacted.items()
    )

    os_rows = "".join(
        f"<tr><td>{html.escape(item['name'])}</td><td>{html.escape(item['versions'])}</td><td>{html.escape(item['role'])}</td></tr>"
        for item in platforms["operating_systems"]
    )

    runbook_sections = "".join(
        f"<section><h3>{html.escape(section.replace('_', ' ').title())}</h3><ol>"
        + "".join(f"<li>{html.escape(step)}</li>" for step in steps)
        + "</ol></section>"
        for section, steps in runbook["steps"].items()
    )

    body = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Environment &amp; Installation (PR 1.19)</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem; color: #1f2937; background: #f8fafc; }}
    header {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #e2e8f0; padding-bottom: 1rem; }}
    .badge {{ display: inline-block; padding: 0.25rem 0.75rem; border-radius: 9999px; color: #fff; font-weight: 600; background: {status_color}; }}
    .card {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 0.5rem; padding: 1.25rem; margin-top: 1.25rem; }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ text-align: left; padding: 0.5rem; border-bottom: 1px solid #e2e8f0; }}
    .table-wrap {{ overflow-x: auto; }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Environment &amp; Installation</h1>
      <p>Active Profile: <strong>{html.escape(readiness['env'])}</strong></p>
    </div>
    <span class="badge" aria-label="Readiness Status">{status_label}</span>
  </header>

  <main>
    <div class="card">
      <h2>Redacted Configuration Diagnostics</h2>
      <p>All secrets and credentials are automatically redacted before display.</p>
      <div class="table-wrap">
        <table>
          <tbody>{config_rows}</tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h2>Supported Platforms &amp; Runtime</h2>
      <p>Python: <code>{html.escape(platforms['runtime']['python'])}</code> | Production DB: <code>{html.escape(platforms['database']['production'])}</code></p>
      <div class="table-wrap">
        <table>
          <thead><tr><th>OS</th><th>Versions</th><th>Role</th></tr></thead>
          <tbody>{os_rows}</tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h2>Operator Runbook</h2>
      {runbook_sections}
    </div>
  </main>
</body>
</html>"""
    return HTMLResponse(content=body)
