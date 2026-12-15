"""Unit and live API tests for PR 1.2 — Phase 2 Security, Reliability, and Operations."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from packages.common_models.security_reliability_ops import (
    AuditEventRecord,
    AuditReplicationRequest,
    BackupVerificationRequest,
    IncidentAlertCreate,
    PartnerTokenIssueRequest,
    PartnerTokenVerifyRequest,
    TenantAccessCheck,
    TenantSecurityAuditRequest,
)
from workers.intelligence.security_reliability_ops import SecurityReliabilityOpsService

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.main import app  # noqa: E402


def test_tenant_security_audit_detects_cross_tenant_rls_and_revoked_membership() -> None:
    svc = SecurityReliabilityOpsService()
    result = svc.audit_tenant_security(
        TenantSecurityAuditRequest(
            checks=[
                TenantAccessCheck(
                    actor_tenant_id="org-a",
                    resource_tenant_id="org-a",
                    resource_type="donation",
                    resource_id="don-1",
                    action="read",
                    rls_enforced=True,
                    membership_active=True,
                ),
                TenantAccessCheck(
                    actor_tenant_id="org-a",
                    resource_tenant_id="org-b",
                    resource_type="donation",
                    resource_id="don-2",
                    action="write",
                    rls_enforced=True,
                    membership_active=True,
                ),
                TenantAccessCheck(
                    actor_tenant_id="org-a",
                    resource_tenant_id="org-a",
                    resource_type="inventory",
                    resource_id="inv-1",
                    action="read",
                    rls_enforced=True,
                    membership_active=False,
                ),
                TenantAccessCheck(
                    actor_tenant_id="org-a",
                    resource_tenant_id="org-a",
                    resource_type="audit_log",
                    resource_id="aud-1",
                    action="export",
                    rls_enforced=False,
                    membership_active=True,
                ),
            ]
        )
    )
    assert result.total_checks == 4
    assert result.denied_cross_tenant == 1
    assert result.revoked_membership_denials == 1
    assert result.rls_violations == 1
    assert result.passed is False
    assert result.findings[0].allowed is True
    assert result.findings[1].violation_code == "CROSS_TENANT_DENIED"
    assert result.findings[2].violation_code == "MEMBERSHIP_REVOKED"
    assert result.findings[3].violation_code == "RLS_NOT_ENFORCED"


def test_partner_token_single_use_replay_revocation_and_rate_limit() -> None:
    svc = SecurityReliabilityOpsService(partner_rate_limit_per_minute=2)
    issued = svc.issue_partner_token(
        PartnerTokenIssueRequest(
            partner_id="movingon",
            organization_id="org-harborlight",
            scope="handoff:confirm",
            ttl_seconds=300,
        )
    )
    assert len(issued.raw_token) >= 32

    first = svc.verify_and_consume_partner_token(
        PartnerTokenVerifyRequest(
            raw_token=issued.raw_token,
            partner_id="movingon",
            required_scope="handoff:confirm",
        )
    )
    assert first.valid is True
    assert first.organization_id == "org-harborlight"

    replay = svc.verify_and_consume_partner_token(
        PartnerTokenVerifyRequest(
            raw_token=issued.raw_token,
            partner_id="movingon",
            required_scope="handoff:confirm",
        )
    )
    assert replay.valid is False
    assert replay.replay_detected is True

    rate_limited = svc.verify_and_consume_partner_token(
        PartnerTokenVerifyRequest(
            raw_token=issued.raw_token,
            partner_id="movingon",
            required_scope="handoff:confirm",
        )
    )
    assert rate_limited.valid is False
    assert rate_limited.rate_limited is True

    issued_2 = svc.issue_partner_token(
        PartnerTokenIssueRequest(
            partner_id="partner-b",
            organization_id="org-harborlight",
            scope="handoff:confirm",
            ttl_seconds=300,
        )
    )
    assert svc.revoke_partner_token(issued_2.token_id) is True
    revoked_check = svc.verify_and_consume_partner_token(
        PartnerTokenVerifyRequest(
            raw_token=issued_2.raw_token,
            partner_id="partner-b",
            required_scope="handoff:confirm",
        )
    )
    assert revoked_check.valid is False
    assert "revoked" in revoked_check.reason.lower()


def test_audit_replication_idempotency_and_chain_integrity() -> None:
    svc = SecurityReliabilityOpsService()
    batch = AuditReplicationRequest(
        batch_id="batch-001",
        destination="s3-immutable-audit",
        events=[
            AuditEventRecord(
                sequence=2,
                event_id="evt-2",
                organization_id="org-1",
                action="inventory.reserve",
                actor="staff-1",
            ),
            AuditEventRecord(
                sequence=1,
                event_id="evt-1",
                organization_id="org-1",
                action="donation.accept",
                actor="staff-1",
            ),
        ],
    )
    first = svc.replicate_audit_events(batch)
    assert first.idempotent_replay is False
    assert first.accepted_events == 2
    assert first.checkpoint.last_sequence == 2
    assert first.checkpoint.replicated_count == 2
    assert len(first.checkpoint.chain_hash) == 64

    replay = svc.replicate_audit_events(batch)
    assert replay.idempotent_replay is True
    assert replay.accepted_events == 0
    assert replay.checkpoint.chain_hash == first.checkpoint.chain_hash


def test_backup_verification_and_ops_health_snapshot() -> None:
    svc = SecurityReliabilityOpsService()
    sample = "harborlight-pg-dump-v1"
    good_sha = hashlib.sha256(sample.encode("utf-8")).hexdigest()

    ok = svc.verify_backup_and_restore(
        BackupVerificationRequest(
            backup_id="bkp-001",
            organization_id="org-1",
            payload_sample=sample,
            expected_sha256=good_sha,
            encrypted=True,
            kms_key_id="arn:aws:kms:us-west-2:123456789012:key/demo",
            rpo_seconds=120,
            rto_seconds=420,
        )
    )
    assert ok.checksum_valid is True
    assert ok.encryption_valid is True
    assert ok.restore_verified is True

    bad = svc.verify_backup_and_restore(
        BackupVerificationRequest(
            backup_id="bkp-002",
            organization_id="org-1",
            payload_sample=sample,
            expected_sha256="0" * 64,
            encrypted=True,
        )
    )
    assert bad.checksum_valid is False
    assert bad.restore_verified is False

    alert = svc.record_incident_alert(
        IncidentAlertCreate(
            category="backup",
            severity="critical",
            title="Backup checksum mismatch",
            detail="Backup bkp-002 failed SHA-256 verification.",
            organization_id="org-1",
        )
    )
    assert alert.escalated is True

    snapshot = svc.get_ops_health_snapshot()
    assert snapshot.status == "critical"
    assert snapshot.verified_backups == 1
    assert snapshot.critical_incidents == 1


def test_live_control_plane_security_ops_routes() -> None:
    client = TestClient(app)

    health_resp = client.get("/api/v1/security-ops/health")
    assert health_resp.status_code == 200
    assert "status" in health_resp.json()

    issue_resp = client.post(
        "/api/v1/security-ops/partner-tokens",
        json={
            "partner_id": "movingon-live",
            "organization_id": "org-live",
            "scope": "handoff:confirm",
            "ttl_seconds": 600,
        },
    )
    assert issue_resp.status_code == 201
    token_data = issue_resp.json()

    verify_resp = client.post(
        "/api/v1/security-ops/partner-tokens/verify",
        json={
            "raw_token": token_data["raw_token"],
            "partner_id": "movingon-live",
            "required_scope": "handoff:confirm",
        },
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["valid"] is True

    checkpoints_resp = client.get("/api/v1/security-ops/audit-replication/checkpoints")
    assert checkpoints_resp.status_code == 200
    assert isinstance(checkpoints_resp.json(), list)
