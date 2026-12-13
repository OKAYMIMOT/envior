"""Human approval gates for production, external side effects, spending, sensitive data, and high-impact actions (PR 21.5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Dict, Optional
import uuid


class GateCategory(str, Enum):
    """Categories of actions that require human approval."""

    PRODUCTION = "production"
    EXTERNAL_SIDE_EFFECT = "external_side_effect"
    SPENDING = "spending"
    SENSITIVE_DATA = "sensitive_data"
    HIGH_IMPACT = "high_impact"


class ApprovalStatus(str, Enum):
    """Lifecycle states of an approval request."""

    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"


class ApprovalError(PermissionError):
    """Base error for approval gate enforcement."""


class ApprovalRequiredError(ApprovalError):
    """Raised when a gated action is attempted without a valid approval."""


class ApprovalDeniedError(ApprovalError):
    """Raised when an approval request was denied."""


class ApprovalExpiredError(ApprovalError):
    """Raised when an approval has expired."""


class ApprovalBypassError(ApprovalError):
    """Raised on bypass attempts (self-approval, non-human approver, or mismatched scope)."""


HUMAN_APPROVER_ROLES = frozenset({"admin", "owner", "reviewer", "security_officer"})


@dataclass
class ApprovalRequest:
    """Represents a human approval request for a gated action."""

    request_id: str
    category: GateCategory
    action: str
    actor_id: str
    resource: str
    reason: str = ""
    amount_usd: Optional[float] = None
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc) + timedelta(hours=1)
    )
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None
    decision_note: str = ""


class ApprovalGateEnforcer:
    """Server-side enforcer for human approval gates."""

    def __init__(self, default_ttl_seconds: int = 3600) -> None:
        self._requests: Dict[str, ApprovalRequest] = {}
        self._default_ttl_seconds = default_ttl_seconds

    def request_approval(
        self,
        category: GateCategory,
        action: str,
        actor_id: str,
        resource: str,
        reason: str = "",
        amount_usd: Optional[float] = None,
        ttl_seconds: Optional[int] = None,
    ) -> ApprovalRequest:
        """Create a new pending human approval request."""
        now = datetime.now(timezone.utc)
        ttl = ttl_seconds if ttl_seconds is not None else self._default_ttl_seconds
        req = ApprovalRequest(
            request_id=f"apr_{uuid.uuid4().hex[:12]}",
            category=GateCategory(category),
            action=action,
            actor_id=actor_id,
            resource=resource,
            reason=reason,
            amount_usd=amount_usd,
            created_at=now,
            expires_at=now + timedelta(seconds=ttl),
        )
        self._requests[req.request_id] = req
        return req

    def _validate_approver(self, req: ApprovalRequest, approver_id: str, approver_role: str) -> None:
        if approver_role not in HUMAN_APPROVER_ROLES:
            raise ApprovalBypassError(
                f"Role '{approver_role}' is not authorized to approve gated actions."
            )
        if approver_id == req.actor_id:
            raise ApprovalBypassError("Self-approval is prohibited.")

    def approve(
        self,
        request_id: str,
        approver_id: str,
        approver_role: str = "reviewer",
        note: str = "",
    ) -> ApprovalRequest:
        """Approve a pending request as an authorized human approver."""
        req = self.get_request(request_id)
        self._validate_approver(req, approver_id, approver_role)
        now = datetime.now(timezone.utc)
        if now >= req.expires_at:
            req.status = ApprovalStatus.EXPIRED
            raise ApprovalExpiredError(f"Approval request '{request_id}' has expired.")
        req.status = ApprovalStatus.APPROVED
        req.decided_by = approver_id
        req.decided_at = now
        req.decision_note = note
        return req

    def deny(
        self,
        request_id: str,
        approver_id: str,
        approver_role: str = "reviewer",
        note: str = "",
    ) -> ApprovalRequest:
        """Deny a pending request."""
        req = self.get_request(request_id)
        self._validate_approver(req, approver_id, approver_role)
        req.status = ApprovalStatus.DENIED
        req.decided_by = approver_id
        req.decided_at = datetime.now(timezone.utc)
        req.decision_note = note
        return req

    def get_request(self, request_id: str) -> ApprovalRequest:
        """Retrieve an approval request by ID."""
        if request_id not in self._requests:
            raise ApprovalRequiredError(f"Approval request '{request_id}' not found.")
        return self._requests[request_id]

    def enforce(
        self,
        category: GateCategory,
        action: str,
        actor_id: str,
        resource: str,
        approval_id: Optional[str] = None,
    ) -> ApprovalRequest:
        """Enforce that a valid, matching, non-expired human approval exists."""
        if not approval_id:
            raise ApprovalRequiredError(
                f"Human approval required for {category.value} action '{action}' on '{resource}'."
            )
        req = self.get_request(approval_id)
        if datetime.now(timezone.utc) >= req.expires_at:
            req.status = ApprovalStatus.EXPIRED
            raise ApprovalExpiredError(f"Approval '{approval_id}' has expired.")
        if req.status == ApprovalStatus.DENIED:
            raise ApprovalDeniedError(f"Approval '{approval_id}' was denied.")
        if req.status != ApprovalStatus.APPROVED:
            raise ApprovalRequiredError(
                f"Approval '{approval_id}' is '{req.status.value}', not approved."
            )
        if (
            req.category != GateCategory(category)
            or req.action != action
            or req.actor_id != actor_id
            or req.resource != resource
        ):
            raise ApprovalBypassError(
                f"Approval '{approval_id}' scope mismatch for {category.value}:{action}:{actor_id}:{resource}."
            )
        return req
