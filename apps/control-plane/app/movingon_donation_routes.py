"""PR 1.4 — Phase 4: MovingOn Integration Gateway, Event Outbox/Inbox, and Donation Lifecycle.

Implements:
- PR 19: Integration Gateway (org-scoped credentials, rotation, HMAC-SHA256 signed webhooks,
         timestamp replay protection, rate limiting, health monitoring)
- PR 20: MovingOn Event Outbox (durable donation events, delivery attempts, status tracking)
- PR 21: Harborlight Integration Inbox (signature & schema verification, idempotency/duplicate
         detection, processing states, retries, dead-letter handling, audit history)
- PR 22: Donation Management System (intake, item-level records, accept/partial/reject/clarify,
         review history)
- PR 23: Collection and Pickup Management (address, windows, driver assignment, confirmation,
         failed pickup, rescheduling, completion evidence)
- PR 24: Receiving and Inspection (actual quantities received, missing/damaged/accepted/rejected,
         inspection notes, receiving staff, timestamps)
- PR 25: Donation-to-Inventory Conversion (only physically received & accepted items become
         available inventory, lineage preserved, duplicate conversion prevented)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter(
    prefix="/api/v1/harborlight/movingon",
    tags=["harborlight-movingon"],
)

# ---------------------------------------------------------------------------
# Constants & In-Memory Store (resettable for tests)
# ---------------------------------------------------------------------------

REPLAY_WINDOW_SECONDS = 300
DEFAULT_RATE_LIMIT_PER_MIN = 60


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def compute_hmac_signature(secret: str, timestamp: str, payload_bytes: bytes) -> str:
    """Compute HMAC-SHA256 signature over '<timestamp>.<payload>'."""
    msg = f"{timestamp}.".encode("utf-8") + payload_bytes
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


class MovingOnStore:
    """Tenant-scoped in-memory store for Phase 4 MovingOn & Donation Lifecycle."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.credentials: dict[str, dict[str, Any]] = {}
        self.rate_buckets: dict[str, list[float]] = {}
        self.outbox_events: dict[str, dict[str, Any]] = {}
        self.inbox_events: dict[str, dict[str, Any]] = {}
        self.inbox_audit: list[dict[str, Any]] = []
        self.donations: dict[str, dict[str, Any]] = {}
        self.pickups: dict[str, dict[str, Any]] = {}
        self.inspections: dict[str, dict[str, Any]] = {}
        self.inventory: dict[str, dict[str, Any]] = {}
        self.converted_item_keys: set[str] = set()


store = MovingOnStore()


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class CredentialCreateRequest(BaseModel):
    org_id: str = Field(..., min_length=1)
    label: str = Field(default="MovingOn Primary")
    rate_limit_per_min: int = Field(default=DEFAULT_RATE_LIMIT_PER_MIN, ge=1, le=10000)


class OutboxEventCreateRequest(BaseModel):
    event_type: Literal["donation.submitted", "donation.updated", "donation.cancelled"] = (
        "donation.submitted"
    )
    source: str = Field(default="movingon")
    estate_ref: str = Field(..., min_length=1)
    donation_ref: str = Field(..., min_length=1)
    destination_org_id: str = Field(..., min_length=1)
    schema_version: str = Field(default="1.0")
    payload: dict[str, Any] = Field(default_factory=dict)


class DonationItemInput(BaseModel):
    item_id: str | None = None
    description: str = Field(..., min_length=1)
    category: str = Field(default="household")
    quantity_declared: int = Field(..., ge=1)
    condition: Literal["new", "good", "fair", "poor"] = "good"
    estimated_market_value: float = Field(default=0.0, ge=0.0)
    photos: list[str] = Field(default_factory=list)


class DonationCreateRequest(BaseModel):
    org_id: str = Field(..., min_length=1)
    donor_name: str = Field(..., min_length=1)
    representative_name: str | None = None
    source: str = Field(default="movingon")
    destination: str = Field(default="harborlight-main")
    authorization_ref: str | None = None
    pickup_requirements: str | None = None
    items: list[DonationItemInput] = Field(..., min_length=1)


