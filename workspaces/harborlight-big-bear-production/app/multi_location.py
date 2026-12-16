"""PR 1.18 (8.3 Multi-location): Location-scoped inventory, transfers, permissions, and reporting.

Designed for a single-organization food pantry (Big Bear) that may operate multiple
storage rooms, distribution sites, or future branches without introducing unnecessary
multi-organization complexity for a single-site pilot.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class LocationType(str, Enum):
    STORAGE_ROOM = "storage_room"
    DISTRIBUTION_SITE = "distribution_site"
    MOBILE_OUTREACH = "mobile_outreach"
    BRANCH = "branch"


class LocationStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class DeploymentScope(str, Enum):
    SINGLE_SITE_MULTI_ROOM = "single_site_multi_room"
    MULTI_SITE = "multi_site"


class TransferStatus(str, Enum):
    IN_TRANSIT = "in_transit"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class MultiLocationError(Exception):
    """Base error for multi-location operations."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class LocationNotFoundError(MultiLocationError):
    def __init__(self, location_id: str) -> None:
        super().__init__(f"Location not found: {location_id}", status_code=404)


class LocationPermissionError(MultiLocationError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=403)


class TransferNotFoundError(MultiLocationError):
    def __init__(self, transfer_id: str) -> None:
        super().__init__(f"Transfer not found: {transfer_id}", status_code=404)


