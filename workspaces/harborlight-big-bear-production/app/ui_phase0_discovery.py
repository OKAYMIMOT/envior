"""HTML UI view for Phase 0 — Baseline, Big Bear Workflow Discovery, and CI (PR 1.26)."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.phase0_discovery import phase0_discovery_service

router = APIRouter(tags=["phase0-discovery-ui"])


@router.get("/ui/phase0-discovery", response_class=HTMLResponse)
def phase0_discovery_ui() -> HTMLResponse:
    summary = phase0_discovery_service.baseline_summary()
    workflows = phase0_discovery_service.list_workflows()
    questions = phase0_discovery_service.list_questions()
    layers = phase0_discovery_service.list_test_layers()

    wf_rows = "".join(
        f"<tr>"
        f"<td><code>{escape(w.workflow_id)}</code></td>"
        f"<td><strong>{escape(w.name)}</strong></td>"
        f"<td><code>{escape(w.ui_route)}</code></td>"
        f"<td><code>{escape(w.api_route)}</code></td>"
        f"<td>{escape(w.permission_role)}</td>"
        f"<td>{escape(w.status.value.upper())}</td>"
        f"</tr>"
        for w in workflows
    )

    q_rows = "".join(
        f"<tr>"
        f"<td><code>{escape(q.question_id)}</code></td>"
        f"<td>{escape(q.domain)}</td>"
        f"<td>{escape(q.question)}</td>"
        f"<td>{escape(q.owner)}</td>"
        f"<td>{escape(q.status.value.upper())}</td>"
        f"</tr>"
        for q in questions
    )

    layer_rows = "".join(
        f"<tr>"
        f"<td><strong>{escape(t.layer.value)}</strong></td>"
        f"<td><code>{escape(t.command)}</code></td>"
        f"<td>{escape(t.ci_job)}</td>"
        f"<td>{escape(t.purpose)}</td>"
        f"</tr>"
        for t in layers
    )

    gate_label = "PASS" if summary.ci_security_gate_pass else "FAIL"
    html = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/>"
        "<title>Harborlight — Phase 0 Baseline, Discovery &amp; CI (PR 1.26)</title></head>"
        "<body>"
        "<h1>Harborlight — Phase 0 Baseline, Discovery &amp; CI (PR 1.26)</h1>"
        f"<p><strong>CI &amp; Security Gate:</strong> {gate_label} | "
        f"<strong>Workflows Verified:</strong> {summary.verified_workflows}/{summary.total_workflows} | "
        f"<strong>Unresolved Pantry Questions:</strong> {summary.unresolved_questions}/{summary.total_discovery_questions}</p>"
        "<h2>Big Bear Workflow Mapping</h2>"
        "<table><thead><tr><th>ID</th><th>Workflow</th><th>UI</th><th>API</th><th>Role</th><th>Status</th></tr></thead>"
        f"<tbody>{wf_rows}</tbody></table>"
        "<h2>Pantry Leadership Discovery Questions</h2>"
        "<table><thead><tr><th>ID</th><th>Domain</th><th>Question</th><th>Owner</th><th>Status</th></tr></thead>"
        f"<tbody>{q_rows}</tbody></table>"
        "<h2>Test Architecture &amp; CI Layers</h2>"
        "<table><thead><tr><th>Layer</th><th>Command</th><th>CI Job</th><th>Purpose</th></tr></thead>"
        f"<tbody>{layer_rows}</tbody></table>"
        "</body></html>"
    )
    return HTMLResponse(content=html)