class DonationReviewRequest(BaseModel):
    org_id: str = Field(..., min_length=1)
    decision: Literal["accept", "partially_accept", "reject", "request_clarification"]
    reviewer: str = Field(..., min_length=1)
    notes: str = Field(default="")
    accepted_item_ids: list[str] | None = None


class PickupScheduleRequest(BaseModel):
    org_id: str = Field(..., min_length=1)
    donation_id: str = Field(..., min_length=1)
    address: str = Field(..., min_length=1)
    window_start: str = Field(..., min_length=1)
    window_end: str = Field(..., min_length=1)
    assigned_driver: str = Field(..., min_length=1)


class PickupUpdateRequest(BaseModel):
    org_id: str = Field(..., min_length=1)
    action: Literal["confirm_collection", "mark_failed", "reschedule"]
    actor: str = Field(..., min_length=1)
    notes: str = Field(default="")
    completion_evidence: str | None = None
    new_window_start: str | None = None
    new_window_end: str | None = None


class InspectionItemResult(BaseModel):
    item_id: str = Field(..., min_length=1)
    quantity_received: int = Field(..., ge=0)
    quantity_accepted: int = Field(..., ge=0)
    quantity_damaged: int = Field(default=0, ge=0)
    quantity_missing: int = Field(default=0, ge=0)
    quantity_rejected: int = Field(default=0, ge=0)
    notes: str = Field(default="")


class InspectionCreateRequest(BaseModel):
    org_id: str = Field(..., min_length=1)
    donation_id: str = Field(..., min_length=1)
    receiving_staff: str = Field(..., min_length=1)
    notes: str = Field(default="")
    item_results: list[InspectionItemResult] = Field(..., min_length=1)


class InventoryConvertRequest(BaseModel):
    org_id: str = Field(..., min_length=1)
    donation_id: str = Field(..., min_length=1)
    converted_by: str = Field(..., min_length=1)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_active_credential_for_org(org_id: str) -> dict[str, Any] | None:
    for cred in store.credentials.values():
        if cred["org_id"] == org_id and cred["active"]:
            return cred
    return None


def _check_rate_limit(org_id: str, limit: int) -> None:
    now = time.time()
    window = [ts for ts in store.rate_buckets.get(org_id, []) if now - ts < 60.0]
    if len(window) >= limit:
        raise HTTPException(status_code=429, detail="Integration rate limit exceeded")
    window.append(now)
    store.rate_buckets[org_id] = window


def _require_donation(donation_id: str, org_id: str) -> dict[str, Any]:
    donation = store.donations.get(donation_id)
    if not donation:
        raise HTTPException(status_code=404, detail="Donation not found")
    if donation["org_id"] != org_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied")
    return donation


def _create_donation_record(req: DonationCreateRequest) -> dict[str, Any]:
    donation_id = f"don-{uuid.uuid4().hex[:10]}"
    items = []
    for idx, item in enumerate(req.items):
        items.append(
            {
                "item_id": item.item_id or f"item-{idx + 1}-{uuid.uuid4().hex[:6]}",
                "description": item.description,
                "category": item.category,
                "quantity_declared": item.quantity_declared,
                "condition": item.condition,
                "estimated_market_value": item.estimated_market_value,
                "photos": list(item.photos),
                "review_status": "pending",
                "quantity_received": 0,
                "quantity_accepted": 0,
                "quantity_damaged": 0,
                "quantity_missing": 0,
                "quantity_rejected": 0,
                "converted_to_inventory": False,
            }
        )
    record = {
        "donation_id": donation_id,
        "org_id": req.org_id,
        "donor_name": req.donor_name,
        "representative_name": req.representative_name,
        "source": req.source,
        "destination": req.destination,
        "authorization_ref": req.authorization_ref,
        "pickup_requirements": req.pickup_requirements,
        "status": "submitted",
        "items": items,
        "review_history": [],
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
    }
    store.donations[donation_id] = record
    return record


# ---------------------------------------------------------------------------
# PR 19 — Integration Gateway
# ---------------------------------------------------------------------------


