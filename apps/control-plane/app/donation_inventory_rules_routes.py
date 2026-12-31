"""PR 1.16 — Donation and inventory rules API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.donation_inventory_rules_engine import donation_inventory_rules_engine

router = APIRouter(
    prefix="/api/v1/donation-inventory-rules",
    tags=["donation-inventory-rules"],
)


class CreateDonationItemRequest(BaseModel):
    organization_id: str = Field(..., description="Tenant organization identifier.")
    source_system: str = Field(
        default="movingon", description="Source system (e.g. movingon, direct_portal)."
    )
    item_name: str = Field(..., description="Human-readable item name.")
    category: str = Field(default="general", description="Resource category.")
    submitted_qty: int = Field(..., gt=0, description="Submitted quantity (NOT accepted stock).")
    actor: str = Field(default="intake-system", description="Actor recording the submission.")
    notes: str = Field(default="", description="Optional submission notes.")


class PlanPickupRequest(BaseModel):
    actor: str = Field(default="dispatcher")
    notes: str = Field(default="")


class RecordCollectionRequest(BaseModel):
    collected_qty: int = Field(..., gt=0)
    actor: str = Field(default="driver")
    notes: str = Field(default="")


class RecordReceiptRequest(BaseModel):
    received_qty: int = Field(..., gt=0)
    actor: str = Field(default="warehouse-receiver")
    notes: str = Field(default="")


class InspectAndAcceptRequest(BaseModel):
    accepted_qty: int = Field(default=0, ge=0)
    rejected_qty: int = Field(default=0, ge=0)
    damaged_qty: int = Field(default=0, ge=0)
    actor: str = Field(default="inspector")
    notes: str = Field(default="")


class RecordInventoryEventRequest(BaseModel):
    event_type: str = Field(..., description="One of: damage, transfer, distribution.")
    quantity: int = Field(..., gt=0)
    actor: str = Field(default="ops-staff")
    notes: str = Field(default="")


class EvaluateTransitionRequest(BaseModel):
    current_stage: str
    proposed_action: str
    quantity: int = Field(default=1, ge=0)
    available_inventory_qty: int = Field(default=0, ge=0)
    received_qty: int = Field(default=0, ge=0)


@router.get("/summary")
def get_donation_inventory_summary() -> dict[str, Any]:
    return donation_inventory_rules_engine.summary()


@router.get("/rules")
def list_donation_inventory_rules() -> dict[str, Any]:
    rules = donation_inventory_rules_engine.list_rules()
    return {"rules": rules, "count": len(rules)}


@router.get("/items")
def list_donation_inventory_items() -> dict[str, Any]:
    items = donation_inventory_rules_engine.list_items()
    return {"items": items, "count": len(items)}


@router.get("/items/{item_id}/history")
def get_donation_item_history(item_id: str) -> dict[str, Any]:
    try:
        return donation_inventory_rules_engine.get_item_history(item_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/items")
def create_donation_item(req: CreateDonationItemRequest) -> dict[str, Any]:
    try:
        return donation_inventory_rules_engine.create_donation_item(
            organization_id=req.organization_id,
            source_system=req.source_system,
            item_name=req.item_name,
            category=req.category,
            submitted_qty=req.submitted_qty,
            actor=req.actor,
            notes=req.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/items/{item_id}/plan-pickup")
def plan_pickup(item_id: str, req: PlanPickupRequest) -> dict[str, Any]:
    try:
        return donation_inventory_rules_engine.plan_pickup(
            item_id, actor=req.actor, notes=req.notes
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/items/{item_id}/collect")
def record_collection(item_id: str, req: RecordCollectionRequest) -> dict[str, Any]:
    try:
        return donation_inventory_rules_engine.record_collection(
            item_id,
            collected_qty=req.collected_qty,
            actor=req.actor,
            notes=req.notes,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/items/{item_id}/receive")
def record_receipt(item_id: str, req: RecordReceiptRequest) -> dict[str, Any]:
    try:
        return donation_inventory_rules_engine.record_receipt(
            item_id,
            received_qty=req.received_qty,
            actor=req.actor,
            notes=req.notes,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/items/{item_id}/inspect")
def inspect_and_accept(item_id: str, req: InspectAndAcceptRequest) -> dict[str, Any]:
    try:
        return donation_inventory_rules_engine.inspect_and_accept(
            item_id,
            accepted_qty=req.accepted_qty,
            rejected_qty=req.rejected_qty,
            damaged_qty=req.damaged_qty,
            actor=req.actor,
            notes=req.notes,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/items/{item_id}/events")
def record_inventory_event(item_id: str, req: RecordInventoryEventRequest) -> dict[str, Any]:
    try:
        return donation_inventory_rules_engine.record_inventory_event(
            item_id,
            event_type=req.event_type,
            quantity=req.quantity,
            actor=req.actor,
            notes=req.notes,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/evaluate-transition")
def evaluate_transition(req: EvaluateTransitionRequest) -> dict[str, Any]:
    return donation_inventory_rules_engine.evaluate_transition(
        current_stage=req.current_stage,
        proposed_action=req.proposed_action,
        quantity=req.quantity,
        available_inventory_qty=req.available_inventory_qty,
        received_qty=req.received_qty,
    )
