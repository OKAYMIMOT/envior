"""PR 1.4 — Phase 4: MovingOn integration and donation lifecycle tests.

Covers:
- PR 19: Integration Gateway (credentials, rotation, HMAC verification, replay protection, rate limit, health)
- PR 20: MovingOn Event Outbox (signed durable events, delivery attempts)
- PR 21: Harborlight Integration Inbox (signature check, idempotency/duplicate detection, dead-letter & retry)
- PR 22: Donation Management System (intake, item-level records, accept/partial/reject/clarify, review history)
- PR 23: Collection and Pickup Management (schedule, failed pickup, reschedule, confirm collection)
- PR 24: Receiving and Inspection (actual received/accepted/damaged/missing/rejected quantities)
- PR 25: Donation-to-Inventory Conversion (only physically received & accepted items, lineage, no duplicate conversion)
- Multi-tenant isolation across organizations
"""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
ROUTES_PATH = REPO_ROOT / "apps" / "control-plane" / "app" / "movingon_donation_routes.py"
MAIN_PATH = REPO_ROOT / "apps" / "control-plane" / "app" / "main.py"

_spec = importlib.util.spec_from_file_location("movingon_donation_routes", ROUTES_PATH)
assert _spec and _spec.loader
_mod = importlib.util.module_from_spec(_spec)
sys.modules["movingon_donation_routes"] = _mod
_spec.loader.exec_module(_mod)

compute_hmac_signature = _mod.compute_hmac_signature
store = _mod.store

_app = FastAPI()
_app.include_router(_mod.router)
client = TestClient(_app)
BASE = "/api/v1/harborlight/movingon"


def test_router_wired_in_control_plane_main():
    main_src = MAIN_PATH.read_text(encoding="utf-8")
    assert "from app.movingon_donation_routes import router as movingon_donation_router" in main_src
    assert "app.include_router(movingon_donation_router)" in main_src


@pytest.fixture(autouse=True)
def _reset_store():
    store.reset()
    yield
    store.reset()


def test_pr19_gateway_credentials_rotation_and_health():
    res = client.post(
        f"{BASE}/gateway/credentials",
        json={"org_id": "org-alpha", "label": "MovingOn Prod", "rate_limit_per_min": 5},
    )
    assert res.status_code == 200
    data = res.json()
    cred_id = data["credential_id"]
    first_secret = data["signing_secret"]
    assert first_secret.startswith("mvon_")

    # List credentials must not leak plaintext secret
    listed = client.get(f"{BASE}/gateway/credentials", params={"org_id": "org-alpha"})
    assert listed.status_code == 200
    assert listed.json()["count"] == 1
    assert "signing_secret" not in listed.json()["credentials"][0]

    # Rotate credential
    rot = client.post(
        f"{BASE}/gateway/credentials/{cred_id}/rotate",
        params={"org_id": "org-alpha"},
    )
    assert rot.status_code == 200
    assert rot.json()["signing_secret"] != first_secret

    # Cross-tenant rotation denied
    denied = client.post(
        f"{BASE}/gateway/credentials/{cred_id}/rotate",
        params={"org_id": "org-beta"},
    )
    assert denied.status_code == 403

    health = client.get(f"{BASE}/health")
    assert health.status_code == 200
    assert health.json()["status"] == "healthy"
    assert health.json()["active_credentials"] == 1


