"""Unit, API, and UI tests for PR 1.21 — 9.3 Backup, restore, and disaster recovery."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.backup_dr import BackupCredential, BackupDRService, ObjectFileEntry
from app.main import create_app


def _make_client() -> TestClient:
    return TestClient(create_app())


def test_encrypted_backup_creation_and_integrity_verification() -> None:
    client = _make_client()
    payload = {
        "source_environment": "production",
        "credential": {
            "credential_id": "cred-prod-backup-writer-02",
            "scope": "backup_writer",
            "environment": "production",
            "least_privilege": True,
        },
        "kms_key_id": "kms://harborlight/prod-backup-key-v2",
        "encrypted": True,
        "files": [
            {
                "object_key": "receipts/2026/donation-099.pdf",
                "size_bytes": 12040,
                "sha256": hashlib.sha256(b"donation-099").hexdigest(),
                "encrypted": True,
            }
        ],
    }
    resp = client.post("/api/v1/backup-dr/backups", json=payload)
    assert resp.status_code == 201
    created = resp.json()
    assert created["encrypted"] is True
    assert created["versioning_enabled"] is True
    assert created["retention_days"] >= 7
    assert len(created["manifest_sha256"]) == 64

    verify_resp = client.post(f"/api/v1/backup-dr/backups/{created['backup_id']}/verify")
    assert verify_resp.status_code == 200
    verified = verify_resp.json()
    assert verified["integrity_valid"] is True
    assert verified["status"] == "completed"


def test_rejects_unencrypted_backup_and_unencrypted_file() -> None:
    client = _make_client()
    base_cred = {
        "credential_id": "cred-prod-backup-writer-03",
        "scope": "backup_writer",
        "environment": "production",
        "least_privilege": True,
    }
    resp_unenc = client.post(
        "/api/v1/backup-dr/backups",
        json={
            "source_environment": "production",
            "credential": base_cred,
            "kms_key_id": "kms://harborlight/prod-key",
            "encrypted": False,
        },
    )
    assert resp_unenc.status_code == 400

    resp_unenc_file = client.post(
        "/api/v1/backup-dr/backups",
        json={
            "source_environment": "production",
            "credential": base_cred,
            "kms_key_id": "kms://harborlight/prod-key",
            "encrypted": True,
            "files": [
                {
                    "object_key": "uploads/raw.pdf",
                    "size_bytes": 1024,
                    "sha256": hashlib.sha256(b"raw").hexdigest(),
                    "encrypted": False,
                }
            ],
        },
    )
    assert resp_unenc_file.status_code == 400


def test_enforces_least_privilege_credentials_and_blocks_cross_env_reuse() -> None:
    client = _make_client()
    # Admin root credential must be rejected
    resp_admin = client.post(
        "/api/v1/backup-dr/backups",
        json={
            "source_environment": "production",
            "credential": {
                "credential_id": "cred-root-admin",
                "scope": "admin_root",
                "environment": "production",
                "least_privilege": False,
            },
            "kms_key_id": "kms://harborlight/prod-key",
        },
    )
    assert resp_admin.status_code == 403

    # Cross-environment credential reuse must be rejected
    resp_cross = client.post(
        "/api/v1/backup-dr/backups",
        json={
            "source_environment": "production",
            "credential": {
                "credential_id": "cred-demo-writer",
                "scope": "backup_writer",
                "environment": "demo",
                "least_privilege": True,
            },
            "kms_key_id": "kms://harborlight/prod-key",
        },
    )
    assert resp_cross.status_code == 403


def test_restore_drill_to_isolated_env_and_blocks_prod_to_demo_or_dev() -> None:
    client = _make_client()
    backups = client.get("/api/v1/backup-dr/backups").json()["backups"]
    prod_backup_id = backups[0]["backup_id"]

    # Production -> demo must be strictly blocked
    for forbidden_env in ("demo", "development"):
        blocked = client.post(
            "/api/v1/backup-dr/restore-drills",
            json={
                "backup_id": prod_backup_id,
                "target_environment": forbidden_env,
                "operator": "ops-lead",
            },
        )
        assert blocked.status_code == 403
        assert "never be copied" in blocked.json()["detail"]

    # Production -> isolated_restore_drill succeeds and validates all 7 checks + RTO
    drill_resp = client.post(
        "/api/v1/backup-dr/restore-drills",
        json={
            "backup_id": prod_backup_id,
            "target_environment": "isolated_restore_drill",
            "operator": "Big Bear Operations Lead",
            "simulated_elapsed_seconds": 38.0,
        },
    )
    assert drill_resp.status_code == 201
    drill = drill_resp.json()
    assert drill["overall_passed"] is True
    assert drill["rto_met"] is True
    check_names = {c["name"] for c in drill["checks"]}
    assert {
        "backup_encryption_and_integrity",
        "isolated_environment_boundary",
        "restored_records_reconciliation",
        "restored_files_and_attachments",
        "permissions_and_roles",
        "schema_migrations",
        "application_startup_smoke",
    }.issubset(check_names)
    assert all(c["passed"] for c in drill["checks"])


def test_tampering_failed_backup_and_rpo_staleness_monitoring() -> None:
    svc = BackupDRService()
    cred = BackupCredential(
        credential_id="cred-prod-writer",
        scope="backup_writer",
        environment="production",
        least_privilege=True,
    )
    failed = svc.create_backup(
        source_environment="production",
        credential=cred,
        kms_key_id="kms://harborlight/prod-key",
        simulate_failure="S3 object lock timeout",
    )
    # Tamper with a completed backup's table count to trigger integrity failure
    good = svc.create_backup(
        source_environment="production",
        credential=cred,
        kms_key_id="kms://harborlight/prod-key",
        files=[
            ObjectFileEntry(
                object_key="docs/check.pdf",
                size_bytes=512,
                sha256=hashlib.sha256(b"check").hexdigest(),
                encrypted=True,
            )
        ],
    )
    good.database.table_counts["households"] += 999
    verified = svc.verify_backup(good.backup_id)
    assert verified.integrity_valid is False
    assert verified.status == "corrupted"

    # Simulate time advancing past RPO window
    future_time = datetime.now(timezone.utc) + timedelta(minutes=svc.policy.rpo_minutes + 15)
    summary = svc.get_monitoring_summary(now=future_time)
    assert summary["healthy"] is False
    alert_codes = {a["code"] for a in summary["alerts"]}
    assert "BACKUP_FAILED" in alert_codes
    assert "BACKUP_INTEGRITY_FAILED" in alert_codes
    assert "RPO_EXCEEDED" in alert_codes
    assert failed.status == "failed"


def test_rollback_and_policy_update_and_ui_view() -> None:
    client = _make_client()
    # Update DR policy
    policy_resp = client.put(
        "/api/v1/backup-dr/policy",
        json={
            "rpo_minutes": 30,
            "rto_minutes": 90,
            "restore_owner": "Big Bear Site Director",
            "retention_days": 45,
        },
    )
    assert policy_resp.status_code == 200
    assert policy_resp.json()["rpo_minutes"] == 30
    assert policy_resp.json()["restore_owner"] == "Big Bear Site Director"

    # Create a second backup and test rollback to the first verified backup
    backups = client.get("/api/v1/backup-dr/backups").json()["backups"]
    first_id = backups[0]["backup_id"]
    second_resp = client.post(
        "/api/v1/backup-dr/backups",
        json={
            "source_environment": "production",
            "credential": {
                "credential_id": "cred-prod-writer-rbk",
                "scope": "backup_writer",
                "environment": "production",
                "least_privilege": True,
            },
            "kms_key_id": "kms://harborlight/prod-key",
        },
    )
    second_id = second_resp.json()["backup_id"]

    rbk_resp = client.post(
        "/api/v1/backup-dr/rollback",
        json={
            "from_backup_id": second_id,
            "to_backup_id": first_id,
            "target_environment": "isolated_restore_drill",
            "operator": "Big Bear Site Director",
        },
    )
    assert rbk_resp.status_code == 201
    assert rbk_resp.json()["passed"] is True

    # Verify UI view renders cleanly
    ui_resp = client.get("/ui/backup-dr")
    assert ui_resp.status_code == 200
    assert "PR 1.21" in ui_resp.text
    assert "Backup, Restore &amp; Disaster Recovery" in ui_resp.text
    assert "Environment Isolation Policy" in ui_resp.text
    assert "Big Bear Site Director" in ui_resp.text
