"""Unit, API, security, and isolated recovery drill tests for PR QA-37."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.disaster_recovery_models import (
    ApprovalStatus,
    BackupCreateRequest,
    BackupStatus,
    DrillStatus,
    EmergencyAccessRequest,
    RestoreTestRequest,
)
from app.disaster_recovery_service import get_dr_service, reset_dr_service
from app.main import app


@pytest.fixture(autouse=True)
def _clean_dr_state() -> None:
    reset_dr_service()


client = TestClient(app)
ADMIN_HEADERS = {"X-User-Role": "admin"}
READONLY_HEADERS = {"X-User-Role": "readonly"}


def test_default_targets_require_org_approval_and_can_be_recorded() -> None:
    resp = client.get("/api/v1/disaster-recovery/targets", headers=ADMIN_HEADERS)
    assert resp.status_code == 200
    data = resp.json()
    assert data["rto_minutes"] == 60
    assert data["rpo_minutes"] == 15
    assert data["approval_status"] == "pending_org_approval"

    # Update proposed targets resets approval to pending
    upd = client.put(
        "/api/v1/disaster-recovery/targets",
        json={"rto_minutes": 45, "rpo_minutes": 10, "retention_days": 45, "notes": "Proposed for winter peak"},
        headers=ADMIN_HEADERS,
    )
    assert upd.status_code == 200
    assert upd.json()["rto_minutes"] == 45
    assert upd.json()["approval_status"] == "pending_org_approval"

    # Record organizational approval
    appr = client.post(
        "/api/v1/disaster-recovery/targets/approval",
        json={"status": "approved", "approved_by": "Big Bear Executive Director", "notes": "Signed off"},
        headers=ADMIN_HEADERS,
    )
    assert appr.status_code == 200
    assert appr.json()["approval_status"] == ApprovalStatus.APPROVED.value
    assert appr.json()["approved_by"] == "Big Bear Executive Director"


def test_encrypted_backup_creation_and_integrity_verification() -> None:
    create_resp = client.post(
        "/api/v1/disaster-recovery/backups",
        json={"label": "nightly-encrypted", "initiated_by": "scheduler"},
        headers=ADMIN_HEADERS,
    )
    assert create_resp.status_code == 201
    bkp = create_resp.json()
    assert bkp["encrypted"] is True
    assert bkp["status"] == BackupStatus.VERIFIED.value
    assert bkp["record_count"] > 0

    verify_resp = client.post(
        f"/api/v1/disaster-recovery/backups/{bkp['backup_id']}/verify",
        headers=ADMIN_HEADERS,
    )
    assert verify_resp.status_code == 200
    res = verify_resp.json()
    assert res["valid"] is True
    assert res["checksum_match"] is True
    assert res["hmac_valid"] is True
    assert res["decryption_ok"] is True


def test_backup_tampering_detected_and_restore_aborted() -> None:
    svc = get_dr_service()
    bkp = svc.create_encrypted_backup(BackupCreateRequest(label="tamper-test", initiated_by="tester"))

    # Corrupt a byte in the encrypted backup file on disk
    fpath = svc.backup_files[bkp.backup_id]
    raw = bytearray(fpath.read_bytes())
    raw[-1] ^= 0xFF
    fpath.write_bytes(bytes(raw))

    integrity = svc.verify_backup_integrity(bkp.backup_id, actor="tester")
    assert integrity.valid is False
    assert integrity.checksum_match is False
    assert integrity.hmac_valid is False
    assert svc.backups[bkp.backup_id].status == BackupStatus.CORRUPTED

    restore = svc.test_isolated_restore(RestoreTestRequest(backup_id=bkp.backup_id, initiated_by="tester"))
    assert restore.status == DrillStatus.FAIL
    assert restore.db_recovered is False


def test_retention_verification_and_pruning_expired_backups() -> None:
    svc = get_dr_service()
    active = svc.create_encrypted_backup(BackupCreateRequest(label="active-bkp", initiated_by="tester"))
    old = svc.create_encrypted_backup(BackupCreateRequest(label="expired-bkp", initiated_by="tester"))
    svc.backups[old.backup_id].expires_at = svc.backups[old.backup_id].created_at - timedelta(days=1)

    check = svc.verify_retention(prune_expired=False, actor="tester")
    assert check.expired_backups == 1
    assert check.compliant is False

    pruned = svc.verify_retention(prune_expired=True, actor="tester")
    assert pruned.compliant is True
    assert old.backup_id in pruned.pruned_backup_ids
    assert active.backup_id in svc.backups
    assert old.backup_id not in svc.backups


def test_emergency_break_glass_access_issue_verify_and_revoke() -> None:
    svc = get_dr_service()
    session, token = svc.issue_emergency_access(
        EmergencyAccessRequest(
            requested_by="oncall-admin",
            reason="Primary SSO outage during morning distribution",
            duration_minutes=20,
        )
    )
    assert session.active is True
    assert svc.verify_emergency_token(session.session_id, token) is True
    assert svc.verify_emergency_token(session.session_id, "wrong-token") is False

    revoked = svc.revoke_emergency_access(session.session_id, revoked_by="exec-director")
    assert revoked.active is False
    assert svc.verify_emergency_token(session.session_id, token) is False


def test_complete_isolated_recovery_drill_passes_and_meets_rto() -> None:
    resp = client.post(
        "/api/v1/disaster-recovery/drills?executed_by=qa-dr-lead",
        headers=ADMIN_HEADERS,
    )
    assert resp.status_code == 201
    report = resp.json()
    assert report["overall_status"] == "PASS"
    assert report["rto_met"] is True
    assert len(report["steps"]) == 5
    assert all(step["passed"] for step in report["steps"])

    # Verify audit trail recorded drill events
    audit_resp = client.get("/api/v1/disaster-recovery/audit", headers=ADMIN_HEADERS)
    assert audit_resp.status_code == 200
    assert len(audit_resp.json()) >= 5


def test_dr_rbac_blocks_unauthorized_mutations_and_ui_routes_render() -> None:
    # Readonly can read targets, escalation, and fallback procedures
    assert client.get("/api/v1/disaster-recovery/targets", headers=READONLY_HEADERS).status_code == 200
    assert client.get("/api/v1/disaster-recovery/escalation", headers=READONLY_HEADERS).status_code == 200
    assert client.get("/api/v1/disaster-recovery/fallback-procedures", headers=READONLY_HEADERS).status_code == 200

    # Readonly cannot create backups or run drills
    assert client.post(
        "/api/v1/disaster-recovery/backups",
        json={"label": "unauthorized", "initiated_by": "readonly"},
        headers=READONLY_HEADERS,
    ).status_code == 403
    assert client.post("/api/v1/disaster-recovery/drills", headers=READONLY_HEADERS).status_code == 403

    # UI routes render cleanly
    ui1 = client.get("/disaster-recovery")
    ui2 = client.get("/ui/disaster-recovery")
    assert ui1.status_code == 200
    assert ui2.status_code == 200
    assert "PR QA-37: Disaster Recovery" in ui1.text
