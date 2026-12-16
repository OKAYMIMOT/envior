"""UI view for Current-State Inventory & Big Bear Workflow Discovery (PR 1.27 / PR 00)."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.workflow_discovery import build_live_inventory, workflow_discovery_service

router = APIRouter(tags=["workflow-discovery-ui"])


@router.get("/ui/discovery", response_class=HTMLResponse)
def discovery_dashboard(request: Request) -> HTMLResponse:
    summary = workflow_discovery_service.summary()
    inventory = build_live_inventory(request.app)
    workflows = workflow_discovery_service.list_workflows()
    questions = workflow_discovery_service.list_questions()

    wf_rows = "".join(
        "<tr>"
        f"<td><code>{escape(w.workflow_id)}</code></td>"
        f"<td><strong>{escape(w.name)}</strong><br/><small>{escape(w.domain)}</small></td>"
        f"<td><code>{escape(w.status.value)}</code></td>"
        f"<td><code>{escape(w.ui_screen or '-')}</code></td>"
        f"<td><code>{escape(w.api_route or '-')}</code></td>"
        f"<td><code>{escape(w.permission)}</code></td>"
        f"<td>{escape(', '.join(w.test_evidence) if w.test_evidence else 'None')}</td>"
        f"<td>{escape(w.gap_notes)}</td>"
        "</tr>"
        for w in workflows
    )

    q_rows = "".join(
        "<tr>"
        f"<td><code>{escape(q.question_id)}</code></td>"
        f"<td><strong>{escape(q.topic)}</strong><br/>{escape(q.question)}</td>"
        f"<td>{escape(q.owner)}</td>"
        f"<td><code>{escape(q.status.value)}</code></td>"
        f"<td>{escape(q.answer or 'Pending Big Bear leadership response')}</td>"
        f"<td>{escape(q.approved_by or '-')}</td>"
        "</tr>"
        for q in questions
    )

    html = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'/>"
        "<title>Harborlight — Big Bear Workflow Discovery &amp; Inventory (PR 1.27)</title>"
        "<style>"
        "body{font-family:system-ui,-apple-system,sans-serif;margin:2rem;color:#111827;background:#f9fafb;}"
        "h1,h2{color:#0f172a;} .cards{display:flex;gap:1rem;flex-wrap:wrap;margin:1rem 0;}"
        ".card{background:#fff;border:1px solid #e5e7eb;border-radius:8px;padding:1rem 1.25rem;min-width:160px;}"
        "table{width:100%;border-collapse:collapse;background:#fff;margin-top:1rem;font-size:0.9rem;}"
        "th,td{border:1px solid #e5e7eb;padding:0.5rem 0.65rem;text-align:left;vertical-align:top;}"
        "th{background:#f3f4f6;} code{background:#f1f5f9;padding:0.1rem 0.3rem;border-radius:4px;}"
        "</style></head><body>"
        "<h1>Harborlight — Current-State Inventory &amp; Big Bear Workflow Discovery (PR 1.27)</h1>"
        "<p>Evidence-backed workflow-to-stack mapping and Big Bear pantry leadership discovery tracker. "
        "No capability is marked <code>verified</code> without concrete test evidence, and no pantry-dependent decision is invented.</p>"
        "<div class='cards'>"
        f"<div class='card'><strong>Workflows</strong><br/>{summary.total_workflows} total "
        f"({summary.by_status['verified']} verified, {summary.by_status['partial']} partial)</div>"
        f"<div class='card'><strong>Live API Routes</strong><br/>{inventory.api_route_count}</div>"
        f"<div class='card'><strong>Live UI Screens</strong><br/>{inventory.ui_route_count}</div>"
        f"<div class='card'><strong>Leadership Questions</strong><br/>{summary.open_questions} open / {summary.approved_questions} approved</div>"
        "</div>"
        "<h2>Workflow-to-Stack Mapping</h2>"
        "<table><thead><tr>"
        "<th>ID</th><th>Workflow</th><th>Status</th><th>UI</th><th>API</th><th>Permission</th><th>Test Evidence</th><th>Gap Notes</th>"
        f"</tr></thead><tbody>{wf_rows}</tbody></table>"
        "<h2>Big Bear Pantry Leadership Discovery Questions</h2>"
        "<table><thead><tr>"
        "<th>ID</th><th>Topic &amp; Question</th><th>Owner</th><th>Status</th><th>Answer</th><th>Approved By</th>"
        f"</tr></thead><tbody>{q_rows}</tbody></table>"
        "</body></html>"
    )
    return HTMLResponse(content=html)