@router.post("/gateway/credentials")
def create_integration_credential(req: CredentialCreateRequest) -> dict[str, Any]:
    """Create an organization-scoped MovingOn integration credential."""
    # Deactivate previous active credentials for this org
    for cred in store.credentials.values():
        if cred["org_id"] == req.org_id and cred["active"]:
            cred["active"] = False
            cred["revoked_at"] = _now_iso()

    raw_secret = f"mvon_{secrets.token_hex(24)}"
    cred_id = f"cred-{uuid.uuid4().hex[:10]}"
    record = {
        "credential_id": cred_id,
        "org_id": req.org_id,
        "label": req.label,
        "secret_hash": _hash_secret(raw_secret),
        # Kept internally for HMAC verification in-memory; never returned on list/get
        "_secret": raw_secret,
        "rate_limit_per_min": req.rate_limit_per_min,
        "active": True,
        "created_at": _now_iso(),
        "rotated_at": None,
        "revoked_at": None,
    }
    store.credentials[cred_id] = record
    return {
        "credential_id": cred_id,
        "org_id": req.org_id,
        "label": req.label,
        "signing_secret": raw_secret,
        "rate_limit_per_min": req.rate_limit_per_min,
        "active": True,
        "created_at": record["created_at"],
    }


@router.post("/gateway/credentials/{credential_id}/rotate")
def rotate_integration_credential(
    credential_id: str, org_id: str = Query(...)
) -> dict[str, Any]:
    """Rotate an organization's integration signing secret."""
    cred = store.credentials.get(credential_id)
    if not cred:
        raise HTTPException(status_code=404, detail="Credential not found")
    if cred["org_id"] != org_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied")

    new_secret = f"mvon_{secrets.token_hex(24)}"
    cred["secret_hash"] = _hash_secret(new_secret)
    cred["_secret"] = new_secret
    cred["rotated_at"] = _now_iso()
    cred["active"] = True
    return {
        "credential_id": credential_id,
        "org_id": org_id,
        "signing_secret": new_secret,
        "rotated_at": cred["rotated_at"],
        "active": True,
    }


@router.get("/gateway/credentials")
def list_integration_credentials(org_id: str = Query(...)) -> dict[str, Any]:
    """List org-scoped credentials without exposing plaintext secrets."""
    items = [
        {
            "credential_id": c["credential_id"],
            "org_id": c["org_id"],
            "label": c["label"],
            "rate_limit_per_min": c["rate_limit_per_min"],
            "active": c["active"],
            "created_at": c["created_at"],
            "rotated_at": c["rotated_at"],
        }
        for c in store.credentials.values()
        if c["org_id"] == org_id
    ]
    return {"org_id": org_id, "credentials": items, "count": len(items)}


@router.get("/health")
def integration_health() -> dict[str, Any]:
    """Integration Gateway & Lifecycle health summary."""
    dead_letters = sum(
        1 for ev in store.inbox_events.values() if ev["status"] == "dead_letter"
    )
    active_creds = sum(1 for c in store.credentials.values() if c["active"])
    return {
        "status": "degraded" if dead_letters > 0 else "healthy",
        "active_credentials": active_creds,
        "outbox_total": len(store.outbox_events),
        "inbox_total": len(store.inbox_events),
        "inbox_dead_letters": dead_letters,
        "donations_total": len(store.donations),
        "pickups_total": len(store.pickups),
        "inspections_total": len(store.inspections),
        "inventory_records_total": len(store.inventory),
        "timestamp": _now_iso(),
    }


# ---------------------------------------------------------------------------
# PR 20 — MovingOn Event Outbox
# ---------------------------------------------------------------------------


@router.post("/outbox/events")
def create_outbox_event(req: OutboxEventCreateRequest) -> dict[str, Any]:
    """Create a durable, signed MovingOn outbox donation event."""
    cred = _get_active_credential_for_org(req.destination_org_id)
    if not cred:
        raise HTTPException(
            status_code=400,
            detail="No active integration credential for destination organization",
        )

    event_id = f"evt-{uuid.uuid4().hex[:12]}"
    ts = str(int(time.time()))
    envelope = {
        "event_id": event_id,
        "event_type": req.event_type,
        "source": req.source,
        "estate_ref": req.estate_ref,
        "donation_ref": req.donation_ref,
        "destination_org_id": req.destination_org_id,
        "timestamp": ts,
        "schema_version": req.schema_version,
        "payload": req.payload,
    }
    payload_bytes = json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    signature = compute_hmac_signature(cred["_secret"], ts, payload_bytes)
    record = {
        **envelope,
        "signature": signature,
        "delivery_attempts": 0,
        "status": "pending",
        "created_at": _now_iso(),
        "last_attempt_at": None,
    }
    store.outbox_events[event_id] = record
    return record


