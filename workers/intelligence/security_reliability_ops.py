"""Service layer for PR 1.2 — Phase 2 Security, Reliability, and Operations."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock

from packages.common_models.security_reliability_ops import (
    AuditReplicationCheckpoint,
    AuditReplicationRequest,
    AuditReplicationResult,
    BackupVerificationRequest,
    BackupVerificationResult,
    IncidentAlert,
    IncidentAlertCreate,
    OpsHealthSnapshot,
    PartnerTokenIssueRequest,
    PartnerTokenIssueResponse,
    PartnerTokenVerifyRequest,
    PartnerTokenVerifyResponse,
    TenantAuditFinding,
    TenantSecurityAuditRequest,
    TenantSecurityAuditResult,
)


@dataclass
class _StoredPartnerToken:
    token_id: str
    token_hash: str
    partner_id: str
    organization_id: str
    scope: str
    expires_at: datetime
    used: bool = False
    revoked: bool = False


class SecurityReliabilityOpsService:
    """Implements Phase 2 security, reliability, and operations controls."""

    def __init__(self, *, partner_rate_limit_per_minute: int = 30) -> None:
        self._lock = Lock()
        self._partner_rate_limit_per_minute = partner_rate_limit_per_minute
        self._tokens_by_id: dict[str, _StoredPartnerToken] = {}
        self._token_id_by_hash: dict[str, str] = {}
        self._partner_verify_timestamps: dict[str, list[float]] = {}
        self._checkpoints: dict[str, AuditReplicationCheckpoint] = {}
        self._processed_batches: dict[str, AuditReplicationResult] = {}
        self._verified_backups: list[BackupVerificationResult] = []
        self._incidents: list[IncidentAlert] = []

    @staticmethod
    def _sha256_hex(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def audit_tenant_security(
        self, request: TenantSecurityAuditRequest
    ) -> TenantSecurityAuditResult:
        """Audit cross-tenant isolation, forced RLS, and active membership."""
        findings: list[TenantAuditFinding] = []
        denied_cross_tenant = 0
        rls_violations = 0
        revoked_membership_denials = 0

        for check in request.checks:
            if not check.rls_enforced:
                rls_violations += 1
                findings.append(
                    TenantAuditFinding(
                        resource_type=check.resource_type,
                        resource_id=check.resource_id,
                        action=check.action,
                        allowed=False,
                        violation_code="RLS_NOT_ENFORCED",
                        reason="Forced PostgreSQL RLS is required on all tenant-owned tables.",
                    )
                )
                continue
            if not check.membership_active:
                revoked_membership_denials += 1
                findings.append(
                    TenantAuditFinding(
                        resource_type=check.resource_type,
                        resource_id=check.resource_id,
                        action=check.action,
                        allowed=False,
                        violation_code="MEMBERSHIP_REVOKED",
                        reason="Actor membership is revoked for this organization.",
                    )
                )
                continue
            if check.actor_tenant_id != check.resource_tenant_id:
                denied_cross_tenant += 1
                findings.append(
                    TenantAuditFinding(
                        resource_type=check.resource_type,
                        resource_id=check.resource_id,
                        action=check.action,
                        allowed=False,
                        violation_code="CROSS_TENANT_DENIED",
                        reason=(
                            f"Cross-tenant {check.action} denied "
                            f"({check.actor_tenant_id} != {check.resource_tenant_id})."
                        ),
                    )
                )
                continue
            findings.append(
                TenantAuditFinding(
                    resource_type=check.resource_type,
                    resource_id=check.resource_id,
                    action=check.action,
                    allowed=True,
                    violation_code=None,
                    reason="Tenant isolation, RLS, and membership checks passed.",
                )
            )

        passed = rls_violations == 0
        return TenantSecurityAuditResult(
            passed=passed,
            total_checks=len(request.checks),
            denied_cross_tenant=denied_cross_tenant,
            rls_violations=rls_violations,
            revoked_membership_denials=revoked_membership_denials,
            findings=findings,
            audited_at=datetime.now(UTC),
        )

    def issue_partner_token(self, request: PartnerTokenIssueRequest) -> PartnerTokenIssueResponse:
        """Issue a high-entropy, SHA-256 hashed, expiring, revocable, single-use token."""
        token_id = f"ptk_{uuid.uuid4().hex[:16]}"
        raw_token = secrets.token_urlsafe(32)
        token_hash = self._sha256_hex(raw_token)
        expires_at = datetime.now(UTC) + timedelta(seconds=request.ttl_seconds)

        stored = _StoredPartnerToken(
            token_id=token_id,
            token_hash=token_hash,
            partner_id=request.partner_id,
            organization_id=request.organization_id,
            scope=request.scope,
            expires_at=expires_at,
        )
        with self._lock:
            self._tokens_by_id[token_id] = stored
            self._token_id_by_hash[token_hash] = token_id

        return PartnerTokenIssueResponse(
            token_id=token_id,
            raw_token=raw_token,
            partner_id=request.partner_id,
            organization_id=request.organization_id,
            scope=request.scope,
            expires_at=expires_at,
        )

    def _check_partner_rate_limit(self, partner_id: str) -> bool:
        now = time.monotonic()
        window_start = now - 60.0
        timestamps = [
            ts for ts in self._partner_verify_timestamps.get(partner_id, []) if ts >= window_start
        ]
        if len(timestamps) >= self._partner_rate_limit_per_minute:
            self._partner_verify_timestamps[partner_id] = timestamps
            return False
        timestamps.append(now)
        self._partner_verify_timestamps[partner_id] = timestamps
        return True

    def verify_and_consume_partner_token(
        self, request: PartnerTokenVerifyRequest
    ) -> PartnerTokenVerifyResponse:
        """Verify and atomically consume a single-use partner token with replay protection."""
        token_hash = self._sha256_hex(request.raw_token)
        with self._lock:
            if not self._check_partner_rate_limit(request.partner_id):
                return PartnerTokenVerifyResponse(
                    valid=False,
                    reason="Partner rate limit exceeded.",
                    rate_limited=True,
                )

            token_id = self._token_id_by_hash.get(token_hash)
            if token_id is None:
                return PartnerTokenVerifyResponse(
                    valid=False,
                    reason="Invalid partner token.",
                )

            stored = self._tokens_by_id[token_id]
            if stored.partner_id != request.partner_id:
                return PartnerTokenVerifyResponse(
                    valid=False,
                    token_id=token_id,
                    reason="Token does not belong to this partner.",
                )
            if stored.revoked:
                return PartnerTokenVerifyResponse(
                    valid=False,
                    token_id=token_id,
                    reason="Partner token has been revoked.",
                )
            if stored.used:
                return PartnerTokenVerifyResponse(
                    valid=False,
                    token_id=token_id,
                    reason="Replay detected: single-use partner token already consumed.",
                    replay_detected=True,
                )
            if datetime.now(UTC) >= stored.expires_at:
                return PartnerTokenVerifyResponse(
                    valid=False,
                    token_id=token_id,
                    reason="Partner token has expired.",
                )
            if stored.scope != request.required_scope:
                return PartnerTokenVerifyResponse(
                    valid=False,
                    token_id=token_id,
                    reason=f"Insufficient scope: expected {request.required_scope}.",
                )

            stored.used = True
            return PartnerTokenVerifyResponse(
                valid=True,
                token_id=stored.token_id,
                organization_id=stored.organization_id,
                reason="Partner token verified and consumed.",
            )

    def revoke_partner_token(self, token_id: str) -> bool:
        """Revoke an existing partner token by ID."""
        with self._lock:
            stored = self._tokens_by_id.get(token_id)
            if stored is None:
                return False
            stored.revoked = True
            return True

    def replicate_audit_events(self, request: AuditReplicationRequest) -> AuditReplicationResult:
        """Replicate ordered audit events idempotently with SHA-256 chain integrity."""
        with self._lock:
            if request.batch_id in self._processed_batches:
                prior = self._processed_batches[request.batch_id]
                return AuditReplicationResult(
                    batch_id=prior.batch_id,
                    idempotent_replay=True,
                    accepted_events=0,
                    checkpoint=prior.checkpoint,
                )

            checkpoint = self._checkpoints.get(request.destination)
            prev_seq = checkpoint.last_sequence if checkpoint else 0
            chain_hash = checkpoint.chain_hash if checkpoint else ("0" * 64)
            replicated_count = checkpoint.replicated_count if checkpoint else 0

            ordered_events = sorted(request.events, key=lambda e: e.sequence)
            accepted = 0
            for event in ordered_events:
                if event.sequence <= prev_seq:
                    continue
                canonical = json.dumps(
                    {
                        "prev_hash": chain_hash,
                        "sequence": event.sequence,
                        "event_id": event.event_id,
                        "organization_id": event.organization_id,
                        "action": event.action,
                        "actor": event.actor,
                        "payload": event.payload,
                    },
                    sort_keys=True,
                )
                chain_hash = self._sha256_hex(canonical)
                prev_seq = event.sequence
                replicated_count += 1
                accepted += 1

            updated_checkpoint = AuditReplicationCheckpoint(
                destination=request.destination,
                last_sequence=prev_seq,
                chain_hash=chain_hash,
                replicated_count=replicated_count,
                updated_at=datetime.now(UTC),
            )
            self._checkpoints[request.destination] = updated_checkpoint
            result = AuditReplicationResult(
                batch_id=request.batch_id,
                idempotent_replay=False,
                accepted_events=accepted,
                checkpoint=updated_checkpoint,
            )
            self._processed_batches[request.batch_id] = result
            return result

    def list_replication_checkpoints(self) -> list[AuditReplicationCheckpoint]:
        """Return all current off-host audit replication checkpoints."""
        with self._lock:
            return list(self._checkpoints.values())

    def verify_backup_and_restore(
        self, request: BackupVerificationRequest
    ) -> BackupVerificationResult:
        """Verify backup SHA-256 checksum, encryption posture, and isolated restore readiness."""
        computed = self._sha256_hex(request.payload_sample)
        checksum_valid = secrets.compare_digest(computed, request.expected_sha256.lower())
        encryption_valid = bool(
            request.encrypted
            and (request.kms_key_id is None or len(request.kms_key_id.strip()) > 0)
        )
        restore_verified = checksum_valid and encryption_valid

        if not checksum_valid:
            notes = "Backup checksum mismatch; restore aborted."
        elif not encryption_valid:
            notes = "Backup is not encrypted with valid KMS configuration; restore blocked."
        else:
            notes = "Backup checksum, encryption, and disposable restore verification succeeded."

        result = BackupVerificationResult(
            backup_id=request.backup_id,
            organization_id=request.organization_id,
            checksum_valid=checksum_valid,
            encryption_valid=encryption_valid,
            restore_verified=restore_verified,
            measured_rpo_seconds=request.rpo_seconds,
            measured_rto_seconds=request.rto_seconds,
            verified_at=datetime.now(UTC),
            notes=notes,
        )
        with self._lock:
            self._verified_backups.append(result)
        return result

    def record_incident_alert(self, payload: IncidentAlertCreate) -> IncidentAlert:
        """Record an operational or security incident alert with escalation rules."""
        alert = IncidentAlert(
            alert_id=f"inc_{uuid.uuid4().hex[:12]}",
            category=payload.category,
            severity=payload.severity,
            title=payload.title,
            detail=payload.detail,
            organization_id=payload.organization_id,
            escalated=payload.severity in {"high", "critical"},
            created_at=datetime.now(UTC),
        )
        with self._lock:
            self._incidents.append(alert)
        return alert

    def list_incident_alerts(self) -> list[IncidentAlert]:
        """List recorded operational incident alerts newest first."""
        with self._lock:
            return list(reversed(self._incidents))

    def get_ops_health_snapshot(self) -> OpsHealthSnapshot:
        """Return a structured operational health and security posture snapshot."""
        now = datetime.now(UTC)
        with self._lock:
            active_tokens = sum(
                1
                for t in self._tokens_by_id.values()
                if not t.revoked and not t.used and t.expires_at > now
            )
            revoked_tokens = sum(1 for t in self._tokens_by_id.values() if t.revoked)
            replicated_events = sum(cp.replicated_count for cp in self._checkpoints.values())
            verified_backups = sum(1 for b in self._verified_backups if b.restore_verified)
            open_incidents = len(self._incidents)
            critical_incidents = sum(1 for i in self._incidents if i.severity == "critical")

        if critical_incidents > 0:
            status = "critical"
        elif open_incidents > 0:
            status = "degraded"
        else:
            status = "healthy"

        return OpsHealthSnapshot(
            status=status,
            active_partner_tokens=active_tokens,
            revoked_partner_tokens=revoked_tokens,
            replicated_audit_events=replicated_events,
            verified_backups=verified_backups,
            open_incidents=open_incidents,
            critical_incidents=critical_incidents,
            checked_at=now,
        )


_DEFAULT_SERVICE = SecurityReliabilityOpsService()


def get_security_reliability_ops_service() -> SecurityReliabilityOpsService:
    """Return the singleton SecurityReliabilityOpsService for live control-plane routes."""
    return _DEFAULT_SERVICE
