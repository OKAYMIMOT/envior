"""Deployment approval gate and audit trail for production & external side effects (PR 15.3).

Enforces explicit human approval before executing any production deployment or
external side effect (webhooks, emails, billing, production feature flags,
database migrations), reusing the centralized HMAC-signed ApprovalQueue.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, TypeVar
from uuid import uuid4

from packages.network_orchestration.approval_queue import (
    ActionCategory,
    ActorType,
    ApprovalBypassError,
    ApprovalQueue,
    ApprovalRequest,
    ApprovalToken,
)

T = TypeVar("T")


class DeploymentEnvironment(StrEnum):
    """Target environment for a deployment or side-effect action."""

    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class SideEffectType(StrEnum):
    """Classification of deployment or external side-effect actions."""

    DEPLOYMENT = "deployment"
    EXTERNAL_WEBHOOK = "external_webhook"
    EXTERNAL_EMAIL = "external_email"
    EXTERNAL_BILLING = "external_billing"
    FEATURE_FLAG_PROD = "feature_flag_prod"
    DATABASE_MIGRATION = "database_migration"


_EXTERNAL_SIDE_EFFECTS = frozenset(
    {
        SideEffectType.EXTERNAL_WEBHOOK,
        SideEffectType.EXTERNAL_EMAIL,
        SideEffectType.EXTERNAL_BILLING,
        SideEffectType.FEATURE_FLAG_PROD,
        SideEffectType.DATABASE_MIGRATION,
    }
)

_SIDE_EFFECT_TO_CATEGORY: dict[SideEffectType, ActionCategory] = {
    SideEffectType.DEPLOYMENT: ActionCategory.DEPLOYMENT,
    SideEffectType.EXTERNAL_WEBHOOK: ActionCategory.EXTERNAL_CONTACT,
    SideEffectType.EXTERNAL_EMAIL: ActionCategory.EXTERNAL_CONTACT,
    SideEffectType.EXTERNAL_BILLING: ActionCategory.SPENDING,
    SideEffectType.FEATURE_FLAG_PROD: ActionCategory.DEPLOYMENT,
    SideEffectType.DATABASE_MIGRATION: ActionCategory.CONSEQUENTIAL_ACTION,
}


@dataclass(frozen=True)
class DeploymentAuditRecord:
    """Immutable audit record for every deployment or side-effect attempt."""

    audit_id: str
    deployment_id: str
    environment: DeploymentEnvironment
    side_effect_type: SideEffectType
    target: str
    actor_id: str
    actor_type: ActorType
    approval_request_id: str | None
    approval_token_id: str | None
    status: str
    timestamp: datetime
    details: dict[str, Any] = field(default_factory=dict)


class DeploymentGate:
    """Enforces explicit approval and audit logging for deployments and external side effects."""

    def __init__(self, approval_queue: ApprovalQueue | None = None) -> None:
        self._queue = approval_queue or ApprovalQueue()
        self._audit_records: list[DeploymentAuditRecord] = []

    @property
    def approval_queue(self) -> ApprovalQueue:
        return self._queue

    def requires_approval(
        self,
        environment: DeploymentEnvironment,
        side_effect_type: SideEffectType,
    ) -> bool:
        """Return True if the environment or side-effect type requires explicit approval."""
        return (
            environment == DeploymentEnvironment.PRODUCTION
            or side_effect_type in _EXTERNAL_SIDE_EFFECTS
        )

    def _build_payload(
        self,
        deployment_id: str,
        environment: DeploymentEnvironment,
        side_effect_type: SideEffectType,
        target: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "deployment_id": deployment_id,
            "environment": environment.value,
            "side_effect_type": side_effect_type.value,
            "target": target,
            **(payload or {}),
        }

    def _record_audit(
        self,
        *,
        deployment_id: str,
        environment: DeploymentEnvironment,
        side_effect_type: SideEffectType,
        target: str,
        actor_id: str,
        actor_type: ActorType,
        approval_request_id: str | None,
        approval_token_id: str | None,
        status: str,
        details: dict[str, Any] | None = None,
    ) -> DeploymentAuditRecord:
        record = DeploymentAuditRecord(
            audit_id=f"dep_audit_{uuid4().hex[:12]}",
            deployment_id=deployment_id,
            environment=environment,
            side_effect_type=side_effect_type,
            target=target,
            actor_id=actor_id,
            actor_type=actor_type,
            approval_request_id=approval_request_id,
            approval_token_id=approval_token_id,
            status=status,
            timestamp=datetime.now(UTC),
            details=details or {},
        )
        self._audit_records.append(record)
        return record

    def request_deployment_approval(
        self,
        *,
        deployment_id: str,
        environment: DeploymentEnvironment,
        side_effect_type: SideEffectType,
        target: str,
        requested_by: str,
        actor_type: ActorType = ActorType.AGENT,
        payload: dict[str, Any] | None = None,
        justification: str = "Explicit deployment approval requested",
        estimated_cost_usd: float | None = None,
    ) -> ApprovalRequest:
        """Submit an explicit approval request for a deployment or external side effect."""
        category = _SIDE_EFFECT_TO_CATEGORY[side_effect_type]
        action_name = f"{environment.value}:{side_effect_type.value}:{target}"
        full_payload = self._build_payload(
            deployment_id, environment, side_effect_type, target, payload
        )
        cost = (
            0.0
            if category == ActionCategory.SPENDING and estimated_cost_usd is None
            else estimated_cost_usd
        )
        return self._queue.submit_request(
            investigation_id=deployment_id,
            category=category,
            action_name=action_name,
            action_payload=full_payload,
            requester_id=requested_by,
            requester_type=actor_type,
            justification=justification,
            estimated_cost_usd=cost,
        )

    def execute_deployment(
        self,
        *,
        deployment_id: str,
        environment: DeploymentEnvironment,
        side_effect_type: SideEffectType,
        target: str,
        actor_id: str,
        actor_type: ActorType,
        executor: Callable[[], T],
        token: ApprovalToken | None = None,
        payload: dict[str, Any] | None = None,
    ) -> tuple[T, DeploymentAuditRecord]:
        """Execute a deployment or side-effect only if valid approval and audit record exist."""
        needs_approval = self.requires_approval(environment, side_effect_type)
        category = _SIDE_EFFECT_TO_CATEGORY[side_effect_type]
        action_name = f"{environment.value}:{side_effect_type.value}:{target}"
        full_payload = self._build_payload(
            deployment_id, environment, side_effect_type, target, payload
        )

        if needs_approval and token is None:
            self._record_audit(
                deployment_id=deployment_id,
                environment=environment,
                side_effect_type=side_effect_type,
                target=target,
                actor_id=actor_id,
                actor_type=actor_type,
                approval_request_id=None,
                approval_token_id=None,
                status="blocked",
                details={"reason": "missing_approval_token"},
            )
            raise ApprovalBypassError(
                f"Explicit approval required for {environment.value} {side_effect_type.value}"
            )

        if needs_approval and token is not None:
            try:
                result = self._queue.execute_guarded(
                    token=token,
                    category=category,
                    action_name=action_name,
                    action_payload=full_payload,
                    action_fn=executor,
                )
            except Exception as exc:
                self._record_audit(
                    deployment_id=deployment_id,
                    environment=environment,
                    side_effect_type=side_effect_type,
                    target=target,
                    actor_id=actor_id,
                    actor_type=actor_type,
                    approval_request_id=token.request_id,
                    approval_token_id=token.token_id,
                    status="blocked",
                    details={"reason": str(exc)},
                )
                raise

            audit = self._record_audit(
                deployment_id=deployment_id,
                environment=environment,
                side_effect_type=side_effect_type,
                target=target,
                actor_id=actor_id,
                actor_type=actor_type,
                approval_request_id=token.request_id,
                approval_token_id=token.token_id,
                status="executed",
                details={"approved_by": token.approved_by},
            )
            return result, audit

        result = executor()
        audit = self._record_audit(
            deployment_id=deployment_id,
            environment=environment,
            side_effect_type=side_effect_type,
            target=target,
            actor_id=actor_id,
            actor_type=actor_type,
            approval_request_id=None,
            approval_token_id=None,
            status="executed",
            details={"approval_required": False},
        )
        return result, audit

    def get_audit_records(
        self, deployment_id: str | None = None
    ) -> list[DeploymentAuditRecord]:
        """Return immutable deployment audit records, optionally filtered by deployment_id."""
        if deployment_id is None:
            return list(self._audit_records)
        return [r for r in self._audit_records if r.deployment_id == deployment_id]