@router.get("/outbox/events")
def list_outbox_events(org_id: str | None = Query(default=None)) -> dict[str, Any]:
    events = list(store.outbox_events.values())
    if org_id:
        events = [e for e in events if e["destination_org_id"] == org_id]
    return {"events": events, "count": len(events)}


@router.post("/outbox/events/{event_id}/dispatch")
def dispatch_outbox_event(event_id: str) -> dict[str, Any]:
    """Dispatch a pending outbox event into Harborlight's Integration Inbox."""
    ev = store.outbox_events.get(event_id)
    if not ev:
        raise HTTPException(status_code=404, detail="Outbox event not found")

    ev["delivery_attempts"] += 1
    ev["last_attempt_at"] = _now_iso()
    envelope = {
        "event_id": ev["event_id"],
        "event_type": ev["event_type"],
        "source": ev["source"],
        "estate_ref": ev["estate_ref"],
        "donation_ref": ev["donation_ref"],
        "destination_org_id": ev["destination_org_id"],
        "timestamp": ev["timestamp"],
        "schema_version": ev["schema_version"],
        "payload": ev["payload"],
    }
    result = receive_inbox_event(
        envelope=envelope,
        x_movingon_signature=ev["signature"],
        x_movingon_timestamp=ev["timestamp"],
        x_movingon_event_id=ev["event_id"],
    )
    ev["status"] = "delivered"
    return {"outbox_event": ev, "inbox_result": result}


# ---------------------------------------------------------------------------
# PR 21 — Harborlight Integration Inbox
# ---------------------------------------------------------------------------


@router.post("/inbox/events")
def receive_inbox_event(
    envelope: dict[str, Any],
    x_movingon_signature: str = Header(..., alias="X-MovingOn-Signature"),
    x_movingon_timestamp: str = Header(..., alias="X-MovingOn-Timestamp"),
    x_movingon_event_id: str = Header(..., alias="X-MovingOn-Event-Id"),
) -> dict[str, Any]:
    """Verify signed webhook, enforce replay & rate limits, and process idempotently."""
    org_id = str(envelope.get("destination_org_id", "")).strip()
    if not org_id:
        raise HTTPException(status_code=422, detail="Missing destination_org_id")

    cred = _get_active_credential_for_org(org_id)
    if not cred:
        raise HTTPException(status_code=401, detail="Unknown or inactive organization credential")

    _check_rate_limit(org_id, cred["rate_limit_per_min"])

    # Replay protection
    try:
        ts_int = int(x_movingon_timestamp)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid timestamp header") from exc

    if abs(int(time.time()) - ts_int) > REPLAY_WINDOW_SECONDS:
        raise HTTPException(status_code=401, detail="Webhook timestamp outside replay window")

    # Signature verification
    payload_bytes = json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    expected_sig = compute_hmac_signature(cred["_secret"], x_movingon_timestamp, payload_bytes)
    if not hmac.compare_digest(expected_sig, x_movingon_signature):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    # Idempotency / duplicate detection
    if x_movingon_event_id in store.inbox_events:
        existing = store.inbox_events[x_movingon_event_id]
        store.inbox_audit.append(
            {
                "event_id": x_movingon_event_id,
                "org_id": org_id,
                "action": "duplicate_ignored",
                "timestamp": _now_iso(),
            }
        )
        return {
            "event_id": x_movingon_event_id,
            "duplicate": True,
            "status": existing["status"],
            "donation_id": existing.get("donation_id"),
        }

    # Schema & processing
    inbox_record: dict[str, Any] = {
        "event_id": x_movingon_event_id,
        "org_id": org_id,
        "event_type": envelope.get("event_type", "donation.submitted"),
        "schema_version": envelope.get("schema_version", "1.0"),
        "estate_ref": envelope.get("estate_ref"),
        "donation_ref": envelope.get("donation_ref"),
        "payload": envelope.get("payload", {}),
        "status": "received",
        "retries": 0,
        "error": None,
        "donation_id": None,
        "received_at": _now_iso(),
    }

    try:
        payload = envelope.get("payload", {})
        if payload.get("force_fail"):
            raise ValueError("Simulated downstream processing failure")

        items_raw = payload.get("items") or [
            {
                "description": payload.get("summary", "Estate Donation Lot"),
                "category": payload.get("category", "household"),
                "quantity_declared": int(payload.get("quantity", 1)),
                "condition": payload.get("condition", "good"),
                "estimated_market_value": float(payload.get("estimated_market_value", 0.0)),
            }
        ]
        donation_req = DonationCreateRequest(
            org_id=org_id,
            donor_name=str(payload.get("donor_name", "MovingOn Estate Donor")),
            representative_name=payload.get("representative_name"),
            source="movingon",
            destination=str(payload.get("destination", "harborlight-main")),
            authorization_ref=str(envelope.get("estate_ref", "")),
            pickup_requirements=payload.get("pickup_requirements"),
            items=[DonationItemInput(**it) for it in items_raw],
        )
        donation = _create_donation_record(donation_req)
        inbox_record["status"] = "processed"
        inbox_record["donation_id"] = donation["donation_id"]
    except Exception as exc:
        inbox_record["status"] = "dead_letter"
        inbox_record["error"] = str(exc)

    store.inbox_events[x_movingon_event_id] = inbox_record
    store.inbox_audit.append(
        {
            "event_id": x_movingon_event_id,
            "org_id": org_id,
            "action": inbox_record["status"],
            "timestamp": _now_iso(),
        }
    )
    return {
        "event_id": x_movingon_event_id,
        "duplicate": False,
        "status": inbox_record["status"],
        "donation_id": inbox_record["donation_id"],
        "error": inbox_record["error"],
    }


