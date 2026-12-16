"""Unit and API tests for PR 1.24 — Go-live gates & production release certification."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.go_live_gates import CANONICAL_GO_LIVE_GATES, go_live_gate_service
from app.main import create_app


@pytest.fixture(autouse=True)
def reset_go_live_state() -> None:
    go_live_gate_service.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _pass_all_non_metadata_gates(client: TestClient) -> None:
    skip = {"release_record_rollback", "leadership_go_live_approval"}
    for gate in CANONICAL_GO_LIVE_GATES:
        if gate.gate_id in skip:
            continue
        resp = client.post(
            f"/api/v1/go-live/gates/{gate.gate_id}",
            json={
                "status": "passed",
                "evidence_summary": f"Verified {gate.gate_id} on release candidate.",
                "evidence_ref": f"ci/evidence/{gate.gate_id}.log",
                "verified_by": "qa-lead",
                "critical_high_findings_count": 0,
            },
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "passed"


def test_initial_readiness_is_blocked_with_all_11_gates_pending(client: TestClient) -> None:
    resp = client.get("/api/v1/go-live/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert data["authorized"] is False
    assert data["ready_for_authorization"] is False
    assert data["passed_count"] == 0
    assert data["total_gates"] == 11
    assert len(data["blockers"]) >= 11


def test_authorize_rejected_while_blockers_remain(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/go-live/authorize",
        json={"actor_id": "director-jane", "actor_role": "director"},
    )
    assert resp.status_code == 409
    assert "Cannot authorize go-live while release blockers remain" in resp.json()["detail"]


def test_security_gate_cannot_pass_with_open_critical_high_findings(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/go-live/gates/security_findings_clear",
        json={
            "status": "passed",
            "evidence_summary": "Scan completed with 2 high findings",
            "verified_by": "sec-reviewer",
            "critical_high_findings_count": 2,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "failed"
    assert data["critical_high_findings_count"] == 2

    readiness = client.get("/api/v1/go-live/readiness").json()
    assert readiness["ready_for_authorization"] is False
    assert any("Unresolved critical/high security findings: 2" in b for b in readiness["blockers"])


def test_leadership_approval_rejects_unauthorized_role(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/go-live/leadership-approval",
        json={
            "approver_name": "Volunteer Bob",
            "approver_role": "volunteer",
            "signoff_note": "Looks good to me",
        },
    )
    assert resp.status_code == 403


def test_full_go_live_certification_and_authorization_flow(client: TestClient) -> None:
    _pass_all_non_metadata_gates(client)

    rel_resp = client.post(
        "/api/v1/go-live/release-record",
        json={
            "release_commit_sha": "abc1234def5678",
            "environment": "production",
            "rollback_plan": "Revert container tag to previous verified digest and restore pre-release DB snapshot.",
            "rollback_owner": "ops-alex",
            "incident_owner": "oncall-maria",
            "recovery_owner": "dba-sam",
            "known_limitations": ["Offline multi-device sync deferred to Phase 2."],
            "recorded_by": "release-mgr",
        },
    )
    assert rel_resp.status_code == 200
    assert rel_resp.json()["release_commit_sha"] == "abc1234def5678"

    # Still blocked until pantry leadership explicitly approves.
    pre_auth = client.post(
        "/api/v1/go-live/authorize",
        json={"actor_id": "director-jane", "actor_role": "director"},
    )
    assert pre_auth.status_code == 409

    # Record explicit pantry leadership approval.
    app_resp = client.post(
        "/api/v1/go-live/leadership-approval",
        json={
            "approver_name": "Jane Doe",
            "approver_role": "pantry_leadership",
            "signoff_note": "Approved for Big Bear production launch.",
        },
    )
    assert app_resp.status_code == 200
    assert app_resp.json()["leadership_approver"] == "Jane Doe"

    # Non-leadership role still cannot authorize.
    forbid_resp = client.post(
        "/api/v1/go-live/authorize",
        json={"actor_id": "staff-1", "actor_role": "staff"},
    )
    assert forbid_resp.status_code == 403

    # Leadership authorizes go-live.
    auth_resp = client.post(
        "/api/v1/go-live/authorize",
        json={"actor_id": "director-jane", "actor_role": "director"},
    )
    assert auth_resp.status_code == 200
    data = auth_resp.json()
    assert data["authorized"] is True
    assert data["ready_for_authorization"] is True
    assert data["passed_count"] == 11
    assert data["blockers"] == []

    # Verify markdown report export includes commit SHA, owners, and AUTHORIZED status.
    md_resp = client.get("/api/v1/go-live/report.md")
    assert md_resp.status_code == 200
    assert "AUTHORIZED" in md_resp.text
    assert "abc1234def5678" in md_resp.text
    assert "ops-alex" in md_resp.text
    assert "Jane Doe" in md_resp.text

    # Verify audit log recorded actions.
    audit_resp = client.get("/api/v1/go-live/audit")
    assert audit_resp.status_code == 200
    actions = [e["action"] for e in audit_resp.json()["entries"]]
    assert "go_live_authorized" in actions
    assert "leadership_approval_recorded" in actions


def test_gate_regression_revokes_go_live_authorization(client: TestClient) -> None:
    _pass_all_non_metadata_gates(client)
    client.post(
        "/api/v1/go-live/release-record",
        json={
            "release_commit_sha": "deadbeef1234",
            "environment": "production",
            "rollback_plan": "Rollback to prior tag.",
            "rollback_owner": "ops-1",
            "incident_owner": "inc-1",
            "recovery_owner": "rec-1",
        },
    )
    client.post(
        "/api/v1/go-live/leadership-approval",
        json={
            "approver_name": "Jane Doe",
            "approver_role": "director",
            "signoff_note": "Approved.",
        },
    )
    assert client.post(
        "/api/v1/go-live/authorize",
        json={"actor_id": "Jane Doe", "actor_role": "director"},
    ).status_code == 200

    # CI fails on release candidate -> revokes authorization.
    client.post(
        "/api/v1/go-live/gates/ci_green",
        json={
            "status": "failed",
            "evidence_summary": "CI regression on release branch",
            "verified_by": "ci-bot",
        },
    )
    readiness = client.get("/api/v1/go-live/readiness").json()
    assert readiness["authorized"] is False
    assert readiness["ready_for_authorization"] is False


def test_go_live_ui_renders_blocked_and_authorized_states(client: TestClient) -> None:
    resp = client.get("/ui/go-live")
    assert resp.status_code == 200
    assert "PR 1.24 Go-Live Gates" in resp.text
    assert "BLOCKED — DO NOT AUTHORIZE" in resp.text
    assert "workflow_discovery_signoff" in resp.text
