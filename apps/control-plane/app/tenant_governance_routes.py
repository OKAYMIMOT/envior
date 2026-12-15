"""FastAPI Control Plane API routes for P9-05 Multi-user, tenant, and governance hardening."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, status

from packages.common_models.rbac import Permission
from packages.common_models.tenant_governance import (
    L3_VERIFIED_CAPABILITIES,
    AccessCheckRequest,
    CollaborationApprovalActRequest,
    CollaborationApprovalCreateRequest,
    DataDeletionRequest,
    DataExportRequest,
    MembershipGrantRequest,
    ProjectRegisterRequest,
    QuotaPolicyUpdateRequest,
    ResourceStoreRequest,
    RoleChangeRequest,
    ServiceIdentityCreateRequest,
    TenantCreateRequest,
    TenantResourceKind,
    UsageRecordRequest,
)
from workers.security.approval_gates import ApprovalError
from workers.security.tenant_governance import (
    QuotaExceededError,
    TenantGovernanceEngine,
    TenantIsolationError,
    TenantNotFoundError,
)

router = APIRouter(
    prefix="/api/v1/governance/tenants",
    tags=["tenant-governance"],
)

_ENGINE = TenantGovernanceEngine()


def get_tenant_governance_engine() -> TenantGovernanceEngine:
    """Return the active in-process TenantGovernanceEngine."""
    return _ENGINE


def reset_tenant_governance_engine() -> None:
    """Reset the in-process TenantGovernanceEngine (used in tests)."""
    global _ENGINE
    _ENGINE = TenantGovernanceEngine()


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, TenantNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, (TenantIsolationError, ApprovalError)):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, QuotaExceededError):
        return HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P9-05."""
    return L3_VERIFIED_CAPABILITIES


