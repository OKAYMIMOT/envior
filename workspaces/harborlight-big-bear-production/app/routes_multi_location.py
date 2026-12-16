"""PR 1.18 (8.3 Multi-location): FastAPI API routes for multi-location inventory, transfers, permissions, and reporting."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

from app.multi_location import (
    DeploymentScope,
    LocationStatus,
    LocationType,
    MultiLocationError,
    MultiLocationService,
    multi_location_service,
)


class DeploymentScopeRequest(BaseModel):
    deployment_scope: DeploymentScope


class CreateLocationRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=2, max_length=120)
    location_type: LocationType = LocationType.STORAGE_ROOM
    storage_zones: list[str] = Field(default_factory=lambda: ["dry"])
    address_or_area: str = "Big Bear Main Pantry"
    notes: str = ""


class UpdateLocationStatusRequest(BaseModel):
    status: LocationStatus


class UpsertLocationStockRequest(BaseModel):
    sku: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=120)
    category: str = "general"
    unit: str = "unit"
    delta_on_hand: int
    min_threshold: int = Field(default=10, ge=0)


class CreateTransferRequest(BaseModel):
    from_location_id: str
    to_location_id: str
    sku: str
    quantity: int = Field(..., gt=0)
    reason: str = "Inter-location restock"
    immediate: bool = False


class AssignLocationPermissionsRequest(BaseModel):
    target_actor_id: str = Field(..., min_length=2, max_length=64)
    target_role: str = Field(..., min_length=2, max_length=32)
    allowed_location_ids: list[str] = Field(default_factory=list)


def _handle_error(exc: MultiLocationError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


def create_multi_location_router(service: MultiLocationService | None = None) -> APIRouter:
    svc = service or multi_location_service
    router = APIRouter(prefix="/api/v1/locations", tags=["multi-location"])

    @router.get("/policy")
    def get_scope_policy() -> dict[str, Any]:
        return svc.get_scope_policy()

    @router.put("/policy")
    def update_scope_policy(
        payload: DeploymentScopeRequest,
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            return svc.set_deployment_scope(payload.deployment_scope, x_actor_id, x_actor_role)
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.get("")
    def list_locations(
        include_inactive: bool = Query(default=False),
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            locs = svc.list_locations(x_actor_id, x_actor_role, include_inactive=include_inactive)
            return {"locations": [loc.to_dict() for loc in locs], "count": len(locs)}
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.post("", status_code=201)
    def create_location(
        payload: CreateLocationRequest,
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            loc = svc.create_location(
                code=payload.code,
                name=payload.name,
                location_type=payload.location_type,
                storage_zones=payload.storage_zones,
                address_or_area=payload.address_or_area,
                notes=payload.notes,
                actor_id=x_actor_id,
                actor_role=x_actor_role,
            )
            return loc.to_dict()
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.patch("/{location_id}/status")
    def update_location_status(
        location_id: str,
        payload: UpdateLocationStatusRequest,
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            loc = svc.update_location_status(location_id, payload.status, x_actor_id, x_actor_role)
            return loc.to_dict()
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.get("/{location_id}/inventory")
    def get_location_inventory(
        location_id: str,
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            items = svc.get_location_inventory(location_id, x_actor_id, x_actor_role)
            return {"location_id": location_id, "items": [i.to_dict() for i in items], "count": len(items)}
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.post("/{location_id}/inventory", status_code=201)
    def upsert_location_stock(
        location_id: str,
        payload: UpsertLocationStockRequest,
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            item = svc.upsert_location_stock(
                location_id=location_id,
                sku=payload.sku,
                name=payload.name,
                category=payload.category,
                unit=payload.unit,
                delta_on_hand=payload.delta_on_hand,
                min_threshold=payload.min_threshold,
                actor_id=x_actor_id,
                actor_role=x_actor_role,
            )
            return item.to_dict()
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.post("/transfers", status_code=201)
    def create_transfer(
        payload: CreateTransferRequest,
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
        x_idempotency_key: str | None = Header(default=None),
    ) -> dict[str, Any]:
        try:
            transfer = svc.create_transfer(
                from_location_id=payload.from_location_id,
                to_location_id=payload.to_location_id,
                sku=payload.sku,
                quantity=payload.quantity,
                reason=payload.reason,
                actor_id=x_actor_id,
                actor_role=x_actor_role,
                immediate=payload.immediate,
                idempotency_key=x_idempotency_key,
            )
            return transfer.to_dict()
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.get("/transfers")
    def list_transfers(
        location_id: str | None = Query(default=None),
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            transfers = svc.list_transfers(x_actor_id, x_actor_role, location_id=location_id)
            return {"transfers": [t.to_dict() for t in transfers], "count": len(transfers)}
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.post("/transfers/{transfer_id}/complete")
    def complete_transfer(
        transfer_id: str,
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            transfer = svc.complete_transfer(transfer_id, x_actor_id, x_actor_role)
            return transfer.to_dict()
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.post("/transfers/{transfer_id}/cancel")
    def cancel_transfer(
        transfer_id: str,
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            transfer = svc.cancel_transfer(transfer_id, x_actor_id, x_actor_role)
            return transfer.to_dict()
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.get("/permissions")
    def list_permissions(
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            perms = svc.list_permissions(x_actor_id, x_actor_role)
            return {"permissions": perms, "count": len(perms)}
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.post("/permissions", status_code=201)
    def assign_permissions(
        payload: AssignLocationPermissionsRequest,
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            assignment = svc.assign_permissions(
                target_actor_id=payload.target_actor_id,
                target_role=payload.target_role,
                allowed_location_ids=payload.allowed_location_ids,
                actor_id=x_actor_id,
                actor_role=x_actor_role,
            )
            return assignment.to_dict()
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.get("/reports")
    def get_location_report(
        location_id: str | None = Query(default=None),
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            return svc.get_location_report(x_actor_id, x_actor_role, location_id=location_id)
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    @router.get("/audit")
    def get_location_audit(
        x_actor_id: str = Header(default="director-1"),
        x_actor_role: str = Header(default="director"),
    ) -> dict[str, Any]:
        try:
            events = svc.get_audit_log(x_actor_id, x_actor_role)
            return {"events": events, "count": len(events)}
        except MultiLocationError as exc:
            raise _handle_error(exc) from exc

    return router


router = create_multi_location_router()
