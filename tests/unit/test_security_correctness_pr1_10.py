"""Unit and API tests for PR 1.10 — Security is part of correctness."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.security_correctness_engine import (  # noqa: E402
    scrub_log_payload,
    scrub_log_text,
    security_correctness_engine,
)

from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def reset_engine() -> None:
    security_correctness_engine.reset()


def test_invariants_cannot_be_weakened() -> None:
    ok = security_correctness_engine.verify_invariants(
        {"rls_enforced": True, "auth_required": True, "mfa_enforced": True}
    )
    assert ok["passed"] is True
    assert ok["violations"] == []

    blocked = security_correctness_engine.verify_invariants(
        {"rls_enforced": False, "csrf_protected": False},
        actor="dev-bypass",
    )
    assert blocked["passed"] is False
    assert len(blocked["violations"]) == 2
    assert security_correctness_engine.summary()["blocked_weakening_attempts"] == 1


def test_tenant_isolation_and_narrow_cross_org_grants() -> None:
    same = security_correctness_engine.evaluate_tenant_access(
        actor_org_id="org-a",
        record_org_id="org-a",
        resource_type="donation",
        action="read",
    )
    assert same["allowed"] is True
    assert same["mode"] == "same_tenant"

    denied = security_correctness_engine.evaluate_tenant_access(
        actor_org_id="org-a",
        record_org_id="org-b",
        resource_type="donation",
        action="read",
    )
    assert denied["allowed"] is False
    assert denied["mode"] == "cross_tenant_denied"

    with pytest.raises(ValueError):
        security_correctness_engine.create_cross_org_grant(
            source_org_id="org-a",
            target_org_id="org-b",
            resource_type="*",
            allowed_actions=["read"],
            granted_by="admin",
            reason="too broad",
        )

    grant = security_correctness_engine.create_cross_org_grant(
        source_org_id="org-a",
        target_org_id="org-b",
        resource_type="donation",
        allowed_actions=["read"],
        granted_by="admin-b",
        reason="Partner handoff",
        ttl_minutes=30,
    )
    allowed = security_correctness_engine.evaluate_tenant_access(
        actor_org_id="org-a",
        record_org_id="org-b",
        resource_type="donation",
        action="read",
        grant_id=grant["grant_id"],
    )
    assert allowed["allowed"] is True
    assert allowed["mode"] == "scoped_cross_org_grant"

    wrong_action = security_correctness_engine.evaluate_tenant_access(
        actor_org_id="org-a",
        record_org_id="org-b",
        resource_type="donation",
        action="delete",
        grant_id=grant["grant_id"],
    )
    assert wrong_action["allowed"] is False


def test_external_secret_hashed_and_never_echoed() -> None:
    with pytest.raises(ValueError):
        security_correctness_engine.register_secret(
            org_id="org-a",
            provider="movingon",
            label="short",
            secret_value="too-short",
        )

    raw_secret = "envior-movingon-super-secret-token-9876543210"
    meta = security_correctness_engine.register_secret(
        org_id="org-a",
        provider="movingon",
        label="MovingOn Webhook Secret",
        secret_value=raw_secret,
    )
    assert meta["plaintext_stored"] is False
    assert raw_secret not in str(meta)
    assert "..." in meta["fingerprint"]


def test_log_scrubbing_redacts_bearer_tokens_and_secrets() -> None:
    raw = "Authorization: Bearer abc.def.ghi api_key=sk-live-1234567890abcdef"
    cleaned, count = scrub_log_text(raw)
    assert "abc.def.ghi" not in cleaned
    assert "sk-live-1234567890abcdef" not in cleaned
    assert count >= 2

    payload, p_count = scrub_log_payload(
        {
            "authorization": "Bearer secret-token-123",
            "nested": {"password": "my-password", "safe": "ok"},
        }
    )
    assert payload["authorization"] == "[REDACTED]"
    assert payload["nested"]["password"] == "[REDACTED]"
    assert payload["nested"]["safe"] == "ok"
    assert p_count == 2


def test_live_control_plane_security_correctness_routes() -> None:
    client = TestClient(app)

    res = client.get("/api/v1/security-correctness/summary")
    assert res.status_code == 200
    body = res.json()
    assert body["pr"] == "PR 1.10"
    assert body["all_invariants_enforced"] is True

    inv = client.post(
        "/api/v1/security-correctness/invariants/verify",
        json={"proposed_config": {"mfa_enforced": False}, "actor": "test"},
    )
    assert inv.status_code == 200
    assert inv.json()["passed"] is False

    scrub = client.post(
        "/api/v1/security-correctness/logs/scrub",
        json={"message": "Bearer topsecret1234567890", "payload": {"token": "xyz"}},
    )
    assert scrub.status_code == 200
    assert "topsecret1234567890" not in scrub.json()["scrubbed_message"]
    assert scrub.json()["scrubbed_payload"]["token"] == "[REDACTED]"

    audit = client.get("/api/v1/security-correctness/audit")
    assert audit.status_code == 200
    assert audit.json()["count"] >= 1
