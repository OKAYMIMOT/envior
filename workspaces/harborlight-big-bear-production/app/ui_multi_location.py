"""PR 1.18 (8.3 Multi-location): Civic pantry UI view for multi-location inventory, transfers, and permissions."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.multi_location import MultiLocationService, multi_location_service


def create_multi_location_ui_router(service: MultiLocationService | None = None) -> APIRouter:
    svc = service or multi_location_service
    ui_router = APIRouter(tags=["multi-location-ui"])

    @ui_router.get("/ui/locations", response_class=HTMLResponse)
    def multi_location_ui() -> HTMLResponse:
        policy = svc.get_scope_policy()
        report = svc.get_location_report("director-1", "director")
        transfers = svc.list_transfers("director-1", "director")
        permissions = svc.list_permissions("director-1", "director")

        totals = report["totals"]
        reconciled = report["reconciliation"]["reconciled"]
        recon_badge = (
            "<span class='badge badge-ok'>Reconciled (0 discrepancies)</span>"
            if reconciled
            else "<span class='badge badge-warn'>Discrepancy Detected</span>"
        )

        loc_rows = "".join(
            f"<tr>"
            f"<td><code>{html.escape(loc['code'])}</code></td>"
            f"<td>{html.escape(loc['name'])}</td>"
            f"<td>{html.escape(loc['location_type'])}</td>"
            f"<td><span class='badge {'badge-ok' if loc['status'] == 'active' else 'badge-warn'}'>{html.escape(loc['status'])}</span></td>"
            f"<td>{loc['sku_count']}</td>"
            f"<td>{loc['on_hand']}</td>"
            f"<td>{loc['reserved']}</td>"
            f"<td>{loc['available']}</td>"
            f"<td>{'<span class=\"badge badge-warn\">' + str(loc['low_stock_count']) + '</span>' if loc['low_stock_count'] else '0'}</td>"
            f"</tr>"
            for loc in report["locations"]
        )

        transfer_rows = "".join(
            f"<tr>"
            f"<td><code>{html.escape(t.transfer_id)}</code></td>"
            f"<td>{html.escape(t.from_location_id)} &rarr; {html.escape(t.to_location_id)}</td>"
            f"<td><code>{html.escape(t.sku)}</code> ({html.escape(t.item_name)})</td>"
            f"<td>{t.quantity} {html.escape(t.unit)}</td>"
            f"<td><span class='badge {'badge-ok' if t.status.value == 'completed' else 'badge-warn'}'>{html.escape(t.status.value)}</span></td>"
            f"<td>{html.escape(t.requested_by)}</td>"
            f"</tr>"
            for t in transfers[:20]
        ) or "<tr><td colspan='6' class='muted'>No inter-location transfers recorded yet.</td></tr>"

        perm_rows = "".join(
            f"<tr>"
            f"<td><code>{html.escape(p['actor_id'])}</code></td>"
            f"<td>{html.escape(p['role'])}</td>"
            f"<td>{'Organization-wide' if p['org_wide'] else html.escape(', '.join(p['allowed_location_ids']) or 'None')}</td>"
            f"<td>{html.escape(p['assigned_by'])}</td>"
            f"</tr>"
            for p in permissions
        )

        page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Multi-Location Operations (PR 1.18)</title>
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
    header .scope {{ font-size: 0.9rem; opacity: 0.95; }}
    main {{ max-width: 1120px; margin: 1.25rem auto; padding: 0 1rem 2rem; display: grid; gap: 1.25rem; }}
    .callout {{
      background: var(--accent-soft);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.85rem 1rem;
      font-size: 0.92rem;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 1rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.15rem;
    }}
    .card h2 {{ margin: 0 0 0.75rem; font-size: 1.1rem; }}
    .kpi-label {{ color: var(--muted); font-size: 0.82rem; text-transform: uppercase; letter-spacing: 0.03em; }}
    .kpi-value {{ font-size: 1.5rem; font-weight: 700; margin-top: 0.25rem; color: var(--accent); }}
    .kpi-warn {{ color: var(--warn); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 0.55rem 0.65rem; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; }}
    .badge {{ display: inline-block; padding: 0.15rem 0.5rem; border-radius: 6px; font-size: 0.8rem; font-weight: 600; }}
    .badge-ok {{ background: var(--accent-soft); color: var(--accent); }}
    .badge-warn {{ background: var(--warn-soft); color: var(--warn); }}
    .muted {{ color: var(--muted); }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight Big Bear Food Pantry</h1>
      <div class="scope">PR 1.18 &middot; 8.3 Multi-Location Inventory, Transfers &amp; Permissions</div>
    </div>
    <div>{recon_badge}</div>
  </header>
  <main>
    <section class="callout" role="status">
      <strong>Single-Organization Pilot Policy ({html.escape(policy['deployment_scope'])}):</strong>
      {html.escape(policy['policy_note'])}
    </section>

    <section class="kpi-grid" aria-label="Multi-Location Summary">
      <div class="card">
        <div class="kpi-label">Active Locations</div>
        <div class="kpi-value">{policy['active_locations']}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Total On-Hand Units</div>
        <div class="kpi-value">{totals['on_hand']}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Total Available Units</div>
        <div class="kpi-value">{totals['available']}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Low-Stock Alerts</div>
        <div class="kpi-value {'kpi-warn' if totals['low_stock_items'] else ''}">{totals['low_stock_items']}</div>
      </div>
      <div class="card">
        <div class="kpi-label">In-Transit Transfers</div>
        <div class="kpi-value {'kpi-warn' if totals['in_transit_transfers'] else ''}">{totals['in_transit_transfers']}</div>
      </div>
    </section>

    <section class="card">
      <h2>Locations Directory &amp; Stock Summary</h2>
      <table>
        <thead>
          <tr>
            <th>Code</th><th>Location</th><th>Type</th><th>Status</th>
            <th>SKUs</th><th>On Hand</th><th>Reserved</th><th>Available</th><th>Low Stock</th>
          </tr>
        </thead>
        <tbody>{loc_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Inter-Location Transfer Log</h2>
      <table>
        <thead>
          <tr>
            <th>Transfer ID</th><th>Route</th><th>Item</th><th>Quantity</th><th>Status</th><th>Requested By</th>
          </tr>
        </thead>
        <tbody>{transfer_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Location-Scoped Permissions</h2>
      <table>
        <thead>
          <tr><th>Actor ID</th><th>Role</th><th>Authorized Locations</th><th>Assigned By</th></tr>
        </thead>
        <tbody>{perm_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
        return HTMLResponse(content=page)

    return ui_router


router = create_multi_location_ui_router()