@router.get("/inbox/events")
def list_inbox_events(org_id: str | None = Query(default=None)) -> dict[str, Any]:
    events = list(store.inbox_events.values())
    if org_id:
        events = [e for e in events if e["org_id"] == org_id]
    return {"events": events, "count": len(events), "audit_count": len(store.inbox_audit)}


@router.post("/inbox/events/{event_id}/retry")
def retry_inbox_event(event_id: str, org_id: str = Query(...)) -> dict[str, Any]:
    """Retry a failed or dead-letter inbox event (reconciliation)."""
    ev = store.inbox_events.get(event_id)
    if not ev:
        raise HTTPException(status_code=404, detail="Inbox event not found")
    if ev["org_id"] != org_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied")

    ev["retries"] += 1
    payload = dict(ev.get("payload", {}))
    payload.pop("force_fail", None)
    items_raw = payload.get("items") or [
        {
            "description": payload.get("summary", "Reconciled Estate Donation"),
            "category": payload.get("category", "household"),
            "quantity_declared": int(payload.get("quantity", 1)),
            "condition": payload.get("condition", "good"),
            "estimated_market_value": float(payload.get("estimated_market_value", 0.0)),
        }
    ]
    donation_req = DonationCreateRequest(
        org_id=org_id,
        donor_name=str(payload.get("donor_name", "MovingOn Estate Donor")),
        source="movingon",
        authorization_ref=ev.get("estate_ref"),
        items=[DonationItemInput(**it) for it in items_raw],
    )
    donation = _create_donation_record(donation_req)
    ev["status"] = "processed"
    ev["error"] = None
    ev["donation_id"] = donation["donation_id"]
    store.inbox_audit.append(
        {
            "event_id": event_id,
            "org_id": org_id,
            "action": "retried_and_processed",
            "timestamp": _now_iso(),
        }
    )
    return ev


# ---------------------------------------------------------------------------
# PR 22 — Donation Management System
# ---------------------------------------------------------------------------


@router.post("/donations")
def create_donation(req: DonationCreateRequest) -> dict[str, Any]:
    """Create a donation intake record with item-level details."""
    return _create_donation_record(req)


