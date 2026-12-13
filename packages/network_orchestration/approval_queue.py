"""Human approval and review queue for Discovery Network orchestration (PR 10.5).

Centralizes human approvals for restricted data, external contact, spending,
deployment, and consequential actions. Enforces cryptographic HMAC-signed
approval tokens bound to the exact action payload so approval cannot be bypassed
by a prompt, agent self-approval, payload tampering, or alternate API route.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, TypeVar
from uuid import uuid4

T = TypeVar("T")


class ActionCategory(StrEnum):
    """Categories of consequential actions requiring centralized human approval."""

    RESTRICTED_DATA = "restricted_data"
    EXTERNAL_CONTACT = "external_contact"
    SPENDING = "spending"
    DEPLOYMENT = "deployment"
    CONSEQUENTIAL_ACTION = "consequential_action"


class ApprovalStatus(StrEnum):
    """Lifecycle status of a human approval request."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    REVOKED = "revoked"


class ActorType(StrEnum):
    """Identity type of an actor interacting with the approval queue."""

    HUMAN = "human"
    AGENT = "agent"
    SYSTEM = "system"
    PROMPT = "prompt"


class ApprovalNotFoundError(KeyError):
    """Raised when an approval request_id is not found in the queue."""


class ApprovalBypassError(PermissionError):
    """Raised when an action attempts to bypass centralized human approval."""


class ApprovalPolicyError(ValueError):
    """Raised when an approval transition violates queue policy."""


@dataclass(frozen=True)
class ApprovalAuditEntry:
    """Immutable audit log entry for every approval queue event."""

    entry_id: str
    request_id: str
    event: str
    actor_id: str
    actor_type: ActorType
    timestamp: datetime
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ApprovalToken:
    """HMAC-signed token authorizing a specific approved action."""

    token_id: str
    request_id: str
    category: ActionCategory
    action_digest: str
    approved_by: str
    issued_at: datetime
    expires_at: datetime
    signature: str


@dataclass
class ApprovalRequest:
    """A centralized human approval request in the review queue."""

    request_id: str
    investigation_id: str
    category: ActionCategory
    action_name: str
    action_payload: dict[str, Any]
    action_digest: str
    requester_id: str
    requester_type: ActorType
    justification: str
    status: ApprovalStatus = ApprovalStatus.PENDING
    estimated_cost_usd: float | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime | None = None
    decided_at: datetime | None = None
    decided_by: str | None = None
    decision_rationale: str | None = None
    token_id: str | None = None
    consumed: bool = False
    audit_trail: list[ApprovalAuditEntry] = field(default_factory=list)