class InsufficientLocationStockError(MultiLocationError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


class IdempotencyConflictError(MultiLocationError):
    def __init__(self, key: str) -> None:
        super().__init__(
            f"Idempotency key '{key}' was already used with a different payload.",
            status_code=409,
        )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_payload(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


ORG_WIDE_ROLES = {"director", "admin"}
OPERATIONAL_ROLES = {"director", "admin", "staff", "coordinator", "volunteer"}


@dataclass
class Location:
    location_id: str
    code: str
    name: str
    location_type: LocationType
    status: LocationStatus = LocationStatus.ACTIVE
    storage_zones: list[str] = field(default_factory=lambda: ["dry"])
    address_or_area: str = "Big Bear Main Pantry"
    notes: str = ""
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "location_id": self.location_id,
            "code": self.code,
            "name": self.name,
            "location_type": self.location_type.value,
            "status": self.status.value,
            "storage_zones": list(self.storage_zones),
            "address_or_area": self.address_or_area,
            "notes": self.notes,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class LocationStockItem:
    location_id: str
    sku: str
    name: str
    category: str
    unit: str
    on_hand: int = 0
    reserved: int = 0
    min_threshold: int = 10
    updated_at: str = field(default_factory=_utc_now)

    @property
    def available(self) -> int:
        return self.on_hand - self.reserved

    @property
    def low_stock(self) -> bool:
        return self.available <= self.min_threshold

    def to_dict(self) -> dict[str, Any]:
        return {
            "location_id": self.location_id,
            "sku": self.sku,
            "name": self.name,
            "category": self.category,
            "unit": self.unit,
            "on_hand": self.on_hand,
            "reserved": self.reserved,
            "available": self.available,
            "min_threshold": self.min_threshold,
            "low_stock": self.low_stock,
            "updated_at": self.updated_at,
        }


@dataclass
class LocationTransfer:
    transfer_id: str
    from_location_id: str
    to_location_id: str
    sku: str
    item_name: str
    unit: str
    quantity: int
    status: TransferStatus
    reason: str
    requested_by: str
    requested_at: str
    completed_by: str | None = None
    completed_at: str | None = None
    cancelled_by: str | None = None
    cancelled_at: str | None = None
    idempotency_key: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "transfer_id": self.transfer_id,
            "from_location_id": self.from_location_id,
            "to_location_id": self.to_location_id,
            "sku": self.sku,
            "item_name": self.item_name,
            "unit": self.unit,
            "quantity": self.quantity,
            "status": self.status.value,
            "reason": self.reason,
            "requested_by": self.requested_by,
            "requested_at": self.requested_at,
            "completed_by": self.completed_by,
            "completed_at": self.completed_at,
            "cancelled_by": self.cancelled_by,
            "cancelled_at": self.cancelled_at,
            "idempotency_key": self.idempotency_key,
        }


@dataclass
class LocationPermissionAssignment:
    actor_id: str
    role: str
    allowed_location_ids: list[str]
    assigned_by: str
    updated_at: str = field(default_factory=_utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "actor_id": self.actor_id,
            "role": self.role,
            "allowed_location_ids": list(self.allowed_location_ids),
            "org_wide": self.role in ORG_WIDE_ROLES,
            "assigned_by": self.assigned_by,
            "updated_at": self.updated_at,
        }


@dataclass
class LocationAuditEvent:
    event_id: str
    action: str
    actor_id: str
    actor_role: str
    location_ids: list[str]
    detail: str
    allowed: bool
    timestamp: str = field(default_factory=_utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "action": self.action,
            "actor_id": self.actor_id,
            "actor_role": self.actor_role,
            "location_ids": list(self.location_ids),
            "detail": self.detail,
            "allowed": self.allowed,
            "timestamp": self.timestamp,
        }


class MultiLocationService:
    """Thread-safe single-organization multi-location inventory, transfer, and permission service."""

    def __init__(self, seed_defaults: bool = True) -> None:
        self._lock = threading.RLock()
        self.organization_id = "big-bear-food-pantry"
        self.organization_name = "Harborlight Big Bear Food Pantry"
        self.deployment_scope = DeploymentScope.SINGLE_SITE_MULTI_ROOM
        self._locations: dict[str, Location] = {}
        self._stock: dict[tuple[str, str], LocationStockItem] = {}
        self._transfers: dict[str, LocationTransfer] = {}
        self._permissions: dict[str, LocationPermissionAssignment] = {}
        self._audit_log: list[LocationAuditEvent] = []
        self._idempotency: dict[str, tuple[str, dict[str, Any]]] = {}

        if seed_defaults:
            self._seed_default_pilot_data()

    def _seed_default_pilot_data(self) -> None:
        defaults = [
            Location(
                location_id="loc-main-dry",
                code="BB-DRY-01",
                name="Main Pantry Dry Storage",
                location_type=LocationType.STORAGE_ROOM,
                storage_zones=["dry"],
                address_or_area="Big Bear Main Pantry — Back Room",
                notes="Primary ambient shelf-stable storage.",
            ),
            Location(
                location_id="loc-cold-room",
                code="BB-COLD-01",
                name="Walk-In Cold & Freezer Storage",
                location_type=LocationType.STORAGE_ROOM,
                storage_zones=["chilled", "frozen"],
                address_or_area="Big Bear Main Pantry — Cold Annex",
                notes="Temperature-monitored dairy, produce, and frozen protein.",
            ),
            Location(
                location_id="loc-front-dist",
                code="BB-DIST-01",
                name="Front Distribution Floor",
                location_type=LocationType.DISTRIBUTION_SITE,
                storage_zones=["dry", "chilled"],
                address_or_area="Big Bear Main Pantry — Client Pickup Area",
                notes="Active staging shelves for scheduled appointments and walk-ins.",
            ),
        ]
        for loc in defaults:
            self._locations[loc.location_id] = loc

        # Seed deterministic fictional stock across Big Bear rooms
        seed_items = [
            LocationStockItem("loc-main-dry", "SKU-RICE-5LB", "Long Grain Rice (5 lb)", "grains", "bag", 48, 0, 15),
            LocationStockItem("loc-main-dry", "SKU-BEANS-CAN", "Black Beans (15 oz)", "canned", "can", 90, 0, 24),
            LocationStockItem("loc-cold-room", "SKU-MILK-GAL", "Whole Milk (1 gal)", "dairy", "gallon", 22, 0, 10),
            LocationStockItem("loc-front-dist", "SKU-RICE-5LB", "Long Grain Rice (5 lb)", "grains", "bag", 12, 2, 10),
            LocationStockItem("loc-front-dist", "SKU-BEANS-CAN", "Black Beans (15 oz)", "canned", "can", 18, 0, 20),
        ]
        for item in seed_items:
            self._stock[(item.location_id, item.sku)] = item

        # Default role assignments for pilot visibility
        self._permissions["director-1"] = LocationPermissionAssignment(
            actor_id="director-1",
            role="director",
            allowed_location_ids=list(self._locations.keys()),
            assigned_by="system",
        )
        self._permissions["staff-front-1"] = LocationPermissionAssignment(
            actor_id="staff-front-1",
            role="staff",
            allowed_location_ids=["loc-front-dist"],
            assigned_by="director-1",
        )
        self._permissions["staff-storage-1"] = LocationPermissionAssignment(
            actor_id="staff-storage-1",
            role="staff",
            allowed_location_ids=["loc-main-dry", "loc-cold-room"],
            assigned_by="director-1",
        )

    def _record_audit(
        self,
        action: str,
        actor_id: str,
        actor_role: str,
        location_ids: list[str],
        detail: str,
        allowed: bool = True,
    ) -> None:
        self._audit_log.append(
            LocationAuditEvent(
                event_id=f"loc-evt-{uuid.uuid4().hex[:10]}",
                action=action,
                actor_id=actor_id,
                actor_role=actor_role,
                location_ids=location_ids,
                detail=detail,
                allowed=allowed,
            )
        )

    def get_scope_policy(self) -> dict[str, Any]:
        with self._lock:
            active_locs = [loc for loc in self._locations.values() if loc.status == LocationStatus.ACTIVE]
            branch_count = sum(1 for loc in active_locs if loc.location_type == LocationType.BRANCH)
            dist_site_count = sum(1 for loc in active_locs if loc.location_type == LocationType.DISTRIBUTION_SITE)
            return {
                "organization_id": self.organization_id,
                "organization_name": self.organization_name,
                "multi_organization_enabled": False,
                "deployment_scope": self.deployment_scope.value,
                "active_locations": len(active_locs),
                "distribution_sites": dist_site_count,
                "branches": branch_count,
                "policy_note": (
                    "Single-organization multi-location mode: supports storage rooms, "
                    "distribution sites, and future branches under Big Bear Food Pantry "
                    "without multi-organization complexity."
                ),
            }

    def set_deployment_scope(self, scope: DeploymentScope, actor_id: str, actor_role: str) -> dict[str, Any]:
        with self._lock:
            if actor_role not in ORG_WIDE_ROLES:
                self._record_audit(
                    "set_deployment_scope",
                    actor_id,
                    actor_role,
                    [],
                    f"Denied scope change to {scope.value}",
                    allowed=False,
                )
                raise LocationPermissionError("Only director or admin can change deployment scope.")
            self.deployment_scope = scope
            self._record_audit(
                "set_deployment_scope",
                actor_id,
                actor_role,
                [],
                f"Deployment scope updated to {scope.value}",
                allowed=True,
            )
            return self.get_scope_policy()

    def _require_location_access(
        self,
        actor_id: str,
        actor_role: str,
        location_ids: list[str],
        action: str,
    ) -> None:
        if actor_role not in OPERATIONAL_ROLES:
            self._record_audit(action, actor_id, actor_role, location_ids, "Unknown or unauthorized role", allowed=False)
            raise LocationPermissionError(f"Role '{actor_role}' is not authorized for location operations.")

        if actor_role in ORG_WIDE_ROLES:
            return

        assignment = self._permissions.get(actor_id)
        if assignment is None:
            self._record_audit(
                action,
                actor_id,
                actor_role,
                location_ids,
                "No location assignment found for actor",
                allowed=False,
            )
            raise LocationPermissionError(
                f"Actor '{actor_id}' has no assigned locations. Request director approval."
            )

        allowed_set = set(assignment.allowed_location_ids)
        denied = [loc_id for loc_id in location_ids if loc_id not in allowed_set]
        if denied:
            self._record_audit(
                action,
                actor_id,
                actor_role,
                denied,
                f"Denied access to unassigned locations: {', '.join(denied)}",
                allowed=False,
            )
            raise LocationPermissionError(
                f"Actor '{actor_id}' is not authorized for location(s): {', '.join(denied)}"
            )

    def assign_permissions(
        self,
        target_actor_id: str,
        target_role: str,
        allowed_location_ids: list[str],
        actor_id: str,
        actor_role: str,
    ) -> LocationPermissionAssignment:
        with self._lock:
            if actor_role not in ORG_WIDE_ROLES:
                self._record_audit(
                    "assign_permissions",
                    actor_id,
                    actor_role,
                    allowed_location_ids,
                    f"Denied permission assignment for {target_actor_id}",
                    allowed=False,
                )
                raise LocationPermissionError("Only director or admin can manage location permissions.")
            if target_role not in OPERATIONAL_ROLES:
                raise MultiLocationError(f"Invalid role: {target_role}", status_code=400)
            for loc_id in allowed_location_ids:
                if loc_id not in self._locations:
                    raise LocationNotFoundError(loc_id)

            assignment = LocationPermissionAssignment(
                actor_id=target_actor_id,
                role=target_role,
                allowed_location_ids=sorted(set(allowed_location_ids)),
                assigned_by=actor_id,
            )
            self._permissions[target_actor_id] = assignment
            self._record_audit(
                "assign_permissions",
                actor_id,
                actor_role,
                assignment.allowed_location_ids,
                f"Assigned {target_actor_id} ({target_role}) to {assignment.allowed_location_ids}",
                allowed=True,
            )
            return assignment

    def list_permissions(self, actor_id: str, actor_role: str) -> list[dict[str, Any]]:
        with self._lock:
            if actor_role not in ORG_WIDE_ROLES:
                own = self._permissions.get(actor_id)
                return [own.to_dict()] if own else []
            return [p.to_dict() for p in self._permissions.values()]

    def create_location(
        self,
        code: str,
        name: str,
        location_type: LocationType,
        storage_zones: list[str],
        address_or_area: str,
        notes: str,
        actor_id: str,
        actor_role: str,
    ) -> Location:
        with self._lock:
            if actor_role not in ORG_WIDE_ROLES:
                self._record_audit(
                    "create_location",
                    actor_id,
                    actor_role,
                    [],
                    f"Denied location creation for {code}",
                    allowed=False,
                )
                raise LocationPermissionError("Only director or admin can create locations.")

            if location_type == LocationType.BRANCH and self.deployment_scope != DeploymentScope.MULTI_SITE:
                raise MultiLocationError(
                    "Branch locations require deployment_scope='multi_site' to avoid premature multi-site complexity.",
                    status_code=400,
                )

            norm_code = code.strip().upper()
            if not norm_code or not name.strip():
                raise MultiLocationError("Location code and name are required.", status_code=400)
            if any(loc.code == norm_code for loc in self._locations.values()):
                raise MultiLocationError(f"Location code '{norm_code}' already exists.", status_code=409)

            location_id = f"loc-{uuid.uuid4().hex[:8]}"
            loc = Location(
                location_id=location_id,
                code=norm_code,
                name=name.strip(),
                location_type=location_type,
                storage_zones=storage_zones or ["dry"],
                address_or_area=address_or_area.strip() or "Big Bear Food Pantry",
                notes=notes.strip(),
            )
            self._locations[location_id] = loc
            self._record_audit(
                "create_location",
                actor_id,
                actor_role,
                [location_id],
                f"Created location {loc.code} ({loc.location_type.value})",
                allowed=True,
            )
            return loc

    def update_location_status(
        self,
        location_id: str,
        status: LocationStatus,
        actor_id: str,
        actor_role: str,
    ) -> Location:
        with self._lock:
            if actor_role not in ORG_WIDE_ROLES:
                raise LocationPermissionError("Only director or admin can update location status.")
            loc = self._locations.get(location_id)
            if not loc:
                raise LocationNotFoundError(location_id)
            loc.status = status
            loc.updated_at = _utc_now()
            self._record_audit(
                "update_location_status",
                actor_id,
                actor_role,
                [location_id],
                f"Updated status to {status.value}",
                allowed=True,
            )
            return loc

    def list_locations(
        self,
        actor_id: str,
        actor_role: str,
        include_inactive: bool = False,
    ) -> list[Location]:
        with self._lock:
            if actor_role not in OPERATIONAL_ROLES:
                raise LocationPermissionError(f"Role '{actor_role}' is not authorized.")
            locs = list(self._locations.values())
            if not include_inactive:
                locs = [loc for loc in locs if loc.status == LocationStatus.ACTIVE]
            if actor_role not in ORG_WIDE_ROLES:
                assignment = self._permissions.get(actor_id)
                allowed_set = set(assignment.allowed_location_ids) if assignment else set()
                locs = [loc for loc in locs if loc.location_id in allowed_set]
            return locs

    def upsert_location_stock(
        self,
        location_id: str,
        sku: str,
        name: str,
        category: str,
        unit: str,
        delta_on_hand: int,
        min_threshold: int,
        actor_id: str,
        actor_role: str,
    ) -> LocationStockItem:
        with self._lock:
            loc = self._locations.get(location_id)
            if not loc:
                raise LocationNotFoundError(location_id)
            if loc.status != LocationStatus.ACTIVE:
                raise MultiLocationError(f"Location '{location_id}' is inactive.", status_code=409)
            self._require_location_access(actor_id, actor_role, [location_id], "upsert_location_stock")

            norm_sku = sku.strip().upper()
            key = (location_id, norm_sku)
            existing = self._stock.get(key)
            if existing is None:
                if delta_on_hand < 0:
                    raise InsufficientLocationStockError("Cannot initialize stock with negative quantity.")
                item = LocationStockItem(
                    location_id=location_id,
                    sku=norm_sku,
                    name=name.strip(),
                    category=category.strip() or "general",
                    unit=unit.strip() or "unit",
                    on_hand=delta_on_hand,
                    reserved=0,
                    min_threshold=max(0, min_threshold),
                )
                self._stock[key] = item
            else:
                new_on_hand = existing.on_hand + delta_on_hand
                if new_on_hand < existing.reserved:
                    raise InsufficientLocationStockError(
                        f"Insufficient available stock for {norm_sku} at {location_id}: "
                        f"on_hand={existing.on_hand}, reserved={existing.reserved}, delta={delta_on_hand}"
                    )
                existing.on_hand = new_on_hand
                existing.min_threshold = max(0, min_threshold)
                existing.updated_at = _utc_now()
                item = existing

            self._record_audit(
                "upsert_location_stock",
                actor_id,
                actor_role,
                [location_id],
                f"Adjusted {norm_sku} by {delta_on_hand:+d} (on_hand={item.on_hand})",
                allowed=True,
            )
            return item

    def get_location_inventory(
        self,
        location_id: str,
        actor_id: str,
        actor_role: str,
    ) -> list[LocationStockItem]:
        with self._lock:
            if location_id not in self._locations:
                raise LocationNotFoundError(location_id)
            self._require_location_access(actor_id, actor_role, [location_id], "get_location_inventory")
            return [
                item
                for (loc_id, _), item in sorted(self._stock.items())
                if loc_id == location_id
            ]

    def create_transfer(
        self,
        from_location_id: str,
        to_location_id: str,
        sku: str,
        quantity: int,
        reason: str,
        actor_id: str,
        actor_role: str,
        immediate: bool = False,
        idempotency_key: str | None = None,
    ) -> LocationTransfer:
        with self._lock:
            payload = {
                "from_location_id": from_location_id,
                "to_location_id": to_location_id,
                "sku": sku.strip().upper(),
                "quantity": quantity,
                "reason": reason.strip(),
                "immediate": immediate,
            }
            payload_hash = _hash_payload(payload)
            if idempotency_key:
                cached = self._idempotency.get(idempotency_key)
                if cached is not None:
                    cached_hash, cached_data = cached
                    if cached_hash != payload_hash:
                        raise IdempotencyConflictError(idempotency_key)
                    return self._transfers[cached_data["transfer_id"]]

            if from_location_id == to_location_id:
                raise MultiLocationError("Source and destination locations must be different.", status_code=400)
            if quantity <= 0:
                raise MultiLocationError("Transfer quantity must be positive.", status_code=400)

            src_loc = self._locations.get(from_location_id)
            dst_loc = self._locations.get(to_location_id)
            if not src_loc:
                raise LocationNotFoundError(from_location_id)
            if not dst_loc:
                raise LocationNotFoundError(to_location_id)
            if src_loc.status != LocationStatus.ACTIVE or dst_loc.status != LocationStatus.ACTIVE:
                raise MultiLocationError("Both source and destination locations must be active.", status_code=409)

            # Actor must have access to source location (and destination if immediate)
            required_locs = [from_location_id, to_location_id] if immediate else [from_location_id]
            self._require_location_access(actor_id, actor_role, required_locs, "create_transfer")

            norm_sku = sku.strip().upper()
            src_item = self._stock.get((from_location_id, norm_sku))
            if src_item is None or src_item.available < quantity:
                avail = src_item.available if src_item else 0
                raise InsufficientLocationStockError(
                    f"Insufficient available stock for {norm_sku} at {from_location_id}: "
                    f"requested={quantity}, available={avail}"
                )

            now = _utc_now()
            transfer_id = f"xfer-{uuid.uuid4().hex[:10]}"

            if immediate:
                src_item.on_hand -= quantity
                src_item.updated_at = now
                self._credit_destination(to_location_id, src_item, quantity, now)
                transfer = LocationTransfer(
                    transfer_id=transfer_id,
                    from_location_id=from_location_id,
                    to_location_id=to_location_id,
                    sku=norm_sku,
                    item_name=src_item.name,
                    unit=src_item.unit,
                    quantity=quantity,
                    status=TransferStatus.COMPLETED,
                    reason=reason.strip() or "Inter-location restock",
                    requested_by=actor_id,
                    requested_at=now,
                    completed_by=actor_id,
                    completed_at=now,
                    idempotency_key=idempotency_key,
                )
            else:
                # Reserve stock at source while in transit
                src_item.reserved += quantity
                src_item.updated_at = now
                transfer = LocationTransfer(
                    transfer_id=transfer_id,
                    from_location_id=from_location_id,
                    to_location_id=to_location_id,
                    sku=norm_sku,
                    item_name=src_item.name,
                    unit=src_item.unit,
                    quantity=quantity,
                    status=TransferStatus.IN_TRANSIT,
                    reason=reason.strip() or "Inter-location restock",
                    requested_by=actor_id,
                    requested_at=now,
                    idempotency_key=idempotency_key,
                )

            self._transfers[transfer_id] = transfer
            if idempotency_key:
                self._idempotency[idempotency_key] = (payload_hash, {"transfer_id": transfer_id})

            self._record_audit(
                "create_transfer",
                actor_id,
                actor_role,
                [from_location_id, to_location_id],
                f"Transfer {transfer_id}: {quantity} {norm_sku} {from_location_id} -> {to_location_id} ({transfer.status.value})",
                allowed=True,
            )
            return transfer

    def _credit_destination(
        self,
        to_location_id: str,
        src_item: LocationStockItem,
        quantity: int,
        now: str,
    ) -> None:
        dst_key = (to_location_id, src_item.sku)
        dst_item = self._stock.get(dst_key)
        if dst_item is None:
            self._stock[dst_key] = LocationStockItem(
                location_id=to_location_id,
                sku=src_item.sku,
                name=src_item.name,
                category=src_item.category,
                unit=src_item.unit,
                on_hand=quantity,
                reserved=0,
                min_threshold=src_item.min_threshold,
                updated_at=now,
            )
        else:
            dst_item.on_hand += quantity
            dst_item.updated_at = now

    def complete_transfer(
        self,
        transfer_id: str,
        actor_id: str,
        actor_role: str,
    ) -> LocationTransfer:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer:
                raise TransferNotFoundError(transfer_id)
            if transfer.status != TransferStatus.IN_TRANSIT:
                raise MultiLocationError(
                    f"Transfer '{transfer_id}' cannot be completed from status '{transfer.status.value}'.",
                    status_code=409,
                )
            # Receiving staff must have access to destination location
            self._require_location_access(actor_id, actor_role, [transfer.to_location_id], "complete_transfer")

            src_item = self._stock[(transfer.from_location_id, transfer.sku)]
            now = _utc_now()
            src_item.reserved -= transfer.quantity
            src_item.on_hand -= transfer.quantity
            src_item.updated_at = now
            self._credit_destination(transfer.to_location_id, src_item, transfer.quantity, now)

            transfer.status = TransferStatus.COMPLETED
            transfer.completed_by = actor_id
            transfer.completed_at = now
            self._record_audit(
                "complete_transfer",
                actor_id,
                actor_role,
                [transfer.from_location_id, transfer.to_location_id],
                f"Completed transfer {transfer_id}: {transfer.quantity} {transfer.sku}",
                allowed=True,
            )
            return transfer

    def cancel_transfer(
        self,
        transfer_id: str,
        actor_id: str,
        actor_role: str,
    ) -> LocationTransfer:
        with self._lock:
            transfer = self._transfers.get(transfer_id)
            if not transfer:
                raise TransferNotFoundError(transfer_id)
            if transfer.status != TransferStatus.IN_TRANSIT:
                raise MultiLocationError(
                    f"Transfer '{transfer_id}' cannot be cancelled from status '{transfer.status.value}'.",
                    status_code=409,
                )
            self._require_location_access(actor_id, actor_role, [transfer.from_location_id], "cancel_transfer")

            src_item = self._stock[(transfer.from_location_id, transfer.sku)]
            now = _utc_now()
            src_item.reserved -= transfer.quantity
            src_item.updated_at = now

            transfer.status = TransferStatus.CANCELLED
            transfer.cancelled_by = actor_id
            transfer.cancelled_at = now
            self._record_audit(
                "cancel_transfer",
                actor_id,
                actor_role,
                [transfer.from_location_id, transfer.to_location_id],
                f"Cancelled transfer {transfer_id}: released {transfer.quantity} {transfer.sku}",
                allowed=True,
            )
            return transfer

    def list_transfers(
        self,
        actor_id: str,
        actor_role: str,
        location_id: str | None = None,
    ) -> list[LocationTransfer]:
        with self._lock:
            if actor_role not in OPERATIONAL_ROLES:
                raise LocationPermissionError(f"Role '{actor_role}' is not authorized.")
            transfers = list(self._transfers.values())
            if location_id:
                self._require_location_access(actor_id, actor_role, [location_id], "list_transfers")
                transfers = [
                    t
                    for t in transfers
                    if t.from_location_id == location_id or t.to_location_id == location_id
                ]
            elif actor_role not in ORG_WIDE_ROLES:
                assignment = self._permissions.get(actor_id)
                allowed_set = set(assignment.allowed_location_ids) if assignment else set()
                transfers = [
                    t
                    for t in transfers
                    if t.from_location_id in allowed_set or t.to_location_id in allowed_set
                ]
            return sorted(transfers, key=lambda t: t.requested_at, reverse=True)

    def get_location_report(
        self,
        actor_id: str,
        actor_role: str,
        location_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if location_id:
                if location_id not in self._locations:
                    raise LocationNotFoundError(location_id)
                self._require_location_access(actor_id, actor_role, [location_id], "get_location_report")
                target_locations = [self._locations[location_id]]
            else:
                target_locations = self.list_locations(actor_id, actor_role, include_inactive=True)

            per_location: list[dict[str, Any]] = []
            total_on_hand = 0
            total_reserved = 0
            total_available = 0
            total_low_stock = 0
            total_in_transit = 0

            for loc in target_locations:
                items = [
                    item
                    for (loc_id, _), item in self._stock.items()
                    if loc_id == loc.location_id
                ]
                loc_on_hand = sum(i.on_hand for i in items)
                loc_reserved = sum(i.reserved for i in items)
                loc_available = sum(i.available for i in items)
                loc_low = sum(1 for i in items if i.low_stock)
                outgoing = sum(
                    1
                    for t in self._transfers.values()
                    if t.from_location_id == loc.location_id and t.status == TransferStatus.IN_TRANSIT
                )
                incoming = sum(
                    1
                    for t in self._transfers.values()
                    if t.to_location_id == loc.location_id and t.status == TransferStatus.IN_TRANSIT
                )

                total_on_hand += loc_on_hand
                total_reserved += loc_reserved
                total_available += loc_available
                total_low_stock += loc_low
                total_in_transit += outgoing

                per_location.append(
                    {
                        "location_id": loc.location_id,
                        "code": loc.code,
                        "name": loc.name,
                        "location_type": loc.location_type.value,
                        "status": loc.status.value,
                        "sku_count": len(items),
                        "on_hand": loc_on_hand,
                        "reserved": loc_reserved,
                        "available": loc_available,
                        "low_stock_count": loc_low,
                        "pending_outgoing_transfers": outgoing,
                        "pending_incoming_transfers": incoming,
                    }
                )

            reconciled = total_available == (total_on_hand - total_reserved)
            return {
                "organization_id": self.organization_id,
                "deployment_scope": self.deployment_scope.value,
                "scoped_location_count": len(per_location),
                "totals": {
                    "on_hand": total_on_hand,
                    "reserved": total_reserved,
                    "available": total_available,
                    "low_stock_items": total_low_stock,
                    "in_transit_transfers": total_in_transit,
                },
                "reconciliation": {
                    "reconciled": reconciled,
                    "discrepancies": 0 if reconciled else 1,
                },
                "locations": per_location,
            }

    def get_audit_log(self, actor_id: str, actor_role: str) -> list[dict[str, Any]]:
        with self._lock:
            if actor_role not in ORG_WIDE_ROLES:
                raise LocationPermissionError("Only director or admin can view full location audit log.")
            return [e.to_dict() for e in reversed(self._audit_log)]


multi_location_service = MultiLocationService()
