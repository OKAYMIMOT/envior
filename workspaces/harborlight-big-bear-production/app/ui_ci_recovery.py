"""UI view for PR 1.28 — PR 01: CI recovery and security gate."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.ci_recovery_gate import ci_recovery_gate_service

router = APIRouter(tags=["ci-recovery-ui"])


@router.get("/ui/ci-recovery", response_class=HTMLResponse)
def ci_recovery_ui() -> HTMLResponse:
    status = ci_recovery_gate_service.get_status()
    gate = html.escape(str(status["gate_status"]).upper())
    b310_badge = "CLEAN" if status["bandit_b310_clean"] else "VIOLATION"

    stage_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(s['stage_id'])}</code></td>"
        f"<td>{html.escape(s['name'])}</td>"
        f"<td><code>{html.escape(s['command'])}</code></td>"
        f"<td><strong>{html.escape(str(s['status']).upper())}</strong></td>"
        f"<td>{html.escape(s['commit_sha'] or '-')}</td>"
        f"</tr>"
        for s in status["stages"]
    )

    finding_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(f['finding_id'])}</code></td>"
        f"<td><code>{html.escape(f['rule_id'])}</code></td>"
        f"<td>{html.escape(f['title'])}</td>"
        f"<td>{html.escape(f['disposition'])}</td>"
        f"<td>{html.escape(f['evidence_ref'])}</td>"
        f"</tr>"
        for f in status["recorded_findings"]
    ) or "<tr><td colspan='5'>No recorded CI findings yet.</td></tr>"

    body = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/>"
        "<title>Harborlight CI Recovery &amp; Security Gate (PR 1.28)</title>"
        "<style>"
        "body{font-family:system-ui,-apple-system,sans-serif;background:#F8FAF9;color:#14231F;margin:2rem;}"
        "table{border-collapse:collapse;width:100%;background:#FFFFFF;margin:1rem 0;}"
        "th,td{border:1px solid #D6E0DC;padding:0.55rem 0.75rem;text-align:left;}"
        "th{background:#EDF4F1;}"
        ".meta{display:flex;gap:1.5rem;margin-bottom:1rem;}"
        ".badge{padding:0.25rem 0.6rem;border-radius:6px;background:#1B5E4A;color:#FFFFFF;font-weight:600;}"
        "</style></head><body>"
        "<main>"
        "<h1>Harborlight CI Recovery &amp; Security Gate (PR 1.28 / PR 01)</h1>"
        f"<div class='meta'>"
        f"<span class='badge'>Gate: {gate}</span>"
        f"<span class='badge'>Bandit B310: {b310_badge}</span>"
        f"<span class='badge'>Static Findings: {status['static_scan_finding_count']}</span>"
        f"</div>"
        "<h2>CI Pipeline Stages</h2>"
        "<table><thead><tr><th>Stage</th><th>Name</th><th>Command</th><th>Status</th><th>Commit</th></tr></thead>"
        f"<tbody>{stage_rows}</tbody></table>"
        "<h2>Recorded Findings &amp; Root-Cause Dispositions</h2>"
        "<table><thead><tr><th>ID</th><th>Rule</th><th>Title</th><th>Disposition</th><th>Evidence</th></tr></thead>"
        f"<tbody>{finding_rows}</tbody></table>"
        "</main></body></html>"
    )
    return HTMLResponse(content=body)