@router.get("/donations")
def list_donations(org_id: str = Query(...)) -> dict[str, Any]:
    items = [d for d in store.donations.values() if d["org_id"] == org_id]
    return {"org_id": org_id, "donations": items, "count": len(items)}


@router.get("/donations/{donation_id}")
def get_donation(donation_id: str, org_id: str = Query(...)) -> dict[str, Any]:
    return _require_donation(donation_id, org_id)


@router.post("/donations/{donation_id}/review")
def review_donation(donation_id: str, req: DonationReviewRequest) -> dict[str, Any]:
    """Human review decision: accept, partially_accept, reject, or request_clarification."""
    donation = _require_donation(donation_id, req.org_id)

    status_map = {
        "accept": "accepted",
        "partially_accept": "partially_accepted",
        "reject": "rejected",
        "request_clarification": "clarification_requested",
    }
    donation["status"] = status_map[req.decision]

    accepted_set = set(req.accepted_item_ids or [])
    for item in donation["items"]:
        if req.decision == "accept":
            item["review_status"] = "accepted"
        elif req.decision == "reject":
            item["review_status"] = "rejected"
        elif req.decision == "request_clarification":
            item["review_status"] = "clarification_requested"
        elif req.decision == "partially_accept":
            item["review_status"] = (
                "accepted" if item["item_id"] in accepted_set else "rejected"
            )

    donation["review_history"].append(
        {
            "decision": req.decision,
            "reviewer": req.reviewer,
            "notes": req.notes,
            "timestamp": _now_iso(),
        }
    )
    donation["updated_at"] = _now_iso()
    return donation


# ---------------------------------------------------------------------------
# PR 23 — Collection and Pickup Management
# ---------------------------------------------------------------------------


@router.post("/pickups")
def schedule_pickup(req: PickupScheduleRequest) -> dict[str, Any]:
    """Schedule a collection/pickup for an accepted or partially accepted donation."""
    donation = _require_donation(req.donation_id, req.org_id)
    if donation["status"] not in {"accepted", "partially_accepted"}:
        raise HTTPException(
            status_code=400,
            detail="Pickup can only be scheduled for accepted or partially accepted donations",
        )

    pickup_id = f"pkp-{uuid.uuid4().hex[:10]}"
    record = {
        "pickup_id": pickup_id,
        "donation_id": req.donation_id,
        "org_id": req.org_id,
        "address": req.address,
        "window_start": req.window_start,
        "window_end": req.window_end,
        "assigned_driver": req.assigned_driver,
        "status": "scheduled",
        "completion_evidence": None,
        "history": [
            {
                "action": "scheduled",
                "actor": req.assigned_driver,
                "notes": f"Window {req.window_start} - {req.window_end}",
                "timestamp": _now_iso(),
            }
        ],
        "created_at": _now_iso(),
    }
    store.pickups[pickup_id] = record
    return record


@router.post("/pickups/{pickup_id}/update")
def update_pickup(pickup_id: str, req: PickupUpdateRequest) -> dict[str, Any]:
    """Confirm collection, mark failed pickup, or reschedule."""
    pickup = store.pickups.get(pickup_id)
    if not pickup:
        raise HTTPException(status_code=404, detail="Pickup not found")
    if pickup["org_id"] != req.org_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied")

    if req.action == "confirm_collection":
        pickup["status"] = "collected"
        pickup["completion_evidence"] = req.completion_evidence or "signed-manifest"
    elif req.action == "mark_failed":
        pickup["status"] = "failed"
    elif req.action == "reschedule":
        pickup["status"] = "rescheduled"
        if req.new_window_start:
            pickup["window_start"] = req.new_window_start
        if req.new_window_end:
            pickup["window_end"] = req.new_window_end

    pickup["history"].append(
        {
            "action": req.action,
            "actor": req.actor,
            "notes": req.notes,
            "timestamp": _now_iso(),
        }
    )
    return pickup


@router.get("/pickups")
def list_pickups(org_id: str = Query(...)) -> dict[str, Any]:
    items = [p for p in store.pickups.values() if p["org_id"] == org_id]
    return {"org_id": org_id, "pickups": items, "count": len(items)}


