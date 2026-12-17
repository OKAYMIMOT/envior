"""Operational UI view for PR 1.38 — PR 09 Purchasing, suppliers, and restocking."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.purchasing_restocking import (
    FINANCE_BOUNDARY_POLICY,
    purchasing_restocking_service,
)

router = APIRouter(tags=["purchasing-restocking-ui-pr1.38"])


@router.get("/ui/purchasing", response_class=HTMLResponse)
def purchasing_restocking_ui() -> HTMLResponse:
    status_data = purchasing_restocking_service.get_status()
    metrics = status_data["metrics"]
    suppliers = purchasing_restocking_service.list_suppliers()
    suggestions = purchasing_restocking_service.get_reorder_suggestions()
    orders = purchasing_restocking_service.list_purchase_orders()

    gate_label = (
        "Discovery Confirmed · Enabled"
        if status_data["purchasing_enabled"]
        else "Disabled · Pending Discovery Confirmation"
    )
    gate_badge_class = "badge-ok" if status_data["purchasing_enabled"] else "badge-warn"

    supplier_rows = "".join(
        f"<tr>"
        f"<td><code>{escape(s.supplier_id)}</code></td>"
        f"<td>{escape(s.name)}</td>"
        f"<td>{escape(s.contact_name or '—')}</td>"
        f"<td>{escape(', '.join(s.categories) or '—')}</td>"
        f"<td>{s.lead_time_days}d</td>"
        f"<td><span class='badge {'badge-ok' if s.active else 'badge-warn'}'>"
        f"{'Active' if s.active else 'Inactive'}</span></td>"
        f"</tr>"
        for s in suppliers
    ) or "<tr><td colspan='6'>No suppliers configured.</td></tr>"

    suggestion_rows = "".join(
        f"<tr>"
        f"<td><code>{escape(item['item_code'])}</code></td>"
        f"<td>{escape(item['item_name'])}</td>"
        f"<td>{item['current_on_hand']} {escape(item['unit'])}</td>"
        f"<td>{item['min_level']} / {item['target_level']}</td>"
        f"<td><strong>{item['suggested_order_qty']}</strong> {escape(item['unit'])}</td>"
        f"<td><span class='badge badge-warn'>Advisory Only · Authorization Required</span></td>"
        f"</tr>"
        for item in suggestions
    ) or "<tr><td colspan='6'>All monitored items are at or above configured minimum levels.</td></tr>"

    order_rows = "".join(
        f"<tr>"
        f"<td><code>{escape(po.po_id)}</code></td>"
        f"<td>{escape(po.supplier_name)}</td>"
        f"<td><span class='badge badge-ok'>{escape(po.status.value)}</span></td>"
        f"<td>{escape(po.approved_by or 'Pending')}</td>"
        f"<td><code>{escape(po.invoice_reference or '—')}</code></td>"
        f"<td>{'Posted (' + escape(po.posted_by or '') + ')' if po.posted_at else 'Not Posted'}</td>"
        f"</tr>"
        for po in orders
    ) or "<tr><td colspan='6'>No purchase orders recorded yet.</td></tr>"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight · Purchasing, Suppliers &amp; Restocking (PR 1.38)</title>
  <style>
    :root {{
      --bg: #f6f7f5;
      --surface: #ffffff;
      --border: #d8dfd6;
      --text: #1c241e;
      --muted: #526157;
      --accent: #1f5c3a;
      --accent-soft: #e6f2eb;
      --warn: #9a5b00;
      --warn-soft: #fff5e5;
    }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      line-height: 1.5;
      background: var(--bg);
      color: var(--text);
    }}
    header {{
      background: var(--accent);
      color: #ffffff;
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 0.75rem;
    }}
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    main {{ max-width: 1120px; margin: 1.25rem auto; padding: 0 1rem 2rem; display: grid; gap: 1.25rem; }}
    .banner {{
      background: var(--warn-soft);
      border: 1px solid var(--warn);
      border-radius: 6px;
      padding: 0.85rem 1rem;
      color: var(--text);
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 0.9rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.25rem;
    }}
    .card h2 {{ margin: 0 0 0.75rem; font-size: 1.1rem; }}
    .kpi-label {{ font-size: 0.85rem; color: var(--muted); }}
    .kpi-value {{ font-size: 1.5rem; font-weight: 700; color: var(--accent); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 0.55rem 0.65rem; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.55rem;
      border-radius: 999px;
      font-size: 0.8rem;
      font-weight: 600;
    }}
    .badge-ok {{ background: var(--accent-soft); color: var(--accent); }}
    .badge-warn {{ background: var(--warn-soft); color: var(--warn); }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear · PR 1.38 · PR 09 Purchasing, Suppliers &amp; Restocking (Conditional)</h1>
    <span class="badge {gate_badge_class}">{escape(gate_label)}</span>
  </header>
  <main>
    <section class="banner">
      <strong>Finance Boundary &amp; Authorization Policy:</strong>
      {escape(FINANCE_BOUNDARY_POLICY["summary"])}
      Automatic purchasing is disabled; every purchase order requires explicit human authorization.
    </section>

    <section class="kpi-grid">
      <div class="card"><div class="kpi-label">Active Suppliers</div><div class="kpi-value">{metrics["active_suppliers"]}</div></div>
      <div class="card"><div class="kpi-label">Open Purchase Orders</div><div class="kpi-value">{metrics["open_purchase_orders"]}</div></div>
      <div class="card"><div class="kpi-label">Pending Approval</div><div class="kpi-value">{metrics["pending_approval_orders"]}</div></div>
      <div class="card"><div class="kpi-label">One-Time Stock Postings</div><div class="kpi-value">{metrics["posted_stock_records"]}</div></div>
      <div class="card"><div class="kpi-label">Advisory Reorder Alerts</div><div class="kpi-value">{metrics["advisory_reorder_alerts"]}</div></div>
    </section>

    <section class="card">
      <h2>Advisory Reorder Suggestions (Configurable Minimum Levels)</h2>
      <table>
        <thead>
          <tr><th>Item Code</th><th>Item</th><th>On Hand</th><th>Min / Target</th><th>Suggested Qty</th><th>Policy</th></tr>
        </thead>
        <tbody>{suggestion_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Supplier Directory</h2>
      <table>
        <thead>
          <tr><th>Supplier ID</th><th>Name</th><th>Contact</th><th>Categories</th><th>Lead Time</th><th>Status</th></tr>
        </thead>
        <tbody>{supplier_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Traceable Purchase &amp; Receiving History</h2>
      <table>
        <thead>
          <tr><th>PO ID</th><th>Supplier</th><th>Status</th><th>Approved By</th><th>Invoice Ref</th><th>Stock Posting</th></tr>
        </thead>
        <tbody>{order_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=html)
