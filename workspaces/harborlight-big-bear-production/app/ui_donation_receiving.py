"""PR 1.37 (PR 08) — HTML UI view for Donation Receiving and Inventory Posting."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.donation_receiving import (
    MONETARY_FINANCE_BOUNDARY_NOTICE,
    DonationReceivingService,
)


def create_donation_receiving_ui_router(
    service: DonationReceivingService,
) -> APIRouter:
    router = APIRouter(tags=["donation-receiving-ui"])

    @router.get("/ui/donation-receiving", response_class=HTMLResponse)
    def donation_receiving_ui() -> HTMLResponse:
        receipts = service.list_receipts()
        monetary = service.list_monetary_donations()
        recon = service.reconcile()

        receipt_rows = "".join(
            "<tr>"
            f"<td><code>{escape(r.receipt_id)}</code></td>"
            f"<td>{escape(r.donor_name)} ({escape(r.donor_source)})</td>"
            f"<td>{escape(r.received_date)}</td>"
            f"<td>{escape(r.receiver)}</td>"
            f"<td><strong>{escape(r.status.value)}</strong></td>"
            f"<td>{sum(l.accepted_qty for l in r.lines)} / {sum(l.received_qty for l in r.lines)}</td>"
            f"<td>{sum(l.rejected_qty for l in r.lines)}</td>"
            "</tr>"
            for r in receipts
        ) or "<tr><td colspan='7'>No donation receipts recorded yet.</td></tr>"

        recon_badge = "RECONCILED" if recon["reconciled"] else "DISCREPANCY DETECTED"

        html = (
            "<!DOCTYPE html>"
            "<html lang='en'><head><meta charset='utf-8'/>"
            "<title>Harborlight Donation Receiving &amp; Inventory Posting (PR 08)</title>"
            "<style>"
            "body{font-family:system-ui,-apple-system,sans-serif;margin:24px;color:#1f2937;background:#f8fafc;}"
            "h1,h2{color:#0f172a;}"
            ".card{background:#fff;border:1px solid #cbd5e1;border-radius:8px;padding:16px;margin-bottom:16px;}"
            ".notice{background:#fef3c7;border:1px solid #f59e0b;border-radius:6px;padding:12px;margin-bottom:16px;}"
            "table{width:100%;border-collapse:collapse;}"
            "th,td{border:1px solid #e2e8f0;padding:8px;text-align:left;}"
            "th{background:#f1f5f9;}"
            "</style></head><body>"
            "<h1>Donation Receiving &amp; Inventory Posting (PR 08)</h1>"
            f"<div class='card'><strong>Ledger Reconciliation:</strong> {escape(recon_badge)} "
            f"| Receipts: {recon['receipts_count']} "
            f"| Posted Qty: {recon['total_posted_qty']} "
            f"| Rejected Qty: {recon['total_rejected_qty']} "
            f"| Operational Monetary Logs: {len(monetary)}</div>"
            f"<div class='notice'><strong>Finance Boundary:</strong> {escape(MONETARY_FINANCE_BOUNDARY_NOTICE)}</div>"
            "<div class='card'><h2>In-Kind Donation Receipts</h2>"
            "<table><thead><tr>"
            "<th>Receipt ID</th><th>Donor / Source</th><th>Date</th>"
            "<th>Receiver</th><th>Status</th><th>Accepted / Received</th><th>Rejected</th>"
            f"</tr></thead><tbody>{receipt_rows}</tbody></table></div>"
            "</body></html>"
        )
        return HTMLResponse(content=html)

    return router
