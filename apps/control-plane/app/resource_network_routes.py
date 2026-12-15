"""Live FastAPI router for Phase 5 — Resource Distribution & Nonprofit Network (PR 1.5)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.resource_network_engine import get_resource_network_engine

router = APIRouter(prefix="/api/v1/resource-network", tags=["resource-network"])


class ResourceCreatePayload(BaseModel):
    tenant_id: str = "org-harborlight-demo"
    name: str
    kind: str = "lot"  # "lot" | "asset"
    category: str
    unit: str = "units"
    storage_location: str = "Main Warehouse"
    condition: str = "good"
    quantity_total: int = Field(ge=0)
    serial_number: str | None = None
    expiration_date: str | None = None
    geography: str = "metro-north"
    restrictions: list[str] = Field(default_factory=list)
    estimated_market_value: float = 0.0
    recorded_contribution_value: float = 0.0
    source_donation_id: str | None = None
    actor: str = "staff"


class ResourceReconcilePayload(BaseModel):
    tenant_id: str = "org-harborlight-demo"
    actual_total: int = Field(ge=0)
    reason: str
    actor: str = "staff"


class NeedCreatePayload(BaseModel):
    tenant_id: str = "org-harborlight-demo"
    title: str
    category: str
    quantity_needed: int = Field(ge=1)
    min_condition: str = "fair"
    geography: str = "metro-north"
    restrictions: list[str] = Field(default_factory=list)
    households_count: int = Field(default=1, ge=1)
    urgency: str = "normal"
    actor: str = "staff"


class ApproveMatchPayload(BaseModel):
    tenant_id: str = "org-harborlight-demo"
    approver: str


class PartnerRegisterPayload(BaseModel):
    org_a: str = "org-harborlight-demo"
    org_b: str
    org_b_name: str
    shared_categories: list[str] = Field(default_factory=list)
    actor: str = "admin"


class TransferProposePayload(BaseModel):
    from_org: str = "org-harborlight-demo"
    to_org: str
    resource_id: str
    quantity: int = Field(ge=1)
    actor: str = "staff"


class TransferApprovePayload(BaseModel):
    from_org: str = "org-harborlight-demo"
    approver: str


class TransferReceiptPayload(BaseModel):
    to_org: str
    receiver: str
    notes: str = ""


class DeliveryCreatePayload(BaseModel):
    tenant_id: str = "org-harborlight-demo"
    assignment_type: str = "delivery"
    reference_id: str
    driver_name: str
    scheduled_window: str
    destination: str
    manifest_items: list[dict[str, Any]] = Field(default_factory=list)
    actor: str = "dispatcher"


class DeliveryStatusPayload(BaseModel):
    tenant_id: str = "org-harborlight-demo"
    status: str
    actor: str
    evidence: str | None = None
    failure_reason: str | None = None
    new_window: str | None = None


@router.get("/snapshot")
def get_network_snapshot(tenant_id: str = Query(default="org-harborlight-demo")) -> dict[str, Any]:
    """Return full tenant-scoped snapshot for the Resource Distribution & Nonprofit Network UI."""
    return get_resource_network_engine().get_snapshot(tenant_id=tenant_id)


@router.post("/resources", status_code=status.HTTP_201_CREATED)
def create_resource(payload: ResourceCreatePayload) -> dict[str, Any]:
    try:
        rec = get_resource_network_engine().create_resource(**payload.model_dump())
        return rec.to_dict()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/resources/{resource_id}/reconcile")
def reconcile_resource(resource_id: str, payload: ResourceReconcilePayload) -> dict[str, Any]:
    try:
        rec = get_resource_network_engine().reconcile_resource(
            tenant_id=payload.tenant_id,
            resource_id=resource_id,
            actual_total=payload.actual_total,
            reason=payload.reason,
            actor=payload.actor,
        )
        return rec.to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/needs", status_code=status.HTTP_201_CREATED)
def create_need_and_match(payload: NeedCreatePayload) -> dict[str, Any]:
    engine = get_resource_network_engine()
    try:
        need = engine.create_need(**payload.model_dump())
        matches = engine.recommend_matches(payload.tenant_id, need.id)
        return {"need": need.to_dict(), "recommendations": [m.to_dict() for m in matches]}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/matches/{match_id}/approve")
def approve_match(match_id: str, payload: ApproveMatchPayload) -> dict[str, Any]:
    try:
        rec = get_resource_network_engine().approve_match(
            tenant_id=payload.tenant_id,
            match_id=match_id,
            approver=payload.approver,
        )
        return rec.to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/partners", status_code=status.HTTP_201_CREATED)
def register_partner(payload: PartnerRegisterPayload) -> dict[str, Any]:
    rel = get_resource_network_engine().register_partner(**payload.model_dump())
    return rel.to_dict()


@router.post("/transfers", status_code=status.HTTP_201_CREATED)
def propose_transfer(payload: TransferProposePayload) -> dict[str, Any]:
    try:
        xfr = get_resource_network_engine().propose_transfer(**payload.model_dump())
        return xfr.to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/transfers/{transfer_id}/approve")
def approve_transfer(transfer_id: str, payload: TransferApprovePayload) -> dict[str, Any]:
    try:
        xfr = get_resource_network_engine().approve_transfer(
            from_org=payload.from_org,
            transfer_id=transfer_id,
            approver=payload.approver,
        )
        return xfr.to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/transfers/{transfer_id}/receive")
def confirm_transfer_receipt(transfer_id: str, payload: TransferReceiptPayload) -> dict[str, Any]:
    try:
        xfr = get_resource_network_engine().confirm_transfer_receipt(
            to_org=payload.to_org,
            transfer_id=transfer_id,
            receiver=payload.receiver,
            notes=payload.notes,
        )
        return xfr.to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/deliveries", status_code=status.HTTP_201_CREATED)
def create_delivery(payload: DeliveryCreatePayload) -> dict[str, Any]:
    try:
        dlv = get_resource_network_engine().create_delivery_assignment(**payload.model_dump())
        return dlv.to_dict()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/deliveries/{delivery_id}/status")
def update_delivery_status(delivery_id: str, payload: DeliveryStatusPayload) -> dict[str, Any]:
    try:
        dlv = get_resource_network_engine().update_delivery_status(
            tenant_id=payload.tenant_id,
            delivery_id=delivery_id,
            status=payload.status,
            actor=payload.actor,
            evidence=payload.evidence,
            failure_reason=payload.failure_reason,
            new_window=payload.new_window,
        )
        return dlv.to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/impact")
def get_impact_report(tenant_id: str = Query(default="org-harborlight-demo")) -> dict[str, Any]:
    """Return tenant-scoped donation and impact report reconciled to source records."""
    return get_resource_network_engine().get_impact_report(tenant_id=tenant_id)