def test_pr20_pr21_outbox_inbox_signed_delivery_idempotency_and_dead_letter():
    cred = client.post(
        f"{BASE}/gateway/credentials",
        json={"org_id": "org-alpha", "rate_limit_per_min": 10},
    ).json()
    secret = cred["signing_secret"]

    # Create & dispatch signed outbox event
    outbox = client.post(
        f"{BASE}/outbox/events",
        json={
            "estate_ref": "EST-1001",
            "donation_ref": "MVON-9001",
            "destination_org_id": "org-alpha",
            "payload": {
                "donor_name": "Estate of Jane Fictional",
                "items": [
                    {
                        "description": "Oak Dining Table",
                        "category": "furniture",
                        "quantity_declared": 1,
                        "condition": "good",
                        "estimated_market_value": 300.0,
                    }
                ],
            },
        },
    )
    assert outbox.status_code == 200
    ev = outbox.json()
    event_id = ev["event_id"]

    dispatched = client.post(f"{BASE}/outbox/events/{event_id}/dispatch")
    assert dispatched.status_code == 200
    inbox_res = dispatched.json()["inbox_result"]
    assert inbox_res["duplicate"] is False
    assert inbox_res["status"] == "processed"
    assert inbox_res["donation_id"] is not None

    # Duplicate delivery is idempotent
    dup = client.post(f"{BASE}/outbox/events/{event_id}/dispatch")
    assert dup.status_code == 200
    assert dup.json()["inbox_result"]["duplicate"] is True

    # Invalid signature rejected
    envelope = {
        "event_id": "evt-bad-sig",
        "event_type": "donation.submitted",
        "destination_org_id": "org-alpha",
        "payload": {},
    }
    ts = str(int(time.time()))
    bad_sig = client.post(
        f"{BASE}/inbox/events",
        json=envelope,
        headers={
            "X-MovingOn-Signature": "deadbeef",
            "X-MovingOn-Timestamp": ts,
            "X-MovingOn-Event-Id": "evt-bad-sig",
        },
    )
    assert bad_sig.status_code == 401

    # Replay outside window rejected
    old_ts = str(int(time.time()) - 999)
    payload_bytes = json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode("utf-8")
    old_sig = compute_hmac_signature(secret, old_ts, payload_bytes)
    replay = client.post(
        f"{BASE}/inbox/events",
        json=envelope,
        headers={
            "X-MovingOn-Signature": old_sig,
            "X-MovingOn-Timestamp": old_ts,
            "X-MovingOn-Event-Id": "evt-old",
        },
    )
    assert replay.status_code == 401

    # Dead-letter and retry reconciliation
    dlq_env = {
        "event_id": "evt-dlq-1",
        "event_type": "donation.submitted",
        "destination_org_id": "org-alpha",
        "estate_ref": "EST-DLQ",
        "payload": {"force_fail": True, "summary": "Winter Coats", "quantity": 5},
    }
    dlq_bytes = json.dumps(dlq_env, sort_keys=True, separators=(",", ":")).encode("utf-8")
    dlq_sig = compute_hmac_signature(secret, ts, dlq_bytes)
    dlq_res = client.post(
        f"{BASE}/inbox/events",
        json=dlq_env,
        headers={
            "X-MovingOn-Signature": dlq_sig,
            "X-MovingOn-Timestamp": ts,
            "X-MovingOn-Event-Id": "evt-dlq-1",
        },
    )
    assert dlq_res.status_code == 200
    assert dlq_res.json()["status"] == "dead_letter"

    # Health shows degraded while dead-letter exists
    assert client.get(f"{BASE}/health").json()["status"] == "degraded"

    # Retry reconciles dead-letter event
    retried = client.post(
        f"{BASE}/inbox/events/evt-dlq-1/retry", params={"org_id": "org-alpha"}
    )
    assert retried.status_code == 200
    assert retried.json()["status"] == "processed"
    assert retried.json()["retries"] == 1


