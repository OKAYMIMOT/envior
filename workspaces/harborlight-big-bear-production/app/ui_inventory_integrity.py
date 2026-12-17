"""Operational UI for PR 1.35 (PR 06 — Inventory ledger and transaction integrity)."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.inventory_integrity import InventoryIntegrityService


def _render_integrity_ui(service: InventoryIntegrityService) -> str:
    audit = service.audit_integrity()
    meta = service.get_metadata()

    status_badge = (
        '<span class="badge badge-ok">INTEGRITY PASS</span>'
        if audit["integrity_passed"]
        else '<span class="badge badge-warn">INTEGRITY VIOLATION</span>'
    )

    check_rows = ""
    for check_name, passed in audit["checks"].items():
        badge = (
            '<span class="badge badge-ok">PASS</span>'
            if passed
            else '<span class="badge badge-warn">FAIL</span>'
        )
        label = check_name.replace("_", " ").title()
        check_rows += f"<tr><td>{escape(label)}</td><td>{badge}</td></tr>"

    alert_rows = ""
    for item in meta["low_stock_alerts"]:
        alert_rows += (
            "<tr>"
            f"<td><code>{escape(item['sku'])}</code></td>"
            f"<td>{escape(item['name'])}</td>"
            f"<td>{escape(item['location'])}</td>"
            f"<td><strong>{item['available']}</strong> {escape(item['unit'])}</td>"
            f"<td>{item['min_threshold']}</td>"
            "</tr>"
        )
    if not alert_rows:
        alert_rows = (
            '<tr><td colspan="5" class="muted">No low-stock threshold alerts.</td></tr>'
        )

    movement_tags = " ".join(
        f"<code>{escape(mt)}</code>" for mt in meta["movement_types"]
    )
    reason_tags = " ".join(
        f"<code>{escape(rc)}</code>" for rc in meta["reason_codes"]
    )

    summary = audit["summary"]
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear — Inventory Transaction Integrity (PR 1.35)</title>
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
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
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
    header a {{ color: #ffffff; text-decoration: underline; font-size: 0.9rem; }}
    main {{ max-width: 1180px; margin: 1.25rem auto; padding: 0 1rem 2rem; display: grid; gap: 1.25rem; }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.15rem;
    }}
    .card h2 {{ margin: 0 0 0.75rem; font-size: 1.1rem; }}
    .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 0.75rem; }}
    .stat {{ background: var(--bg); border: 1px solid var(--border); border-radius: 8px; padding: 0.75rem; }}
    .stat-label {{ font-size: 0.8rem; color: var(--muted); }}
    .stat-value {{ font-size: 1.3rem; font-weight: 700; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 0.55rem 0.6rem; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; }}
    .badge {{ display: inline-block; padding: 0.15rem 0.55rem; border-radius: 6px; font-size: 0.8rem; font-weight: 600; }}
    .badge-ok {{ background: var(--accent-soft); color: var(--accent); }}
    .badge-warn {{ background: var(--warn-soft); color: var(--warn); }}
    .muted {{ color: var(--muted); }}
    code {{ background: var(--bg); padding: 0.1rem 0.35rem; border-radius: 4px; font-size: 0.85rem; }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <div>
      <span>PR 1.35 &middot; PR 06 Inventory Ledger &amp; Transaction Integrity</span>
      &nbsp;&middot;&nbsp;
      <a href="/ui/inventory">Ledger Balances</a>
    </div>
  </header>
  <main>
    <section class="card" aria-label="Integrity Summary">
      <h2>Transaction Integrity Status {status_badge}</h2>
      <div class="stats">
        <div class="stat"><div class="stat-label">Tracked Items</div><div class="stat-value">{summary['total_items']}</div></div>
        <div class="stat"><div class="stat-label">Ledger Movements</div><div class="stat-value">{summary['total_movements']}</div></div>
        <div class="stat"><div class="stat-label">Idempotency Keys</div><div class="stat-value">{summary['idempotency_keys_tracked']}</div></div>
        <div class="stat"><div class="stat-label">Discrepancies</div><div class="stat-value">{summary['reconciliation_discrepancies']}</div></div>
      </div>
    </section>
    <section class="card" aria-label="Integrity Invariant Checks">
      <h2>ACID &amp; Ledger Invariant Checks</h2>
      <table>
        <thead><tr><th>Invariant</th><th>Status</th></tr></thead>
        <tbody>{check_rows}</tbody>
      </table>
    </section>
    <section class="card" aria-label="Low Stock Alerts">
      <h2>Low-Stock Threshold Alerts ({meta['low_stock_count']})</h2>
      <table>
        <thead><tr><th>SKU</th><th>Item</th><th>Location</th><th>Available</th><th>Min Threshold</th></tr></thead>
        <tbody>{alert_rows}</tbody>
      </table>
    </section>
    <section class="card" aria-label="Canonical Taxonomy">
      <h2>Canonical Movement Types &amp; Reason Codes</h2>
      <p><strong>Movement Types:</strong> {movement_tags}</p>
      <p><strong>Reason Codes:</strong> {reason_tags}</p>
    </section>
  </main>
</body>
</html>"""


def create_inventory_integrity_ui_router(service: InventoryIntegrityService) -> APIRouter:
    router = APIRouter(tags=["inventory-integrity-ui-pr1.35"])

    @router.get("/ui/inventory/integrity", response_class=HTMLResponse)
    def inventory_integrity_ui() -> HTMLResponse:
        return HTMLResponse(content=_render_integrity_ui(service))

    return router
