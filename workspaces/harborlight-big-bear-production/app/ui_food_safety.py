"""Operational UI view for Lot, Expiration, Food Safety, and Recall (PR 1.7 — 6.4)."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.food_safety import LotState, food_safety_service

router = APIRouter(tags=["food-safety-ui"])


def _render_food_safety_html() -> str:
    lots = food_safety_service.list_lots()
    recalls = food_safety_service.list_recalls()
    temp_logs = food_safety_service.list_temperature_logs()
    expiring_summary = food_safety_service.list_expiring_soon(within_days=7)
    expiring_lots = expiring_summary["lots"]

    available_count = sum(1 for l in lots if l.is_allocatable())
    held_count = sum(1 for l in lots if l.state == LotState.HELD)
    expired_count = sum(1 for l in lots if l.is_expired_as_of())
    recalled_count = sum(1 for l in lots if l.state == LotState.RECALLED)
    excursion_count = sum(1 for t in temp_logs if t.excursion)

    lot_rows = ""
    for lot in lots:
        d = lot.to_dict()
        batch_label = escape(d["batch_code"]) if d["batch_code"] else '<span class="muted">Unknown (not fabricated)</span>'
        expiry_label = (
            escape(d["expiration_date"] or d["best_by_date"])
            if not d["expiry_unknown"]
            else '<span class="muted">Unknown</span>'
        )
        state_val = escape(d["effective_state"])
        badge_cls = "badge-ok" if d["allocatable"] else "badge-warn"
        lot_rows += (
            "<tr>"
            f"<td><code>{escape(d['lot_id'])}</code></td>"
            f"<td>{escape(d['item_name'])} <span class='muted'>({escape(d['sku'])})</span></td>"
            f"<td>{batch_label}</td>"
            f"<td>{expiry_label}</td>"
            f"<td><span class='badge {badge_cls}'>{state_val}</span></td>"
            f"<td>{d['available_quantity']} / {d['quantity_on_hand']} {escape(d['unit'])}</td>"
            f"<td>{escape(d['storage_location'])}</td>"
            "</tr>"
        )
    if not lot_rows:
        lot_rows = "<tr><td colspan='7' class='muted'>No lots recorded yet.</td></tr>"

    recall_rows = ""
    for r in recalls:
        recall_rows += (
            "<tr>"
            f"<td><code>{escape(r.recall_id)}</code></td>"
            f"<td>{escape(r.reason)}</td>"
            f"<td>{len(r.impacted_lot_ids)} lots</td>"
            f"<td>{len(r.impacted_reservations)} active</td>"
            f"<td>{len(r.impacted_distributions)} distributed</td>"
            "</tr>"
        )
    if not recall_rows:
        recall_rows = "<tr><td colspan='5' class='muted'>No active recalls.</td></tr>"

    expiring_rows = ""
    for item in expiring_lots:
        exp_date = escape(item["expiration_date"] or item["best_by_date"] or "Unknown")
        expiring_rows += (
            "<tr>"
            f"<td><code>{escape(item['lot_id'])}</code></td>"
            f"<td>{escape(item['item_name'])} <span class='muted'>({escape(item['sku'])})</span></td>"
            f"<td>{exp_date}</td>"
            f"<td>{item['days_until_expiry']} days</td>"
            f"<td>{item['available_quantity']} {escape(item['unit'])}</td>"
            "</tr>"
        )
    if not expiring_rows:
        expiring_rows = "<tr><td colspan='5' class='muted'>No allocatable lots expiring within 7 days.</td></tr>"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Food Safety, Lots &amp; Recall (PR 1.7)</title>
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
      color: #fff;
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    main {{ max-width: 1120px; margin: 1.5rem auto; padding: 0 1rem; }}
    .metrics {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 1rem;
      margin-bottom: 1.25rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.25rem;
      margin-bottom: 1.25rem;
    }}
    .metric-val {{ font-size: 1.5rem; font-weight: 700; color: var(--accent); }}
    .metric-warn {{ color: var(--warn); }}
    .muted {{ color: var(--muted); font-size: 0.9rem; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 0.5rem; }}
    th, td {{ text-align: left; padding: 0.6rem 0.5rem; border-bottom: 1px solid var(--border); }}
    th {{ font-size: 0.85rem; color: var(--muted); text-transform: uppercase; }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.5rem;
      border-radius: 6px;
      font-size: 0.8rem;
      font-weight: 600;
    }}
    .badge-ok {{ background: var(--accent-soft); color: var(--accent); }}
    .badge-warn {{ background: var(--warn-soft); color: var(--warn); }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <span>PR 07 (PR 1.36) &middot; Lots, Expiration, Quarantine &amp; Recall</span>
  </header>
  <main>
    <section class="metrics">
      <div class="card"><div class="muted">Allocatable Lots</div><div class="metric-val">{available_count}</div></div>
      <div class="card"><div class="muted">Held / Quarantined</div><div class="metric-val metric-warn">{held_count}</div></div>
      <div class="card"><div class="muted">Expired</div><div class="metric-val metric-warn">{expired_count}</div></div>
      <div class="card"><div class="muted">Recalled</div><div class="metric-val metric-warn">{recalled_count}</div></div>
      <div class="card"><div class="muted">Temp Excursions</div><div class="metric-val metric-warn">{excursion_count}</div></div>
    </section>

    <section class="card">
      <h2>Lot Inventory &amp; Food Safety Status</h2>
      <p class="muted">Held, expired, recalled, and disposed lots are blocked from reservation and distribution at every API boundary.</p>
      <table>
        <thead>
          <tr>
            <th>Lot ID</th>
            <th>Item (SKU)</th>
            <th>Batch Code</th>
            <th>Expiry / Best-By</th>
            <th>State</th>
            <th>Available / On-Hand</th>
            <th>Location</th>
          </tr>
        </thead>
        <tbody>{lot_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Expiring Soon (7-Day FEFO Watch)</h2>
      <p class="muted">Ordered by earliest expiry. Lots with unknown expiry dates ({expiring_summary['unknown_expiry_available_count']}) are tracked separately and never fabricated.</p>
      <table>
        <thead>
          <tr>
            <th>Lot ID</th>
            <th>Item (SKU)</th>
            <th>Expiry / Best-By</th>
            <th>Days Left</th>
            <th>Available</th>
          </tr>
        </thead>
        <tbody>{expiring_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Recall Traceability Register</h2>
      <table>
        <thead>
          <tr>
            <th>Recall ID</th>
            <th>Reason</th>
            <th>Impacted Lots</th>
            <th>Active Reservations</th>
            <th>Past Distributions</th>
          </tr>
        </thead>
        <tbody>{recall_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""


@router.get("/ui/food-safety", response_class=HTMLResponse)
def food_safety_ui() -> HTMLResponse:
    return HTMLResponse(content=_render_food_safety_html())
