"""Unit, API, and concurrency regression tests for PR 1.3 (5.3 Correctness and regression)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.correctness import CorrectnessEngine, redact_sensitive
from app.main import create_app


def _create_session(
    client: TestClient,
    user_id: str = "staff-bigbear-1",
    tenant_id: str = "big-bear",
    role: str = "coordinator",
    mfa_verified: bool = True,
) -> dict:
    res = client.post(
        "/api/v1/auth/session",
        json={
            "user_id": user_id,
            "tenant_id": tenant_id,
            "role": role,
            "mfa_verified": mfa_verified,
        },
    )
    assert res.status_code == 200
    return res.json()


def test_health_and_ui_routes() -> None:
    app = create_app()
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    summary = client.get("/api/v1/correctness/summary")
    assert summary.status_code == 200
    body = summary.json()
    assert body["pr"] == "PR 1.3"
    assert body["migrations"]["compatible"] is True
    assert body["controls"]["hash_chained_audit_integrity"] == "valid"

    page = client.get("/ui/correctness")
    assert page.status_code == 200
    assert "Harborlight" in page.text
    assert "PR 1.3" in page.text


def test_mfa_recovery_one_time_use_and_gating() -> None:
    app = create_app()
    client = TestClient(app)

    # Create unverified-MFA session
    sess = _create_session(client, user_id="staff-bigbear-1", mfa_verified=False)

    # Inventory mutation must be blocked until MFA is verified
    blocked = client.post(
        "/api/v1/tenants/big-bear/inventory/reserve",
        headers={
            "X-Session-Id": sess["session_id"],
            "X-CSRF-Token": sess["csrf_token"],
            "Idempotency-Key": "mfa-gate-1",
        },
        json={"item_id": "item-canned-beans", "quantity": 1},
    )
    assert blocked.status_code == 403

    # Recover MFA with valid one-time code
    rec = client.post(
        "/api/v1/auth/mfa/recover",
        headers={
            "X-Session-Id": sess["session_id"],
            "X-CSRF-Token": sess["csrf_token"],
        },
        json={"recovery_code": "BB-REC-1001"},
    )
    assert rec.status_code == 200
    assert rec.json()["confirmed"] is True
    assert rec.json()["remaining_recovery_codes"] == 1

    # Replaying the same recovery code must fail
    replay = client.post(
        "/api/v1/auth/mfa/recover",
        headers={
            "X-Session-Id": sess["session_id"],
            "X-CSRF-Token": sess["csrf_token"],
        },
        json={"recovery_code": "BB-REC-1001"},
    )
    assert replay.status_code == 400

    # Now reservation succeeds with truthful server confirmation
    ok = client.post(
        "/api/v1/tenants/big-bear/inventory/reserve",
        headers={
            "X-Session-Id": sess["session_id"],
            "X-CSRF-Token": sess["csrf_token"],
            "Idempotency-Key": "mfa-gate-2",
        },
        json={"item_id": "item-canned-beans", "quantity": 2},
    )
    assert ok.status_code == 200
    assert ok.json()["confirmed"] is True
    assert ok.json()["audit_hash"]


def test_rbac_and_tenant_isolation() -> None:
    app = create_app()
    client = TestClient(app)

    viewer = _create_session(client, user_id="viewer-1", tenant_id="big-bear", role="viewer")
    other = _create_session(client, user_id="staff-other", tenant_id="other-pantry", role="admin")

    # Viewer can read own tenant inventory
    assert (
        client.get(
            "/api/v1/tenants/big-bear/inventory",
            headers={"X-Session-Id": viewer["session_id"]},
        ).status_code
        == 200
    )

    # Viewer cannot reserve inventory or read audit logs
    assert (
        client.post(
            "/api/v1/tenants/big-bear/inventory/reserve",
            headers={
                "X-Session-Id": viewer["session_id"],
                "X-CSRF-Token": viewer["csrf_token"],
                "Idempotency-Key": "viewer-try-1",
            },
            json={"item_id": "item-canned-beans", "quantity": 1},
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/audit/verify",
            headers={"X-Session-Id": viewer["session_id"]},
        ).status_code
        == 403
    )

    # Other-tenant admin cannot read or mutate big-bear inventory
    assert (
        client.get(
            "/api/v1/tenants/big-bear/inventory",
            headers={"X-Session-Id": other["session_id"]},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/tenants/big-bear/inventory/reserve",
            headers={
                "X-Session-Id": other["session_id"],
                "X-CSRF-Token": other["csrf_token"],
                "Idempotency-Key": "cross-tenant-1",
            },
            json={"item_id": "item-canned-beans", "quantity": 1},
        ).status_code
        == 403
    )


def test_csrf_validation_and_input_validation() -> None:
    app = create_app()
    client = TestClient(app)
    sess = _create_session(client)

    # Missing CSRF token -> 403
    no_csrf = client.post(
        "/api/v1/tenants/big-bear/inventory/reserve",
        headers={
            "X-Session-Id": sess["session_id"],
            "Idempotency-Key": "csrf-1",
        },
        json={"item_id": "item-canned-beans", "quantity": 1},
    )
    assert no_csrf.status_code == 403

    # Invalid quantity -> 422
    bad_qty = client.post(
        "/api/v1/tenants/big-bear/inventory/reserve",
        headers={
            "X-Session-Id": sess["session_id"],
            "X-CSRF-Token": sess["csrf_token"],
            "Idempotency-Key": "qty-bad-1",
        },
        json={"item_id": "item-canned-beans", "quantity": 0},
    )
    assert bad_qty.status_code == 422


def test_rate_limiting_enforced() -> None:
    app = create_app(rate_limit_max=2, rate_limit_window=60.0)
    client = TestClient(app)

    assert _create_session(client)["confirmed"] is True
    assert _create_session(client)["confirmed"] is True

    # 3rd session creation within window must be rate-limited (429)
    limited = client.post(
        "/api/v1/auth/session",
        json={"user_id": "staff-3", "tenant_id": "big-bear", "role": "volunteer"},
    )
    assert limited.status_code == 429


def test_idempotency_prevents_double_reservation() -> None:
    app = create_app()
    client = TestClient(app)
    sess = _create_session(client)

    headers = {
        "X-Session-Id": sess["session_id"],
        "X-CSRF-Token": sess["csrf_token"],
        "Idempotency-Key": "idem-fixed-key-1",
    }
    first = client.post(
        "/api/v1/tenants/big-bear/inventory/reserve",
        headers=headers,
        json={"item_id": "item-rice-5lb", "quantity": 5},
    )
    second = client.post(
        "/api/v1/tenants/big-bear/inventory/reserve",
        headers=headers,
        json={"item_id": "item-rice-5lb", "quantity": 5},
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["idempotent_replay"] is False
    assert second.json()["idempotent_replay"] is True
    # Stock must only be decremented once (45 - 5 = 40)
    assert second.json()["available"] == 40
    assert second.json()["reserved"] == 5


def test_inventory_concurrency_no_oversell() -> None:
    engine = CorrectnessEngine()
    engine.seed_inventory_item("big-bear", "item-milk", "Shelf-Stable Milk", "cartons", 10)

    def attempt(idx: int) -> bool:
        try:
            engine.reserve_inventory(
                tenant_id="big-bear",
                actor_id=f"worker-{idx}",
                item_id="item-milk",
                quantity=3,
                idempotency_key=f"conc-{idx}",
            )
            return True
        except OverflowError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))

    # With 10 on hand and qty=3 per request, at most 3 reservations (9 units) can succeed
    assert sum(results) == 3
    item = engine.inventory[("big-bear", "item-milk")]
    assert item.reserved == 9
    assert item.available == 1


def test_sensitive_data_redaction_and_audit_chain_integrity() -> None:
    raw = "Caller jane.doe@example.org SSN 123-45-6789 phone 909-555-0199 token=supersecret123"
    cleaned = redact_sensitive(raw)
    assert "jane.doe@example.org" not in cleaned
    assert "123-45-6789" not in cleaned
    assert "909-555-0199" not in cleaned
    assert "supersecret123" not in cleaned
    assert "[REDACTED-EMAIL]" in cleaned
    assert "[REDACTED-SSN]" in cleaned
    assert "[REDACTED-PHONE]" in cleaned

    app = create_app()
    client = TestClient(app)
    sess = _create_session(client, role="admin")

    client.post(
        "/api/v1/tenants/big-bear/inventory/reserve",
        headers={
            "X-Session-Id": sess["session_id"],
            "X-CSRF-Token": sess["csrf_token"],
            "Idempotency-Key": "redact-1",
        },
        json={
            "item_id": "item-oats",
            "quantity": 1,
            "note": "Contact helper@example.com or 909-555-0142",
        },
    )

    audit = client.get("/api/v1/audit/verify", headers={"X-Session-Id": sess["session_id"]})
    assert audit.status_code == 200
    data = audit.json()
    assert data["chain_valid"] is True
    last_entry = data["entries"][-1]
    assert "helper@example.com" not in last_entry["detail"]
    assert "909-555-0142" not in last_entry["detail"]

    # Tampering with an entry must break chain verification
    app.state.correctness_engine.audit._entries[-1].detail = "tampered"
    valid, _ = app.state.correctness_engine.audit.verify_chain()
    assert valid is False
