"""HTML UI view for PR 1.34 — Phase 2: Inventory, food safety, and donations."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.phase2_inventory_safety_donations import phase2_service


router = APIRouter(tags=["phase2-inventory-safety-donations-ui"])


@router.get("/ui/phase2-inventory-safety-donations", response_class=HTMLResponse)
def phase2_ui() -> HTMLResponse:
    report = phase2_service.get_readiness_report()
    reconciliation = phase2_service.reconcile_ledger()

    control_rows = "".join(
        f"<tr><td><code>{escape(c['id'])}</code></td>"
        f"<td>{escape(c['name'])}</td>"
        f"<td><strong>{escape(c['status'].upper())}</strong></td></tr>"
        for c in report["controls"]
    )
    balance_rows = "".join(
        f"<tr><td><code>{escape(b['sku'])}</code></td>"
        f"<td>{b['on_hand']}</td><td>{b['reserved']}</td><td>{b['available']}</td>"
        f"<td>{'RECONCILED' if b['reconciled'] else 'DISCREPANCY'}</td></tr>"
        for b in reconciliation["balances"]
    ) or "<tr><td colspan='5'>No stock lots recorded yet.</td></tr>"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Phase 2: Inventory, Food Safety &amp; Donations (PR 1.34)</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem; color: #1f2937; background: #f8fafc; }}
    header {{ margin-bottom: 1.5rem; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 1rem; margin-bottom: 1.5rem; }}
    .card {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 1rem; }}
    .card strong {{ display: block; font-size: 1.4rem; margin-top: 0.25rem; }}
    table {{ width: 100%; border-collapse: collapse; background: #ffffff; border: 1px solid #e2e8f0; margin-bottom: 1.5rem; }}
    th, td {{ text-align: left; padding: 0.6rem 0.75rem; border-bottom: 1px solid #e2e8f0; }}
    th {{ background: #f1f5f9; }}
  </style>
</head>
<body>
  <header>
    <h1>Phase 2 — Inventory, Food Safety &amp; Donations (PR 1.34)</h1>
    <p>Unified governance view for PR 06 (Ledger Integrity), PR 07 (Lots, FEFO &amp; Recalls), and PR 08 (Donation Posting).</p>
  </header>
  <section class="cards" aria-label="Phase 2 summary metrics">
    <div class="card"><span>Ledger Status</span><strong>{"RECONCILED" if report["reconciled"] else "CHECK"}</strong></div>
    <div class="card"><span>Active Lots</span><strong>{report["lot_count"]}</strong></div>
    <div class="card"><span>Donations Logged</span><strong>{report["donation_count"]}</strong></div>
    <div class="card"><span>Reservations</span><strong>{report["reservation_count"]}</strong></div>
    <div class="card"><span>Monetary Logs</span><strong>{report["monetary_donation_count"]}</strong></div>
  </section>
  <section>
    <h2>Phase 2 Governance Controls</h2>
    <table>
      <thead><tr><th>Control ID</th><th>Requirement</th><th>Status</th></tr></thead>
      <tbody>{control_rows}</tbody>
    </table>
  </section>
  <section>
    <h2>Canonical Inventory Reconciliation</h2>
    <table>
      <thead><tr><th>SKU</th><th>On-Hand</th><th>Reserved</th><th>Available</th><th>Reconciliation</th></tr></thead>
      <tbody>{balance_rows}</tbody>
    </table>
  </section>
</body>
</html>
"""
    return HTMLResponse(content=html)