def compute_action_digest(
    category: ActionCategory,
    action_name: str,
    action_payload: dict[str, Any],
) -> str:
    """Compute a deterministic SHA-256 digest binding category, name, and payload."""
    canonical = json.dumps(
        {
            "category": category.value,
            "action_name": action_name,
            "action_payload": action_payload,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ApprovalQueue:
    """Centralized human approval and review queue with non-bypassable enforcement."""

    def __init__(self, *, signing_key: bytes | None = None) -> None:
        self._signing_key: bytes = (
            signing_key if signing_key is not None else secrets.token_bytes(32)
        )
        self._requests: dict[str, ApprovalRequest] = {}
        self._tokens: dict[str, ApprovalToken] = {}

    def _sign_token(
        self,
        *,
        token_id: str,
        request_id: str,
        category: ActionCategory,
        action_digest: str,
        approved_by: str,
        issued_at: datetime,
        expires_at: datetime,
    ) -> str:
        message = "|".join(
            [
                token_id,
                request_id,
                category.value,
                action_digest,
                approved_by,
                issued_at.isoformat(),
                expires_at.isoformat(),
            ]
        ).encode("utf-8")
        return hmac.new(self._signing_key, message, hashlib.sha256).hexdigest()

    def _record_audit(
        self,
        request: ApprovalRequest,
        *,
        event: str,
        actor_id: str,
        actor_type: ActorType,
        details: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> ApprovalAuditEntry:
        entry = ApprovalAuditEntry(
            entry_id=f"aud-{uuid4().hex[:12]}",
            request_id=request.request_id,
            event=event,
            actor_id=actor_id,
            actor_type=actor_type,
            timestamp=now or datetime.now(UTC),
            details=dict(details or {}),
        )
        request.audit_trail.append(entry)
        return entry

    def submit_request(
        self,
        *,
        investigation_id: str,
        category: ActionCategory,
        action_name: str,
        action_payload: dict[str, Any],
        requester_id: str,
        requester_type: ActorType = ActorType.AGENT,
        justification: str,
        estimated_cost_usd: float | None = None,
        expires_in_seconds: int | None = None,
        now: datetime | None = None,
    ) -> ApprovalRequest:
        """Submit a new action to the centralized human approval queue."""
        if not justification or not justification.strip():
            raise ApprovalPolicyError("Approval request requires a non-empty justification.")
        if estimated_cost_usd is not None and estimated_cost_usd < 0:
            raise ApprovalPolicyError("estimated_cost_usd cannot be negative.")
        if category == ActionCategory.SPENDING and estimated_cost_usd is None:
            raise ApprovalPolicyError("Spending approval requests must specify estimated_cost_usd.")

        current_time = now or datetime.now(UTC)
        expires_at = (
            current_time + timedelta(seconds=expires_in_seconds)
            if expires_in_seconds is not None
            else None
        )
        request_id = f"apr-{uuid4().hex[:12]}"
        payload_copy = json.loads(json.dumps(action_payload, default=str))
        digest = compute_action_digest(category, action_name, payload_copy)

        request = ApprovalRequest(
            request_id=request_id,
            investigation_id=investigation_id,
            category=category,
            action_name=action_name,
            action_payload=payload_copy,
            action_digest=digest,
            requester_id=requester_id,
            requester_type=requester_type,
            justification=justification.strip(),
            status=ApprovalStatus.PENDING,
            estimated_cost_usd=estimated_cost_usd,
            created_at=current_time,
            expires_at=expires_at,
        )
        self._record_audit(
            request,
            event="submitted",
            actor_id=requester_id,
            actor_type=requester_type,
            details={"category": category.value, "action_name": action_name},
            now=current_time,
        )
        self._requests[request_id] = request
        return request

    def get_request(self, request_id: str) -> ApprovalRequest:
        """Retrieve an approval request by ID."""
        if request_id not in self._requests:
            raise ApprovalNotFoundError(f"Approval request not found: {request_id}")
        return self._requests[request_id]

    def list_queue(
        self,
        *,
        status: ApprovalStatus | None = None,
        category: ActionCategory | None = None,
        investigation_id: str | None = None,
    ) -> list[ApprovalRequest]:
        """List approval requests with optional status, category, and investigation filters."""
        results = list(self._requests.values())
        if status is not None:
            results = [r for r in results if r.status == status]
        if category is not None:
            results = [r for r in results if r.category == category]
        if investigation_id is not None:
            results = [r for r in results if r.investigation_id == investigation_id]
        return results

    def expire_stale_requests(self, *, now: datetime | None = None) -> list[ApprovalRequest]:
        """Transition any pending requests past their expires_at timestamp to EXPIRED."""
        current_time = now or datetime.now(UTC)
        expired: list[ApprovalRequest] = []
        for request in self._requests.values():
            if (
                request.status == ApprovalStatus.PENDING
                and request.expires_at is not None
                and current_time >= request.expires_at
            ):
                request.status = ApprovalStatus.EXPIRED
                self._record_audit(
                    request,
                    event="expired",
                    actor_id="approval-queue",
                    actor_type=ActorType.SYSTEM,
                    now=current_time,
                )
                expired.append(request)
        return expired

    def _require_human_reviewer(
        self,
        request: ApprovalRequest,
        *,
        reviewer_id: str,
        reviewer_type: ActorType,
        action: str,
        now: datetime,
    ) -> None:
        if reviewer_type != ActorType.HUMAN:
            self._record_audit(
                request,
                event="bypass_blocked",
                actor_id=reviewer_id,
                actor_type=reviewer_type,
                details={"attempted_action": action, "reason": "non_human_reviewer"},
                now=now,
            )
            raise ApprovalBypassError(
                f"Only a human reviewer can {action} requests; "
                f"rejected actor type '{reviewer_type.value}'."
            )

    def approve(
        self,
        request_id: str,
        *,
        reviewer_id: str,
        reviewer_type: ActorType,
        rationale: str,
        token_ttl_seconds: int = 3600,
        now: datetime | None = None,
    ) -> tuple[ApprovalRequest, ApprovalToken]:
        """Approve a pending request as a human reviewer and issue a signed token."""
        request = self.get_request(request_id)
        current_time = now or datetime.now(UTC)

        self._require_human_reviewer(
            request,
            reviewer_id=reviewer_id,
            reviewer_type=reviewer_type,
            action="approve",
            now=current_time,
        )
        if reviewer_id == request.requester_id:
            raise ApprovalPolicyError(
                "Self-approval is forbidden: reviewer_id cannot match requester_id."
            )
        if not rationale or not rationale.strip():
            raise ApprovalPolicyError("Approval requires a non-empty rationale.")
        if token_ttl_seconds <= 0:
            raise ApprovalPolicyError("token_ttl_seconds must be positive.")

        if request.expires_at is not None and current_time >= request.expires_at:
            request.status = ApprovalStatus.EXPIRED
            self._record_audit(
                request,
                event="expired",
                actor_id="approval-queue",
                actor_type=ActorType.SYSTEM,
                now=current_time,
            )
            raise ApprovalPolicyError(f"Approval request {request_id} has expired.")

        if request.status != ApprovalStatus.PENDING:
            raise ApprovalPolicyError(
                f"Cannot approve request {request_id} in status '{request.status.value}'."
            )

        token_id = f"tok-{uuid4().hex[:16]}"
        token_expires_at = current_time + timedelta(seconds=token_ttl_seconds)
        signature = self._sign_token(
            token_id=token_id,
            request_id=request.request_id,
            category=request.category,
            action_digest=request.action_digest,
            approved_by=reviewer_id,
            issued_at=current_time,
            expires_at=token_expires_at,
        )
        token = ApprovalToken(
            token_id=token_id,
            request_id=request.request_id,
            category=request.category,
            action_digest=request.action_digest,
            approved_by=reviewer_id,
            issued_at=current_time,
            expires_at=token_expires_at,
            signature=signature,
        )

        request.status = ApprovalStatus.APPROVED
        request.decided_at = current_time
        request.decided_by = reviewer_id
        request.decision_rationale = rationale.strip()
        request.token_id = token_id
        self._tokens[token_id] = token

        self._record_audit(
            request,
            event="approved",
            actor_id=reviewer_id,
            actor_type=reviewer_type,
            details={"token_id": token_id, "rationale": rationale.strip()},
            now=current_time,
        )
        return request, token

    def reject(
        self,
        request_id: str,
        *,
        reviewer_id: str,
        reviewer_type: ActorType,
        rationale: str,
        now: datetime | None = None,
    ) -> ApprovalRequest:
        """Reject a pending request as a human reviewer."""
        request = self.get_request(request_id)
        current_time = now or datetime.now(UTC)

        self._require_human_reviewer(
            request,
            reviewer_id=reviewer_id,
            reviewer_type=reviewer_type,
            action="reject",
            now=current_time,
        )
        if not rationale or not rationale.strip():
            raise ApprovalPolicyError("Rejection requires a non-empty rationale.")
        if request.status != ApprovalStatus.PENDING:
            raise ApprovalPolicyError(
                f"Cannot reject request {request_id} in status '{request.status.value}'."
            )

        request.status = ApprovalStatus.REJECTED
        request.decided_at = current_time
        request.decided_by = reviewer_id
        request.decision_rationale = rationale.strip()
        self._record_audit(
            request,
            event="rejected",
            actor_id=reviewer_id,
            actor_type=reviewer_type,
            details={"rationale": rationale.strip()},
            now=current_time,
        )
        return request

    def revoke(
        self,
        request_id: str,
        *,
        reviewer_id: str,
        reviewer_type: ActorType,
        rationale: str,
        now: datetime | None = None,
    ) -> ApprovalRequest:
        """Revoke a previously approved request so its token can no longer be used."""
        request = self.get_request(request_id)
        current_time = now or datetime.now(UTC)

        self._require_human_reviewer(
            request,
            reviewer_id=reviewer_id,
            reviewer_type=reviewer_type,
            action="revoke",
            now=current_time,
        )
        if not rationale or not rationale.strip():
            raise ApprovalPolicyError("Revocation requires a non-empty rationale.")
        if request.status != ApprovalStatus.APPROVED:
            raise ApprovalPolicyError(
                f"Cannot revoke request {request_id} in status '{request.status.value}'."
            )

        request.status = ApprovalStatus.REVOKED
        request.decision_rationale = rationale.strip()
        self._record_audit(
            request,
            event="revoked",
            actor_id=reviewer_id,
            actor_type=reviewer_type,
            details={"rationale": rationale.strip()},
            now=current_time,
        )
        return request

    def verify_and_consume(
        self,
        token: ApprovalToken | None,
        *,
        category: ActionCategory,
        action_name: str,
        action_payload: dict[str, Any],
        single_use: bool = True,
        now: datetime | None = None,
    ) -> ApprovalRequest:
        """Verify an approval token against the exact action and consume it if valid.

        Raises ApprovalBypassError if the token is missing, forged, expired,
        revoked, already consumed, or does not match the exact action digest.
        """
        current_time = now or datetime.now(UTC)
        if token is None or not isinstance(token, ApprovalToken):
            raise ApprovalBypassError("Missing valid human ApprovalToken for consequential action.")

        expected_sig = self._sign_token(
            token_id=token.token_id,
            request_id=token.request_id,
            category=token.category,
            action_digest=token.action_digest,
            approved_by=token.approved_by,
            issued_at=token.issued_at,
            expires_at=token.expires_at,
        )
        if not hmac.compare_digest(expected_sig, token.signature):
            raise ApprovalBypassError(
                "ApprovalToken signature verification failed (forged or foreign token)."
            )

        if token.token_id not in self._tokens or token.request_id not in self._requests:
            raise ApprovalBypassError(
                "ApprovalToken is not registered in this centralized ApprovalQueue."
            )

        request = self._requests[token.request_id]
        if request.status != ApprovalStatus.APPROVED:
            self._record_audit(
                request,
                event="bypass_blocked",
                actor_id=request.requester_id,
                actor_type=request.requester_type,
                details={"reason": f"request_status_{request.status.value}"},
                now=current_time,
            )
            raise ApprovalBypassError(
                f"Approval request {request.request_id} is '{request.status.value}', not approved."
            )

        if current_time >= token.expires_at:
            self._record_audit(
                request,
                event="bypass_blocked",
                actor_id=request.requester_id,
                actor_type=request.requester_type,
                details={"reason": "token_expired"},
                now=current_time,
            )
            raise ApprovalBypassError(f"ApprovalToken {token.token_id} has expired.")

        if single_use and request.consumed:
            self._record_audit(
                request,
                event="bypass_blocked",
                actor_id=request.requester_id,
                actor_type=request.requester_type,
                details={"reason": "token_already_consumed"},
                now=current_time,
            )
            raise ApprovalBypassError(f"ApprovalToken {token.token_id} has already been consumed.")

        payload_copy = json.loads(json.dumps(action_payload, default=str))
        actual_digest = compute_action_digest(category, action_name, payload_copy)
        if (
            not hmac.compare_digest(actual_digest, token.action_digest)
            or token.category != category
        ):
            self._record_audit(
                request,
                event="bypass_blocked",
                actor_id=request.requester_id,
                actor_type=request.requester_type,
                details={"reason": "action_payload_mismatch", "attempted_action": action_name},
                now=current_time,
            )
            raise ApprovalBypassError(
                "ApprovalToken does not match the requested action category, name, or payload."
            )

        if single_use:
            request.consumed = True
        self._record_audit(
            request,
            event="consumed",
            actor_id=request.requester_id,
            actor_type=request.requester_type,
            details={"token_id": token.token_id, "action_name": action_name},
            now=current_time,
        )
        return request

    def execute_guarded(
        self,
        token: ApprovalToken | None,
        *,
        category: ActionCategory,
        action_name: str,
        action_payload: dict[str, Any],
        action_fn: Callable[[], T],
        single_use: bool = True,
        now: datetime | None = None,
    ) -> T:
        """Enforce centralized human approval before executing a consequential action."""
        self.verify_and_consume(
            token,
            category=category,
            action_name=action_name,
            action_payload=action_payload,
            single_use=single_use,
            now=now,
        )
        return action_fn()