# ---------------------------------------------------------------------------
# PR 24 — Receiving and Inspection
# ---------------------------------------------------------------------------


@router.post("/inspections")
def record_inspection(req: InspectionCreateRequest) -> dict[str, Any]:
    """Record physical receipt and item-level inspection quantities."""
    donation = _require_donation(req.donation_id, req.org_id)
    item_map = {it["item_id"]: it for it in donation["items"]}

    for res in req.item_results:
        if res.item_id not in item_map:
            raise HTTPException(
                status_code=404, detail=f"Item {res.item_id} not found on donation"
            )
        if res.quantity_accepted > res.quantity_received:
            raise HTTPException(
                status_code=400,
                detail="Accepted quantity cannot exceed physically received quantity",
            )
        target = item_map[res.item_id]
        target["quantity_received"] = res.quantity_received
        target["quantity_accepted"] = res.quantity_accepted
        target["quantity_damaged"] = res.quantity_damaged
        target["quantity_missing"] = res.quantity_missing
        target["quantity_rejected"] = res.quantity_rejected

    inspection_id = f"insp-{uuid.uuid4().hex[:10]}"
    record = {
        "inspection_id": inspection_id,
        "donation_id": req.donation_id,
        "org_id": req.org_id,
        "receiving_staff": req.receiving_staff,
        "notes": req.notes,
        "item_results": [r.model_dump() for r in req.item_results],
        "inspected_at": _now_iso(),
    }
    store.inspections[inspection_id] = record
    donation["status"] = "inspected"
    donation["updated_at"] = _now_iso()
    return record


@router.get("/inspections")
def list_inspections(org_id: str = Query(...)) -> dict[str, Any]:
    items = [i for i in store.inspections.values() if i["org_id"] == org_id]
    return {"org_id": org_id, "inspections": items, "count": len(items)}


# ---------------------------------------------------------------------------
# PR 25 — Donation-to-Inventory Conversion
# ---------------------------------------------------------------------------


@router.post("/inventory/convert")
def convert_donation_to_inventory(req: InventoryConvertRequest) -> dict[str, Any]:
    """Convert ONLY physically received and accepted items into available inventory."""
    donation = _require_donation(req.donation_id, req.org_id)
    if donation["status"] != "inspected":
        raise HTTPException(
            status_code=400,
            detail="Only physically received and inspected donations can be converted to inventory",
        )

    created_records: list[dict[str, Any]] = []
    for item in donation["items"]:
        qty_accepted = int(item.get("quantity_accepted", 0))
        if qty_accepted <= 0:
            continue

        dedupe_key = f"{req.donation_id}:{item['item_id']}"
        if dedupe_key in store.converted_item_keys:
            raise HTTPException(
                status_code=409,
                detail=f"Item {item['item_id']} from donation {req.donation_id} already converted",
            )

        inv_id = f"inv-{uuid.uuid4().hex[:10]}"
        inv_record = {
            "inventory_id": inv_id,
            "org_id": req.org_id,
            "source_donation_id": req.donation_id,
            "source_item_id": item["item_id"],
            "description": item["description"],
            "category": item["category"],
            "quantity_available": qty_accepted,
            "condition": item["condition"],
            "converted_by": req.converted_by,
            "converted_at": _now_iso(),
        }
        store.inventory[inv_id] = inv_record
        store.converted_item_keys.add(dedupe_key)
        item["converted_to_inventory"] = True
        created_records.append(inv_record)

    if not created_records:
        raise HTTPException(
            status_code=400,
            detail="No physically received and accepted items eligible for inventory conversion",
        )

    donation["status"] = "converted_to_inventory"
    donation["updated_at"] = _now_iso()
    return {
        "donation_id": req.donation_id,
        "org_id": req.org_id,
        "converted_count": len(created_records),
        "inventory_records": created_records,
    }


@router.get("/inventory")
def list_converted_inventory(org_id: str = Query(...)) -> dict[str, Any]:
    items = [inv for inv in store.inventory.values() if inv["org_id"] == org_id]
    return {"org_id": org_id, "inventory": items, "count": len(items)}
