"""PR 1.37 (PR 08) — FastAPI routes for donation receiving and inventory posting."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.donation_receiving import (
    DonationReceivingError,
    DonationReceivingService,
)
from app.inventory_ledger import InventoryLedgerService


class DonationLineInput(BaseModel):
    item_id: str = ""
    item_name: str
    sku: str = ""
    category: str = "pantry"
    unit: str
    location: str = "Main Pantry"
    quantity: int = Field(..., gt=0)
    condition: str = "good"
    restrictions: str = ""
    lot_number: str = ""
    min_threshold: int = 0


class CreateReceiptRequest(BaseModel):
    donor_name: str
    donor_source: str
    received_date: str = ""
    receiver: str
    restrictions: str = ""
    items: list[DonationLineInput]


class LineDecisionInput(BaseModel):
    line_id: str
    accepted_qty: int = Field(..., ge=0)
    rejected_qty: int | None = Field(default=None, ge=0)
    reason: str = ""


class InspectReceiptRequest(BaseModel):
    inspector: str
    decisions: list[LineDecisionInput]


class PostReceiptRequest(BaseModel):
    actor: str
    idempotency_key: str


class LinkDistributionRequest(BaseModel):
    line_id: str
    distribution_id: str
    actor: str = "pantry_staff"


class AcknowledgeReceiptRequest(BaseModel):
    approved: bool
    approver: str


class MonetaryDonationRequest(BaseModel):
    donor_name: str
    donor_source: str = "direct"
    received_date: str = ""
    amount_cents: int = Field(..., gt=0)
    currency: str = "USD"
    payment_method: str = "check"
    purpose_restriction: str = ""
    recorded_by: str


def create_donation_receiving_router(
    ledger: InventoryLedgerService,
) -> tuple[APIRouter, DonationReceivingService]:
    service = DonationReceivingService(ledger)
    router = APIRouter(
        prefix="/api/v1/donation-receiving",
        tags=["donation-receiving-pr08"],
    )

    @router.post("/receipts", status_code=201)
    def create_receipt(req: CreateReceiptRequest) -> dict[str, Any]:
        try:
            receipt = service.create_receipt(
                donor_name=req.donor_name,
                donor_source=req.donor_source,
                received_date=req.received_date,
                receiver=req.receiver,
                restrictions=req.restrictions,
                items=[item.model_dump() for item in req.items],
            )
            return receipt.to_dict()
        except DonationReceivingError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.get("/receipts")
    def list_receipts(status: str | None = Query(default=None)) -> dict[str, Any]:
        receipts = service.list_receipts(status=status)
        return {
            "count": len(receipts),
            "receipts": [r.to_dict() for r in receipts],
        }

    @router.get("/receipts/{receipt_id}")
    def get_receipt(receipt_id: str) -> dict[str, Any]:
        try:
            return service.get_receipt(receipt_id).to_dict()
        except DonationReceivingError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.post("/receipts/{receipt_id}/inspect")
    def inspect_receipt(
        receipt_id: str, req: InspectReceiptRequest
    ) -> dict[str, Any]:
        try:
            decisions = []
            for d in req.decisions:
                payload: dict[str, Any] = {
                    "line_id": d.line_id,
                    "accepted_qty": d.accepted_qty,
                    "reason": d.reason,
                }
                if d.rejected_qty is not None:
                    payload["rejected_qty"] = d.rejected_qty
                decisions.append(payload)
            receipt = service.inspect_and_decide(
                receipt_id,
                inspector=req.inspector,
                decisions=decisions,
            )
            return receipt.to_dict()
        except DonationReceivingError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.post("/receipts/{receipt_id}/post")
    def post_receipt(receipt_id: str, req: PostReceiptRequest) -> dict[str, Any]:
        try:
            return service.post_to_inventory(
                receipt_id,
                actor=req.actor,
                idempotency_key=req.idempotency_key,
            )
        except DonationReceivingError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.post("/receipts/{receipt_id}/link-distribution")
    def link_distribution(
        receipt_id: str, req: LinkDistributionRequest
    ) -> dict[str, Any]:
        try:
            receipt = service.link_distribution(
                receipt_id,
                line_id=req.line_id,
                distribution_id=req.distribution_id,
                actor=req.actor,
            )
            return receipt.to_dict()
        except DonationReceivingError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.post("/receipts/{receipt_id}/acknowledge")
    def acknowledge_receipt(
        receipt_id: str, req: AcknowledgeReceiptRequest
    ) -> dict[str, Any]:
        try:
            receipt = service.approve_and_generate_acknowledgement(
                receipt_id,
                approved=req.approved,
                approver=req.approver,
            )
            return receipt.to_dict()
        except DonationReceivingError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.post("/monetary", status_code=201)
    def record_monetary(req: MonetaryDonationRequest) -> dict[str, Any]:
        try:
            record = service.record_monetary_donation(
                donor_name=req.donor_name,
                donor_source=req.donor_source,
                received_date=req.received_date,
                amount_cents=req.amount_cents,
                currency=req.currency,
                payment_method=req.payment_method,
                purpose_restriction=req.purpose_restriction,
                recorded_by=req.recorded_by,
            )
            return record.to_dict()
        except DonationReceivingError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.get("/monetary")
    def list_monetary() -> dict[str, Any]:
        records = service.list_monetary_donations()
        return {
            "count": len(records),
            "accounting_grade": False,
            "records": [r.to_dict() for r in records],
        }

    @router.get("/reconcile")
    def reconcile() -> dict[str, Any]:
        return service.reconcile()

    return router, service
