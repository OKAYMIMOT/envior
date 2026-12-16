"""UI view for PR 1.29 (PR 02): Test architecture and regression suite."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.test_architecture import (
    generate_deterministic_pantry_seed,
    test_architecture_registry,
)

router = APIRouter(tags=["test-architecture-ui"])


@router.get("/ui/test-architecture", response_class=HTMLResponse)
def test_architecture_ui() -> HTMLResponse:
    layers = test_architecture_registry.list_layers()
    regressions = test_architecture_registry.list_regressions()
    evidence = test_architecture_registry.evidence_summary()
    seed_preview = generate_deterministic_pantry_seed(seed=42)

    layer_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(item['layer'])}</code></td>"
        f"<td>{html.escape(item['name'])}</td>"
        f"<td><code>{html.escape(item['command'])}</code></td>"
        f"<td><code>{html.escape(item['ci_job'])}</code></td>"
        f"<td>{'PostgreSQL (Concurrency/RLS)' if item['requires_postgres'] else 'In-Memory / Isolated'}</td>"
        f"</tr>"
        for item in layers
    )

    regression_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(r['id'])}</code></td>"
        f"<td>{html.escape(r['kind'].upper())}</td>"
        f"<td>{html.escape(r['title'])}</td>"
        f"<td><code>{html.escape(r['layer'])}</code></td>"
        f"<td><code>{html.escape(r['test_node'])}</code></td>"
        f"</tr>"
        for r in regressions
    )

    evidence_rows = "".join(
        f"<tr>"
        f"<td><code>{html.escape(w['workflow_id'])}</code></td>"
        f"<td>{html.escape(w['workflow_name'])}</td>"
        f"<td><code>{html.escape(w['api_test'])}</code></td>"
        f"<td><code>{html.escape(w['db_test'])}</code></td>"
        f"<td><code>{html.escape(w['browser_e2e_test'])}</code></td>"
        f"<td>{'COMPLETE' if w['complete'] else 'INCOMPLETE'}</td>"
        f"</tr>"
        for w in evidence["workflows"]
    )

    content = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/>"
        "<title>Harborlight Test Architecture &amp; Regression Suite (PR 1.29)</title>"
        "<style>"
        "body{font-family:system-ui,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#1f2937;}"
        "table{width:100%;border-collapse:collapse;margin:1rem 0 2rem;}"
        "th,td{border:1px solid #d1d5db;padding:0.5rem 0.75rem;text-align:left;font-size:0.9rem;}"
        "th{background:#f3f4f6;} code{background:#f3f4f6;padding:0.1rem 0.3rem;border-radius:4px;}"
        "</style></head><body>"
        "<h1>Harborlight Test Architecture &amp; Regression Suite (PR 1.29)</h1>"
        f"<p>Deterministic fictional pantry seed (seed={seed_preview['seed']}): "
        f"{len(seed_preview['households'])} fictional households, "
        f"{len(seed_preview['inventory_items'])} inventory SKUs, "
        f"{len(seed_preview['volunteers'])} volunteers (zero real PII).</p>"
        "<h2>Test Layers &amp; CI Job Separation</h2>"
        "<table><thead><tr><th>Layer</th><th>Name</th><th>Command</th><th>CI Job</th><th>DB Requirement</th></tr></thead>"
        f"<tbody>{layer_rows}</tbody></table>"
        "<h2>Critical Workflow Evidence (API / DB / Browser E2E)</h2>"
        "<table><thead><tr><th>Workflow</th><th>Name</th><th>API Evidence</th><th>DB Evidence</th><th>Browser E2E</th><th>Status</th></tr></thead>"
        f"<tbody>{evidence_rows}</tbody></table>"
        "<h2>Regression Suite Registry</h2>"
        "<table><thead><tr><th>ID</th><th>Kind</th><th>Title</th><th>Layer</th><th>Test Node</th></tr></thead>"
        f"<tbody>{regression_rows}</tbody></table>"
        "</body></html>"
    )
    return HTMLResponse(content=content)