@router.post("", status_code=status.HTTP_201_CREATED)
def create_tenant(request: TenantCreateRequest) -> dict[str, Any]:
    """Create an isolated tenant with default quotas and owner membership."""
    try:
        tenant = get_tenant_governance_engine().create_tenant(
            tenant_id=request.tenant_id,
            name=request.name,
            owner_id=request.owner_id,
            metadata=request.metadata,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return tenant.model_dump(mode="json")


@router.post("/{tenant_id}/projects", status_code=status.HTTP_201_CREATED)
def register_project(tenant_id: str, request: ProjectRegisterRequest) -> dict[str, Any]:
    """Register a project strictly bound to a single tenant."""
    try:
        project = get_tenant_governance_engine().register_project(
            tenant_id=tenant_id,
            project_id=request.project_id,
            name=request.name,
            owner_id=request.owner_id,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return project.model_dump(mode="json")


@router.post("/{tenant_id}/resources", status_code=status.HTTP_201_CREATED)
def store_resource(tenant_id: str, request: ResourceStoreRequest) -> dict[str, Any]:
    """Store a tenant-scoped secret, memory, artifact, or project record."""
    try:
        record = get_tenant_governance_engine().store_resource(
            tenant_id=tenant_id,
            project_id=request.project_id,
            resource_id=request.resource_id,
            kind=request.kind,
            name=request.name,
            owner_id=request.owner_id,
            payload=request.payload,
            classification=request.classification,
            privacy_level=request.privacy_level,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return record.model_dump(mode="json")


@router.get("/{tenant_id}/resources")
def list_resources(
    tenant_id: str,
    x_actor_id: str = Header(..., alias="X-Actor-Id"),
    x_service_token: str | None = Header(default=None, alias="X-Service-Token"),
    kind: TenantResourceKind | None = Query(default=None),
    project_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List resources belonging exclusively to tenant_id after enforcing isolation."""
    try:
        records = get_tenant_governance_engine().list_tenant_resources(
            actor_id=x_actor_id,
            target_tenant_id=tenant_id,
            kind=kind,
            project_id=project_id,
            service_token=x_service_token,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return [r.model_dump(mode="json") for r in records]


@router.post("/{tenant_id}/memberships", status_code=status.HTTP_201_CREATED)
def grant_membership(tenant_id: str, request: MembershipGrantRequest) -> dict[str, Any]:
    """Grant tenant-scoped RBAC roles to a user."""
    try:
        membership = get_tenant_governance_engine().grant_membership(
            tenant_id=tenant_id,
            user_id=request.user_id,
            roles=request.roles,
            project_ids=request.project_ids,
            granted_by=request.granted_by,
            reason=request.reason,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return membership.model_dump(mode="json")


@router.patch("/{tenant_id}/memberships/{user_id}")
def update_membership_roles(
    tenant_id: str, user_id: str, request: RoleChangeRequest
) -> dict[str, Any]:
    """Update a user's RBAC roles in a tenant with tamper-evident audit logging."""
    try:
        membership = get_tenant_governance_engine().update_membership_roles(
            tenant_id=tenant_id,
            user_id=user_id,
            roles=request.roles,
            project_ids=request.project_ids,
            changed_by=request.changed_by,
            reason=request.reason,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return membership.model_dump(mode="json")


@router.post("/{tenant_id}/service-identities", status_code=status.HTTP_201_CREATED)
def create_service_identity(
    tenant_id: str, request: ServiceIdentityCreateRequest
) -> dict[str, Any]:
    """Provision a scoped service identity for a tenant."""
    try:
        provisioned = get_tenant_governance_engine().create_service_identity(
            tenant_id=tenant_id,
            service_id=request.service_id,
            name=request.name,
            allowed_projects=request.allowed_projects,
            allowed_permissions=request.allowed_permissions,
            created_by=request.created_by,
            ttl_seconds=request.ttl_seconds,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return provisioned.model_dump(mode="json")


@router.delete("/{tenant_id}/service-identities/{service_id}")
def revoke_service_identity(
    tenant_id: str,
    service_id: str,
    x_actor_id: str = Header(..., alias="X-Actor-Id"),
) -> dict[str, Any]:
    """Revoke a scoped service identity."""
    try:
        identity = get_tenant_governance_engine().revoke_service_identity(
            tenant_id=tenant_id,
            service_id=service_id,
            revoked_by=x_actor_id,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return identity.model_dump(mode="json")


@router.post("/{tenant_id}/access/check")
def check_access(tenant_id: str, request: AccessCheckRequest) -> dict[str, Any]:
    """Evaluate tenant, project, RBAC, and service-identity access boundaries."""
    decision = get_tenant_governance_engine().check_access(
        actor_id=request.actor_id,
        target_tenant_id=tenant_id,
        permission=request.permission,
        project_id=request.project_id,
        resource_kind=request.resource_kind,
        service_token=request.service_token,
    )
    return decision.model_dump(mode="json")


@router.put("/{tenant_id}/quotas")
def set_quota_policy(tenant_id: str, request: QuotaPolicyUpdateRequest) -> dict[str, Any]:
    """Update per-tenant quota limits."""
    try:
        policy = get_tenant_governance_engine().set_quota_policy(
            tenant_id=tenant_id,
            updated_by=request.updated_by,
            max_projects=request.max_projects,
            max_storage_mb=request.max_storage_mb,
            max_jobs_per_day=request.max_jobs_per_day,
            max_tokens_per_day=request.max_tokens_per_day,
            max_monthly_spend_usd=request.max_monthly_spend_usd,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return policy.model_dump(mode="json")


@router.post("/{tenant_id}/usage", status_code=status.HTTP_201_CREATED)
def record_usage(tenant_id: str, request: UsageRecordRequest) -> dict[str, Any]:
    """Record metered usage with fail-closed quota enforcement."""
    try:
        event = get_tenant_governance_engine().record_usage(
            tenant_id=tenant_id,
            project_id=request.project_id,
            actor_id=request.actor_id,
            category=request.category,
            jobs_delta=request.jobs_delta,
            tokens_delta=request.tokens_delta,
            storage_mb_delta=request.storage_mb_delta,
            cost_usd=request.cost_usd,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return event.model_dump(mode="json")


@router.get("/{tenant_id}/billing")
def get_billing_summary(tenant_id: str) -> dict[str, Any]:
    """Get tenant billing attribution and quota utilization summary."""
    try:
        summary = get_tenant_governance_engine().get_billing_summary(tenant_id)
    except Exception as exc:
        raise _handle_error(exc) from exc
    return summary.model_dump(mode="json")


@router.post("/{tenant_id}/approvals", status_code=status.HTTP_201_CREATED)
def request_approval(
    tenant_id: str, request: CollaborationApprovalCreateRequest
) -> dict[str, Any]:
    """Request a tenant-scoped human approval for a sensitive collaboration action."""
    try:
        approval = get_tenant_governance_engine().request_collaboration_approval(
            tenant_id=tenant_id,
            requester_id=request.requester_id,
            category=request.category,
            action=request.action,
            resource=request.resource,
            reason=request.reason,
            ttl_seconds=request.ttl_seconds,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return approval.model_dump(mode="json")


@router.post("/{tenant_id}/approvals/{request_id}/decide")
def decide_approval(
    tenant_id: str, request_id: str, request: CollaborationApprovalActRequest
) -> dict[str, Any]:
    """Approve or deny a tenant-scoped collaboration approval request."""
    try:
        approval = get_tenant_governance_engine().decide_collaboration_approval(
            tenant_id=tenant_id,
            request_id=request_id,
            approver_id=request.approver_id,
            approve=request.approve,
            note=request.note,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return approval.model_dump(mode="json")


@router.get("/{tenant_id}/access-review")
def run_access_review(
    tenant_id: str,
    x_actor_id: str = Header(..., alias="X-Actor-Id"),
) -> dict[str, Any]:
    """Run a tenant-scoped access review and audit chain integrity verification."""
    try:
        report = get_tenant_governance_engine().run_access_review(
            tenant_id=tenant_id,
            reviewer_id=x_actor_id,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return report.model_dump(mode="json")


@router.get("/{tenant_id}/audit")
def get_tenant_audit_trail(
    tenant_id: str,
    x_actor_id: str = Header(..., alias="X-Actor-Id"),
) -> dict[str, Any]:
    """Retrieve strictly tenant-scoped tamper-evident audit entries."""
    engine = get_tenant_governance_engine()
    decision = engine.check_access(
        actor_id=x_actor_id,
        target_tenant_id=tenant_id,
        permission=Permission.SECURITY_READ,
    )
    if not decision.allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=decision.reason)
    records = engine.get_tenant_audit_records(tenant_id)
    return {
        "tenant_id": tenant_id,
        "chain_valid": engine.audit_log.verify_integrity(),
        "records": [
            {
                "record_id": r.record_id,
                "actor": r.actor,
                "action": r.action,
                "inputs": r.inputs,
                "outputs": r.outputs,
                "policy_decision": r.policy_decision.value,
                "timestamp": r.timestamp.isoformat(),
                "record_hash": r.record_hash,
            }
            for r in records
        ],
    }


@router.post("/{tenant_id}/export")
def export_tenant_data(tenant_id: str, request: DataExportRequest) -> dict[str, Any]:
    """Export strictly tenant-scoped data with a verified SHA-256 manifest."""
    try:
        bundle = get_tenant_governance_engine().export_tenant_data(
            tenant_id=tenant_id,
            requested_by=request.requested_by,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return bundle.model_dump(mode="json")


@router.post("/{tenant_id}/delete")
def delete_tenant_data(tenant_id: str, request: DataDeletionRequest) -> dict[str, Any]:
    """Approval-gated, verified deletion of all tenant data and credentials."""
    try:
        receipt = get_tenant_governance_engine().delete_tenant_data(
            tenant_id=tenant_id,
            requested_by=request.requested_by,
            approval_request_id=request.approval_request_id,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
    return receipt.model_dump(mode="json")
