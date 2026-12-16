"""UI view for PR 1.30 — Phase 1: Identity, intake, and case management."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.phase1_identity_intake_case import phase1_service


router = APIRouter(tags=["phase1-identity-intake-case-ui"])


@router.get("/ui/phase1", response_class=HTMLResponse)
def phase1_dashboard_ui() -> HTMLResponse:
    readiness = phase1_service.get_readiness_report()
    field_policy = phase1_service.get_field_policy()
    retention_rules = phase1_service.get_retention_policies()

    gate_cards = "".join(
        (
            "<article class='card'>"
            f"<div class='card-head'><strong>{escape(g['pr'])}</strong>"
            f"<span class='pill pill-pass'>{escape(g['status'].upper())}</span></div>"
            f"<h3>{escape(g['title'])}</h3>"
            "<ul>"
            + "".join(f"<li>{escape(chk)}</li>" for chk in g["checks"])
            + "</ul></article>"
        )
        for g in readiness["gates"]
    )

    approved_pills = "".join(
        f"<span class='tag tag-ok'>{escape(f)}</span>"
        for f in field_policy["approved_fields"]
    )
    prohibited_pills = "".join(
        f"<span class='tag tag-block'>{escape(f)}</span>"
        for f in field_policy["prohibited_pii_fields"]
    )

    retention_rows = "".join(
        (
            "<tr>"
            f"<td><code>{escape(r['record_type'])}</code></td>"
            f"<td>{r['retention_days']} days</td>"
            f"<td>{escape(', '.join(r['export_allowed_roles']))}</td>"
            f"<td><code>{escape(r['deletion_mode'])}</code></td>"
            "</tr>"
        )
        for r in retention_rules
    )

    html = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'/>"
        "<title>Phase 1 — Identity, Intake &amp; Case Management (PR 1.30)</title>"
        "<style>"
        "body{font-family:system-ui,-apple-system,sans-serif;background:#F7F5F0;color:#1E293B;margin:0;padding:24px;}"
        "main{max-width:1080px;margin:0 auto;}"
        "header{background:#1B365D;color:#FFFFFF;padding:20px 24px;border-radius:12px;margin-bottom:20px;}"
        "header h1{margin:0 0 6px;font-size:1.5rem;}"
        "header p{margin:0;opacity:0.9;}"
        ".grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px;margin-bottom:20px;}"
        ".card{background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:16px;}"
        ".card-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;}"
        ".pill{padding:3px 10px;border-radius:999px;font-size:0.75rem;font-weight:700;}"
        ".pill-pass{background:#DCFCE7;color:#166534;}"
        ".tag{display:inline-block;padding:4px 8px;border-radius:6px;font-size:0.8rem;margin:3px 4px 3px 0;}"
        ".tag-ok{background:#E0F2FE;color:#075985;}"
        ".tag-block{background:#FEE2E2;color:#991B1B;}"
        "table{width:100%;border-collapse:collapse;background:#FFFFFF;border-radius:12px;overflow:hidden;}"
        "th,td{text-align:left;padding:10px 12px;border-bottom:1px solid #E2E8F0;font-size:0.9rem;}"
        "th{background:#F1F5F9;}"
        "</style></head><body><main>"
        "<header>"
        "<h1>Phase 1 — Identity, Intake &amp; Case Management (PR 1.30)</h1>"
        "<p>Harborlight Big Bear Food Pantry · Privacy-minimized identity, intake completion, and advisory-only case lifecycle governance.</p>"
        "</header>"
        "<section class='grid'>"
        f"{gate_cards}"
        "</section>"
        "<section class='card' style='margin-bottom:20px;'>"
        "<h2>Privacy-Minimized Field Policy</h2>"
        "<p><strong>Approved Pantry Fields:</strong></p>"
        f"<div>{approved_pills}</div>"
        "<p style='margin-top:12px;'><strong>Prohibited PII (Blocked at API Boundary):</strong></p>"
        f"<div>{prohibited_pills}</div>"
        "</section>"
        "<section class='card'>"
        "<h2>Retention, Export &amp; Deletion Policy</h2>"
        "<table><thead><tr><th>Record Type</th><th>Retention</th><th>Export Roles</th><th>Deletion Mode</th></tr></thead>"
        f"<tbody>{retention_rows}</tbody></table>"
        "</section>"
        "</main></body></html>"
    )
    return HTMLResponse(content=html)