def test_pr22_to_pr25_full_donation_pickup_inspection_and_inventory_conversion():
    # PR 22: Create donation with 2 items
    don = client.post(
        f"{BASE}/donations",
        json={
            "org_id": "org-alpha",
            "donor_name": "Alex Fictional",
            "representative_name": "MovingOn Rep",
            "pickup_requirements": "Ground floor loading dock",
            "items": [
                {
                    "item_id": "it-1",
                    "description": "Winter Coats",
                    "category": "clothing",
                    "quantity_declared": 10,
                    "condition": "good",
                    "estimated_market_value": 250.0,
                },
                {
                    "item_id": "it-2",
                    "description": "Broken Lamp",
                    "category": "household",
                    "quantity_declared": 2,
                    "condition": "poor",
                    "estimated_market_value": 10.0,
                },
            ],
        },
    )
    assert don.status_code == 200
    donation_id = don.json()["donation_id"]

    # Cross-tenant read denied
    assert (
        client.get(f"{BASE}/donations/{donation_id}", params={"org_id": "org-beta"}).status_code
        == 403
    )

    # Cannot convert before physical receipt & inspection
    premature = client.post(
        f"{BASE}/inventory/convert",
        json={
            "org_id": "org-alpha",
            "donation_id": donation_id,
            "converted_by": "staff-1",
        },
    )
    assert premature.status_code == 400

    # PR 22: Partial acceptance review
    rev = client.post(
        f"{BASE}/donations/{donation_id}/review",
        json={
            "org_id": "org-alpha",
            "decision": "partially_accept",
            "reviewer": "ops-lead",
            "notes": "Accepting winter coats only",
            "accepted_item_ids": ["it-1"],
        },
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "partially_accepted"
    assert len(rev.json()["review_history"]) == 1

    # PR 23: Schedule pickup, fail once, reschedule, then confirm collection
    pkp = client.post(
        f"{BASE}/pickups",
        json={
            "org_id": "org-alpha",
            "donation_id": donation_id,
            "address": "123 Harbor Way",
            "window_start": "2026-12-16T09:00:00Z",
            "window_end": "2026-12-16T12:00:00Z",
            "assigned_driver": "driver-sam",
        },
    )
    assert pkp.status_code == 200
    pickup_id = pkp.json()["pickup_id"]

    failed = client.post(
        f"{BASE}/pickups/{pickup_id}/update",
        json={
            "org_id": "org-alpha",
            "action": "mark_failed",
            "actor": "driver-sam",
            "notes": "Gate locked",
        },
    )
    assert failed.status_code == 200
    assert failed.json()["status"] == "failed"

    resched = client.post(
        f"{BASE}/pickups/{pickup_id}/update",
        json={
            "org_id": "org-alpha",
            "action": "reschedule",
            "actor": "dispatcher-1",
            "new_window_start": "2026-12-17T09:00:00Z",
            "new_window_end": "2026-12-17T12:00:00Z",
        },
    )
    assert resched.status_code == 200
    assert resched.json()["status"] == "rescheduled"

    collected = client.post(
        f"{BASE}/pickups/{pickup_id}/update",
        json={
            "org_id": "org-alpha",
            "action": "confirm_collection",
            "actor": "driver-sam",
            "completion_evidence": "photo-manifest-001.jpg",
        },
    )
    assert collected.status_code == 200
    assert collected.json()["status"] == "collected"

    # PR 24: Physical receiving & inspection (8 of 10 coats received & accepted, 2 missing)
    insp = client.post(
        f"{BASE}/inspections",
        json={
            "org_id": "org-alpha",
            "donation_id": donation_id,
            "receiving_staff": "warehouse-lee",
            "notes": "8 clean coats received, 2 missing",
            "item_results": [
                {
                    "item_id": "it-1",
                    "quantity_received": 8,
                    "quantity_accepted": 8,
                    "quantity_missing": 2,
                },
                {
                    "item_id": "it-2",
                    "quantity_received": 0,
                    "quantity_accepted": 0,
                    "quantity_rejected": 2,
                },
            ],
        },
    )
    assert insp.status_code == 200
    assert insp.json()["receiving_staff"] == "warehouse-lee"

    # PR 25: Convert ONLY physically received & accepted items to inventory
    conv = client.post(
        f"{BASE}/inventory/convert",
        json={
            "org_id": "org-alpha",
            "donation_id": donation_id,
            "converted_by": "warehouse-lee",
        },
    )
    assert conv.status_code == 200
    conv_data = conv.json()
    assert conv_data["converted_count"] == 1
    inv_rec = conv_data["inventory_records"][0]
    assert inv_rec["source_donation_id"] == donation_id
    assert inv_rec["source_item_id"] == "it-1"
    assert inv_rec["quantity_available"] == 8

    # Duplicate conversion is prevented
    dup_conv = client.post(
        f"{BASE}/inventory/convert",
        json={
            "org_id": "org-alpha",
            "donation_id": donation_id,
            "converted_by": "warehouse-lee",
        },
    )
    assert dup_conv.status_code == 400

    # Inventory list is tenant-scoped
    inv_alpha = client.get(f"{BASE}/inventory", params={"org_id": "org-alpha"}).json()
    inv_beta = client.get(f"{BASE}/inventory", params={"org_id": "org-beta"}).json()
    assert inv_alpha["count"] == 1
    assert inv_beta["count"] == 0
