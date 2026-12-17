"""HTML UI view for PR 1.39 — Phase 3: Distribution and fulfillment."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.phase3_distribution_fulfillment import phase3_service


router = APIRouter(tags=["phase3-distribution-fulfillment-ui"])


@router.get("/ui/phase3-distribution-fulfillment", response_class=HTMLResponse)
def phase3_ui() -> HTMLResponse:
    report = phase3_service.get_readiness_report()
    reconciliation = phase3_service.get_stock_reconciliation()

    control_rows = "".join(
        f"<tr><td><code>{escape(c['id'])}</code></td>"
        f"<td>{escape(c['name'])}</td>"
        f"<td><strong>{escape(c['status'].upper())}</strong></td></tr>"
        for c in report["controls"]
    )
    stock_rows = "".join(
        f"<tr><td><code>{escape(item['sku'])}</code></td>"
        f"<td>{escape(item['item_name'])}</td>"
        f"<td>{item['on_hand']}</td><td>{item['reserved']}</td><td>{item['available']}</td>"
        f"<td>{'RECONCILED' if item['reconciled'] else 'DISCREPANCY'}</td></tr>"
        for item in reconciliation["items"]
    ) or "<tr><td colspan='6'>No distribution stock recorded yet.</td></tr>"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Phase 3: Distribution &amp; Fulfillment (PR 1.39)</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem; color: #1f2937; background: #f8fafc; }}
    header {{ margin-bottom: 1.5rem; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(155px, 1fr)); gap: 1rem; margin-bottom: 1.5rem; }}
    .card {{ background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 1rem; }}
    .card strong {{ display: block; font-size: 1.35rem; margin-top: 0.25rem; }}
    table {{ width: 100%; border-collapse: collapse; background: #ffffff; border: 1px solid #cbd5e1; margin-bottom: 1.5rem; }}
    th, td {{ text-align: left; padding: 0.6rem 0.75rem; border-bottom: 1px solid #e2e8f0; }}
    th {{ background: #f1f5f9; }}
  </style>
</head>
<body>
  <header>
    <h1>Phase 3 — Distribution &amp; Fulfillment (PR 1.39)</h1>
    <p>Unified operations view for PR 10 (Sessions &amp; Capacity), PR 11 (Templates &amp; Atomic Allocation), PR 12 (Idempotent Fulfillment &amp; Manifests), and PR 13 (Conditional Delivery &amp; Food Rescue).</p>
  </header>
  <section class="cards" aria-label="Phase 3 summary metrics">
    <div class="card"><span>Inventory Status</span><strong>{"RECONCILED" if report["reconciled"] else "CHECK"}</strong></div>
    <div class="card"><span>Sessions</span><strong>{report["session_count"]}</strong></div>
    <div class="card"><span>Appointments</span><strong>{report["appointment_count"]}</strong></div>
    <div class="card"><span>Allocations</span><strong>{report["allocation_count"]}</strong></div>
    <div class="card"><span>Fulfillments</span><strong>{report["fulfillment_count"]}</strong></div>
    <div class="card"><span>Deliveries</span><strong>{report["delivery_count"]}</strong></div>
    <div class="card"><span>Food Rescues</span><strong>{report["food_rescue_count"]}</strong></div>
  </section>
  <section>
    <h2>Phase 3 Governance Controls</h2>
    <table>
      <thead><tr><th>Control ID</th><th>Requirement</th><th>Status</th></tr></thead>
      <tbody>{control_rows}</tbody>
    </table>
  </section>
  <section>
    <h2>Distribution Stock Reconciliation</h2>
    <table>
      <thead><tr><th>SKU</th><th>Item</th><th>On-Hand</th><th>Reserved</th><th>Available</th><th>Reconciliation</th></tr></thead>
      <tbody>{stock_rows}</tbody>
    </table>
  </section>
</body>
</html>
"""
    return HTMLResponse(content=html)
