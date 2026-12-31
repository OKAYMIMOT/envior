"""PR 1.10 — Security is part of correctness engine.

Enforces the five core Harborlight / ENVIOR security-as-correctness invariants:
1. Tenant isolation, authorization, input validation, secret handling, and auditability
   are required design properties.
2. Never weaken RLS, authentication, MFA, CSRF protection, or permissions to make a feature work.
3. Never expose one organization's records to another organization without explicit,
   narrowly scoped authorization.
4. Treat external tokens and integration credentials as secrets (hashed, never echoed).
5. Never put sensitive data or bearer tokens in logs.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

SENSITIVE_KEY_PATTERN = re.compile(
    r"(authorization|bearer|token|secret|password|passwd|api[_-]?key|private[_-]?key|cookie|session[_-]?id|ssn|credit[_-]?card)",
    re.IGNORECASE,
)

BEARER_TOKEN_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
API_KEY_PATTERN = re.compile(
    r"\b(?:sk|pk|ghp|gho|pat|envior|hl)[-_][A-Za-z0-9_\-]{12,}\b", re.IGNORECASE
)
KV_SECRET_PATTERN = re.compile(
    r"((?:password|secret|token|api_key|apikey)\s*[=:]\s*)([^\s,;\"']+)",
    re.IGNORECASE,
)

REQUIRED_INVARIANTS = (
    "rls_enforced",
    "auth_required",
    "mfa_enforced",
    "csrf_protected",
    "rbac_enforced",
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def scrub_log_text(text: str) -> tuple[str, int]:
    """Redact bearer tokens, JWTs, API keys, and inline secret key-values from text."""
    redactions = 0

    def _replace_bearer(match: re.Match[str]) -> str:
        nonlocal redactions
        redactions += 1
        return f"{match.group(1)}[REDACTED]"

    def _replace_jwt(_match: re.Match[str]) -> str:
        nonlocal redactions
        redactions += 1
        return "[REDACTED_JWT]"

    def _replace_api_key(_match: re.Match[str]) -> str:
        nonlocal redactions
        redactions += 1
        return "[REDACTED_KEY]"

    def _replace_kv(match: re.Match[str]) -> str:
        nonlocal redactions
        redactions += 1
        return f"{match.group(1)}[REDACTED]"

    cleaned = BEARER_TOKEN_PATTERN.sub(_replace_bearer, text)
    cleaned = JWT_PATTERN.sub(_replace_jwt, cleaned)
    cleaned = API_KEY_PATTERN.sub(_replace_api_key, cleaned)
    cleaned = KV_SECRET_PATTERN.sub(_replace_kv, cleaned)
    return cleaned, redactions


def scrub_log_payload(payload: Any) -> tuple[Any, int]:
    """Recursively scrub sensitive keys and token patterns from structured log data."""
    if isinstance(payload, str):
        return scrub_log_text(payload)
    if isinstance(payload, list):
        total = 0
        out = []
        for item in payload:
            cleaned, count = scrub_log_payload(item)
            out.append(cleaned)
            total += count
        return out, total
    if isinstance(payload, dict):
        total = 0
        out_dict: dict[str, Any] = {}
        for key, value in payload.items():
            if SENSITIVE_KEY_PATTERN.search(str(key)):
                out_dict[key] = "[REDACTED]"
                total += 1
            else:
                cleaned, count = scrub_log_payload(value)
                out_dict[key] = cleaned
                total += count
        return out_dict, total
    return payload, 0


@dataclass
class CrossOrgGrant:
    grant_id: str
    source_org_id: str
    target_org_id: str
    resource_type: str
    allowed_actions: list[str]
    granted_by: str
    reason: str
    expires_at: datetime
    revoked: bool = False
    created_at: datetime = field(default_factory=_utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "grant_id": self.grant_id,
            "source_org_id": self.source_org_id,
            "target_org_id": self.target_org_id,
            "resource_type": self.resource_type,
            "allowed_actions": list(self.allowed_actions),
            "granted_by": self.granted_by,
            "reason": self.reason,
            "expires_at": self.expires_at.isoformat(),
            "revoked": self.revoked,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class ExternalSecretRecord:
    secret_id: str
    org_id: str
    provider: str
    label: str
    fingerprint: str
    digest_sha256: str
    created_by: str
    created_at: datetime = field(default_factory=_utcnow)
    rotated_at: datetime | None = None

    def to_public_dict(self) -> dict[str, Any]:
        """Return safe metadata only — never returns raw secret material."""
        return {
            "secret_id": self.secret_id,
            "org_id": self.org_id,
            "provider": self.provider,
            "label": self.label,
            "fingerprint": self.fingerprint,
            "created_by": self.created_by,
            "created_at": self.created_at.isoformat(),
            "rotated_at": self.rotated_at.isoformat() if self.rotated_at else None,
            "plaintext_stored": False,
        }


@dataclass
class SecurityAuditEvent:
    event_id: str
    event_type: str
    org_id: str
    actor: str
    outcome: str
    detail: dict[str, Any]
    redactions_applied: int
    created_at: datetime = field(default_factory=_utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "org_id": self.org_id,
            "actor": self.actor,
            "outcome": self.outcome,
            "detail": self.detail,
            "redactions_applied": self.redactions_applied,
            "created_at": self.created_at.isoformat(),
        }


class SecurityCorrectnessEngine:
    """Authoritative runtime guard for PR 1.10 Security-is-part-of-correctness."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._invariants: dict[str, bool] = {key: True for key in REQUIRED_INVARIANTS}
        self._grants: dict[str, CrossOrgGrant] = {}
        self._secrets: dict[str, ExternalSecretRecord] = {}
        self._audit: list[SecurityAuditEvent] = []
        self._total_redactions: int = 0
        self._denied_cross_tenant_attempts: int = 0
        self._blocked_weakening_attempts: int = 0

    def _record_audit(
        self,
        event_type: str,
        org_id: str,
        actor: str,
        outcome: str,
        detail: dict[str, Any],
    ) -> SecurityAuditEvent:
        scrubbed_detail, redactions = scrub_log_payload(detail)
        self._total_redactions += redactions
        event = SecurityAuditEvent(
            event_id=f"sec-{uuid.uuid4().hex[:10]}",
            event_type=event_type,
            org_id=org_id,
            actor=actor,
            outcome=outcome,
            detail=scrubbed_detail,
            redactions_applied=redactions,
        )
        self._audit.append(event)
        return event

    def verify_invariants(
        self,
        proposed_config: dict[str, bool],
        actor: str = "system",
        org_id: str = "platform",
    ) -> dict[str, Any]:
        """Verify that no security invariant (RLS, Auth, MFA, CSRF, RBAC) is weakened."""
        violations: list[str] = []
        for invariant in REQUIRED_INVARIANTS:
            if invariant in proposed_config and not bool(proposed_config[invariant]):
                violations.append(
                    f"Forbidden weakening of required security invariant '{invariant}'"
                )

        passed = len(violations) == 0
        if not passed:
            self._blocked_weakening_attempts += 1

        event = self._record_audit(
            event_type="invariant_verification",
            org_id=org_id,
            actor=actor,
            outcome="allowed" if passed else "blocked",
            detail={"proposed_keys": sorted(proposed_config.keys()), "violations": violations},
        )
        return {
            "passed": passed,
            "invariants": dict(self._invariants),
            "violations": violations,
            "audit_event_id": event.event_id,
        }

    def create_cross_org_grant(
        self,
        source_org_id: str,
        target_org_id: str,
        resource_type: str,
        allowed_actions: list[str],
        granted_by: str,
        reason: str,
        ttl_minutes: int = 60,
    ) -> dict[str, Any]:
        """Create an explicit, narrowly scoped, expiring cross-org authorization grant."""
        if not source_org_id or not target_org_id or source_org_id == target_org_id:
            raise ValueError("source_org_id and target_org_id must be distinct non-empty IDs")
        if not resource_type or resource_type == "*":
            raise ValueError(
                "Cross-org grants must specify a narrow resource_type (wildcards forbidden)"
            )
        if not allowed_actions or "*" in allowed_actions:
            raise ValueError("Cross-org grants must specify explicit actions (wildcards forbidden)")
        if ttl_minutes <= 0 or ttl_minutes > 1440:
            raise ValueError("ttl_minutes must be between 1 and 1440")

        grant = CrossOrgGrant(
            grant_id=f"grant-{uuid.uuid4().hex[:10]}",
            source_org_id=source_org_id,
            target_org_id=target_org_id,
            resource_type=resource_type,
            allowed_actions=sorted(set(allowed_actions)),
            granted_by=granted_by,
            reason=reason,
            expires_at=_utcnow() + timedelta(minutes=ttl_minutes),
        )
        self._grants[grant.grant_id] = grant
        self._record_audit(
            event_type="cross_org_grant_created",
            org_id=target_org_id,
            actor=granted_by,
            outcome="allowed",
            detail=grant.to_dict(),
        )
        return grant.to_dict()

    def evaluate_tenant_access(
        self,
        actor_org_id: str,
        record_org_id: str,
        resource_type: str,
        action: str,
        actor: str = "staff",
        grant_id: str | None = None,
    ) -> dict[str, Any]:
        """Enforce tenant isolation; cross-org access requires an explicit valid narrow grant."""
        if actor_org_id == record_org_id:
            event = self._record_audit(
                event_type="tenant_access_check",
                org_id=record_org_id,
                actor=actor,
                outcome="allowed",
                detail={
                    "mode": "same_tenant",
                    "resource_type": resource_type,
                    "action": action,
                },
            )
            return {
                "allowed": True,
                "reason": "Same-organization tenant access permitted",
                "mode": "same_tenant",
                "audit_event_id": event.event_id,
            }

        now = _utcnow()
        matched_grant: CrossOrgGrant | None = None
        if grant_id:
            candidate = self._grants.get(grant_id)
            if (
                candidate
                and not candidate.revoked
                and candidate.expires_at > now
                and candidate.source_org_id == actor_org_id
                and candidate.target_org_id == record_org_id
                and candidate.resource_type == resource_type
                and action in candidate.allowed_actions
            ):
                matched_grant = candidate

        if matched_grant is not None:
            event = self._record_audit(
                event_type="tenant_access_check",
                org_id=record_org_id,
                actor=actor,
                outcome="allowed",
                detail={
                    "mode": "scoped_cross_org_grant",
                    "grant_id": matched_grant.grant_id,
                    "actor_org_id": actor_org_id,
                    "resource_type": resource_type,
                    "action": action,
                },
            )
            return {
                "allowed": True,
                "reason": f"Authorized by explicit narrow grant {matched_grant.grant_id}",
                "mode": "scoped_cross_org_grant",
                "grant_id": matched_grant.grant_id,
                "audit_event_id": event.event_id,
            }

        self._denied_cross_tenant_attempts += 1
        event = self._record_audit(
            event_type="tenant_access_check",
            org_id=record_org_id,
            actor=actor,
            outcome="denied",
            detail={
                "mode": "cross_tenant_denied",
                "actor_org_id": actor_org_id,
                "record_org_id": record_org_id,
                "resource_type": resource_type,
                "action": action,
                "grant_id": grant_id,
            },
        )
        return {
            "allowed": False,
            "reason": "Cross-organization access denied: no valid narrowly scoped authorization grant",
            "mode": "cross_tenant_denied",
            "audit_event_id": event.event_id,
        }

    def register_secret(
        self,
        org_id: str,
        provider: str,
        label: str,
        secret_value: str,
        created_by: str = "admin",
    ) -> dict[str, Any]:
        """Store external token / integration credential as a hashed secret without echoing plaintext."""
        if len(secret_value.strip()) < 16:
            raise ValueError(
                "External tokens and integration credentials must be at least 16 characters"
            )

        digest = hashlib.sha256(secret_value.encode("utf-8")).hexdigest()
        fingerprint = f"{digest[:8]}...{digest[-4:]}"
        record = ExternalSecretRecord(
            secret_id=f"sec-cred-{uuid.uuid4().hex[:8]}",
            org_id=org_id,
            provider=provider,
            label=label,
            fingerprint=fingerprint,
            digest_sha256=digest,
            created_by=created_by,
        )
        self._secrets[record.secret_id] = record
        self._record_audit(
            event_type="external_secret_registered",
            org_id=org_id,
            actor=created_by,
            outcome="allowed",
            detail={
                "secret_id": record.secret_id,
                "provider": provider,
                "label": label,
                "fingerprint": fingerprint,
            },
        )
        return record.to_public_dict()

    def scrub_log(
        self,
        message: str | None = None,
        payload: dict[str, Any] | None = None,
        org_id: str = "platform",
        actor: str = "logger",
    ) -> dict[str, Any]:
        """Scrub sensitive data and bearer tokens from log messages and structured payloads."""
        cleaned_message, msg_redactions = scrub_log_text(message) if message else ("", 0)
        cleaned_payload, payload_redactions = (
            scrub_log_payload(payload) if payload is not None else ({}, 0)
        )
        total_redactions = msg_redactions + payload_redactions
        self._total_redactions += total_redactions
        return {
            "scrubbed_message": cleaned_message,
            "scrubbed_payload": cleaned_payload,
            "redactions_applied": total_redactions,
            "safe_to_log": True,
        }

    def list_audit_events(self, limit: int = 50) -> list[dict[str, Any]]:
        return [e.to_dict() for e in reversed(self._audit[-limit:])]

    def summary(self) -> dict[str, Any]:
        return {
            "pr": "PR 1.10",
            "title": "Security is part of correctness",
            "invariants": dict(self._invariants),
            "all_invariants_enforced": all(self._invariants.values()),
            "active_cross_org_grants": sum(
                1 for g in self._grants.values() if not g.revoked and g.expires_at > _utcnow()
            ),
            "registered_secrets": len(self._secrets),
            "denied_cross_tenant_attempts": self._denied_cross_tenant_attempts,
            "blocked_weakening_attempts": self._blocked_weakening_attempts,
            "total_log_redactions": self._total_redactions,
            "audit_event_count": len(self._audit),
        }


security_correctness_engine = SecurityCorrectnessEngine()
