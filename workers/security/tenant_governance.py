"""P9-05 Multi-user, tenant, and governance hardening engine.

Reuses existing ENVIOR security primitives:
- packages.common_models.rbac (Role, Permission, ROLE_PERMISSIONS)
- packages.common_models.identity_access (ActorType, Identity, Resource, ResourceType, authorize)
- workers.security.audit_integrity (AuditLog, PolicyDecision)
- workers.security.approval_gates (ApprovalGateEnforcer, GateCategory, ApprovalStatus)
- workers.security.data_governance (DataGovernanceRegistry, DataAssetGovernance, RetentionPolicy, DeletionRequirement)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from packages.common_models.identity_access import (
    ActorType,
    Identity,
    Resource,
    ResourceType,
    authorize,
)
from packages.common_models.rbac import Permission, Role
from packages.common_models.tenant_governance import (
    AccessReviewFinding,
    AccessReviewReport,
    BillingUsageEvent,
    CollaborationApprovalSummary,
    ScopedServiceIdentity,
    ServiceIdentityProvisioned,
    Tenant,
    TenantAccessDecision,
    TenantBillingSummary,
    TenantDeletionReceipt,
    TenantExportBundle,
    TenantProject,
    TenantQuotaPolicy,
    TenantResourceKind,
    TenantResourceRecord,
    TenantStatus,
    UserMembership,
)
from workers.security.approval_gates import (
    ApprovalBypassError,
    ApprovalGateEnforcer,
    ApprovalRequest,
    GateCategory,
)
from workers.security.audit_integrity import (
    AuditIntegrityError,
    AuditLog,
    AuditRecord,
    PolicyDecision,
)
from workers.security.data_governance import (
    DataAssetGovernance,
    DataClassification,
    DataGovernanceRegistry,
    DeletionRequirement,
    PrivacyLevel,
    RetentionPolicy,
    SourcePermission,
)


class TenantNotFoundError(KeyError):
    """Raised when a referenced tenant does not exist."""


class TenantIsolationError(PermissionError):
    """Raised when an actor attempts an unauthorized or cross-tenant operation."""


class QuotaExceededError(RuntimeError):
    """Raised when a tenant operation would exceed its configured quota."""


_ROLE_TO_APPROVER_ROLE: dict[Role, str] = {
    Role.PLATFORM_ADMIN: "admin",
    Role.PROJECT_ADMIN: "owner",
    Role.SECURITY_REVIEWER: "security_officer",
    Role.INFRA_ENGINEER: "reviewer",
}

_RESOURCE_KIND_MAP: dict[TenantResourceKind, ResourceType] = {
    TenantResourceKind.PROJECT: ResourceType.PROJECT,
    TenantResourceKind.SECRET: ResourceType.SECRET,
    TenantResourceKind.MEMORY: ResourceType.ARTIFACT,
    TenantResourceKind.ARTIFACT: ResourceType.ARTIFACT,
}


def _sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _canonical_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


class TenantGovernanceEngine:
    """Multi-user, multi-tenant isolation, RBAC, audit, quota, approval, export, and deletion engine."""

    def __init__(
        self,
        *,
        audit_log: AuditLog | None = None,
        approval_enforcer: ApprovalGateEnforcer | None = None,
        data_governance: DataGovernanceRegistry | None = None,
    ) -> None:
        self._audit = audit_log or AuditLog()
        self._approvals = approval_enforcer or ApprovalGateEnforcer()
        self._data_gov = data_governance or DataGovernanceRegistry()

        self._tenants: dict[str, Tenant] = {}
        self._projects: dict[str, TenantProject] = {}
        self._resources: dict[str, TenantResourceRecord] = {}
        # (tenant_id, user_id) -> UserMembership
        self._memberships: dict[tuple[str, str], UserMembership] = {}
        # service_id -> ScopedServiceIdentity
        self._service_identities: dict[str, ScopedServiceIdentity] = {}
        # tenant_id -> TenantQuotaPolicy
        self._quotas: dict[str, TenantQuotaPolicy] = {}
        # tenant_id -> list[BillingUsageEvent]
        self._usage_events: dict[str, list[BillingUsageEvent]] = {}
        # request_id -> tenant_id (strict tenant binding for approval requests)
        self._approval_tenants: dict[str, str] = {}

    @property
    def audit_log(self) -> AuditLog:
        return self._audit

    def _require_active_tenant(self, tenant_id: str) -> Tenant:
        tenant = self._tenants.get(tenant_id)
        if tenant is None:
            raise TenantNotFoundError(f"Tenant '{tenant_id}' not found.")
        if tenant.status != TenantStatus.ACTIVE:
            raise TenantIsolationError(
                f"Tenant '{tenant_id}' is '{tenant.status.value}' and cannot accept operations."
            )
        return tenant

    # ------------------------------------------------------------------
    # Tenant & Project Isolation
    # ------------------------------------------------------------------

    def create_tenant(
        self,
        tenant_id: str,
        name: str,
        owner_id: str,
        metadata: dict[str, str] | None = None,
    ) -> Tenant:
        """Create an isolated tenant, default quota policy, and initial owner membership."""
        if tenant_id in self._tenants:
            raise ValueError(f"Tenant '{tenant_id}' already exists.")
        tenant = Tenant(
            tenant_id=tenant_id,
            name=name,
            owner_id=owner_id,
            metadata=dict(metadata or {}),
        )
        self._tenants[tenant_id] = tenant
        self._quotas[tenant_id] = TenantQuotaPolicy(tenant_id=tenant_id)
        self._usage_events[tenant_id] = []
        self._memberships[(tenant_id, owner_id)] = UserMembership(
            user_id=owner_id,
            tenant_id=tenant_id,
            roles=[Role.PROJECT_ADMIN],
            project_ids=[],
            granted_by=owner_id,
        )
        self._audit.record(
            actor=owner_id,
            action="tenant:create",
            inputs={"tenant_id": tenant_id, "name": name},
            outputs={"owner_id": owner_id, "status": tenant.status.value},
            policy_decision=PolicyDecision.ALLOW,
        )
        return tenant

    def get_tenant(self, tenant_id: str) -> Tenant | None:
        return self._tenants.get(tenant_id)

    def register_project(
        self,
        tenant_id: str,
        project_id: str,
        name: str,
        owner_id: str,
    ) -> TenantProject:
        """Register a project strictly bound to a single tenant, enforcing project quota."""
        self._require_active_tenant(tenant_id)
        if project_id in self._projects:
            raise ValueError(f"Project '{project_id}' already exists.")
        decision = self.check_access(
            actor_id=owner_id,
            target_tenant_id=tenant_id,
            permission=Permission.PROJECT_CREATE,
        )
        if not decision.allowed:
            raise TenantIsolationError(decision.reason)

        quota = self._quotas[tenant_id]
        current_count = sum(1 for p in self._projects.values() if p.tenant_id == tenant_id)
        if current_count >= quota.max_projects:
            raise QuotaExceededError(
                f"Tenant '{tenant_id}' reached max_projects quota ({quota.max_projects})."
            )

        project = TenantProject(
            project_id=project_id,
            tenant_id=tenant_id,
            name=name,
            owner_id=owner_id,
        )
        self._projects[project_id] = project
        # Add project to owner's project_ids if not already present.
        membership = self._memberships.get((tenant_id, owner_id))
        if membership and project_id not in membership.project_ids:
            membership.project_ids.append(project_id)

        self._audit.record(
            actor=owner_id,
            action="project:register",
            inputs={"tenant_id": tenant_id, "project_id": project_id, "name": name},
            outputs={"project_id": project_id},
            policy_decision=PolicyDecision.ALLOW,
        )
        return project

    def store_resource(
        self,
        *,
        tenant_id: str,
        project_id: str,
        resource_id: str,
        kind: TenantResourceKind,
        name: str,
        owner_id: str,
        payload: dict[str, Any],
        classification: DataClassification = DataClassification.CONFIDENTIAL,
        privacy_level: PrivacyLevel = PrivacyLevel.NONE,
    ) -> TenantResourceRecord:
        """Store a tenant-scoped secret, memory, artifact, or project resource."""
        self._require_active_tenant(tenant_id)
        project = self._projects.get(project_id)
        if project is None or project.tenant_id != tenant_id:
            self._audit.record(
                actor=owner_id,
                action="resource:store",
                inputs={
                    "tenant_id": tenant_id,
                    "project_id": project_id,
                    "resource_id": resource_id,
                },
                outputs={"error": "project_not_in_tenant"},
                policy_decision=PolicyDecision.DENY,
            )
            raise TenantIsolationError(
                f"Project '{project_id}' does not belong to tenant '{tenant_id}'."
            )

        decision = self.check_access(
            actor_id=owner_id,
            target_tenant_id=tenant_id,
            permission=Permission.ENV_CREATE,
            project_id=project_id,
            resource_kind=kind,
        )
        if not decision.allowed:
            raise TenantIsolationError(decision.reason)

        record = TenantResourceRecord(
            resource_id=resource_id,
            tenant_id=tenant_id,
            project_id=project_id,
            kind=kind,
            name=name,
            owner_id=owner_id,
            payload=dict(payload),
            classification=classification,
            privacy_level=privacy_level,
        )
        scoped_key = f"{tenant_id}:{resource_id}"
        self._resources[scoped_key] = record
        self._data_gov.register_asset(
            DataAssetGovernance(
                asset_id=scoped_key,
                classification=classification,
                privacy_level=privacy_level,
                source_permission=SourcePermission(
                    source_id=f"{tenant_id}/{project_id}/{kind.value}",
                    allowed_roles={r.value for r in Role},
                    allowed_actions={"read", "export", "delete"},
                    allow_external_sharing=False,
                ),
                retention_policy=RetentionPolicy(retention_days=365, auto_delete=False),
                deletion_requirement=DeletionRequirement(
                    deletable=True,
                    requires_approval=True,
                    deletion_method="hard_purge",
                ),
                tags={"tenant_id": tenant_id, "project_id": project_id, "kind": kind.value},
            )
        )
        self._audit.record(
            actor=owner_id,
            action="resource:store",
            inputs={
                "tenant_id": tenant_id,
                "project_id": project_id,
                "resource_id": resource_id,
                "kind": kind.value,
            },
            outputs={"stored": True},
            policy_decision=PolicyDecision.ALLOW,
        )
        return record

    def list_tenant_resources(
        self,
        *,
        actor_id: str,
        target_tenant_id: str,
        kind: TenantResourceKind | None = None,
        project_id: str | None = None,
        service_token: str | None = None,
    ) -> list[TenantResourceRecord]:
        """Return strictly tenant-scoped resources after verifying actor isolation."""
        self._require_active_tenant(target_tenant_id)
        decision = self.check_access(
            actor_id=actor_id,
            target_tenant_id=target_tenant_id,
            permission=Permission.PROJECT_READ,
            project_id=project_id,
            resource_kind=kind,
            service_token=service_token,
        )
        if not decision.allowed:
            raise TenantIsolationError(decision.reason)

        results: list[TenantResourceRecord] = []
        for rec in self._resources.values():
            if rec.tenant_id != target_tenant_id:
                continue
            if kind is not None and rec.kind != kind:
                continue
            if project_id is not None and rec.project_id != project_id:
                continue
            results.append(rec)
        return results

    # ------------------------------------------------------------------
    # RBAC & Scoped Service Identities
    # ------------------------------------------------------------------

    def grant_membership(
        self,
        *,
        tenant_id: str,
        user_id: str,
        roles: list[Role],
        project_ids: list[str] | None = None,
        granted_by: str,
        reason: str = "",
    ) -> UserMembership:
        """Grant tenant-scoped RBAC roles to a user with tamper-evident audit logging."""
        self._require_active_tenant(tenant_id)
        self._require_tenant_admin(tenant_id, granted_by)

        for pid in project_ids or []:
            proj = self._projects.get(pid)
            if proj is None or proj.tenant_id != tenant_id:
                raise TenantIsolationError(
                    f"Cannot bind user '{user_id}' to project '{pid}' outside tenant '{tenant_id}'."
                )

        membership = UserMembership(
            user_id=user_id,
            tenant_id=tenant_id,
            roles=list(dict.fromkeys(roles)),
            project_ids=list(dict.fromkeys(project_ids or [])),
            granted_by=granted_by,
        )
        self._memberships[(tenant_id, user_id)] = membership
        self._audit.record(
            actor=granted_by,
            action="rbac:membership_grant",
            inputs={
                "tenant_id": tenant_id,
                "target_user_id": user_id,
                "roles": [r.value for r in membership.roles],
                "project_ids": membership.project_ids,
                "reason": reason,
            },
            outputs={"active": True},
            policy_decision=PolicyDecision.ALLOW,
        )
        return membership

    def update_membership_roles(
        self,
        *,
        tenant_id: str,
        user_id: str,
        roles: list[Role],
        changed_by: str,
        project_ids: list[str] | None = None,
        reason: str = "",
    ) -> UserMembership:
        """Update a user's RBAC roles within a tenant; every change is audited."""
        self._require_active_tenant(tenant_id)
        self._require_tenant_admin(tenant_id, changed_by)

        membership = self._memberships.get((tenant_id, user_id))
        if membership is None or not membership.active:
            raise TenantIsolationError(
                f"User '{user_id}' is not an active member of tenant '{tenant_id}'."
            )

        before_roles = [r.value for r in membership.roles]
        before_projects = list(membership.project_ids)
        membership.roles = list(dict.fromkeys(roles))
        if project_ids is not None:
            for pid in project_ids:
                proj = self._projects.get(pid)
                if proj is None or proj.tenant_id != tenant_id:
                    raise TenantIsolationError(
                        f"Project '{pid}' does not belong to tenant '{tenant_id}'."
                    )
            membership.project_ids = list(dict.fromkeys(project_ids))

        self._audit.record(
            actor=changed_by,
            action="rbac:role_change",
            inputs={
                "tenant_id": tenant_id,
                "target_user_id": user_id,
                "before_roles": before_roles,
                "after_roles": [r.value for r in membership.roles],
                "before_projects": before_projects,
                "after_projects": list(membership.project_ids),
                "reason": reason,
            },
            outputs={"updated": True},
            policy_decision=PolicyDecision.ALLOW,
        )
        return membership

    def create_service_identity(
        self,
        *,
        tenant_id: str,
        service_id: str,
        name: str,
        allowed_projects: list[str],
        allowed_permissions: list[Permission],
        created_by: str,
        ttl_seconds: int | None = 86400,
    ) -> ServiceIdentityProvisioned:
        """Create a least-privilege, tenant- and project-scoped service identity."""
        self._require_active_tenant(tenant_id)
        self._require_tenant_admin(tenant_id, created_by)
        if service_id in self._service_identities:
            raise ValueError(f"Service identity '{service_id}' already exists.")

        for pid in allowed_projects:
            proj = self._projects.get(pid)
            if proj is None or proj.tenant_id != tenant_id:
                raise TenantIsolationError(
                    f"Service identity cannot scope to project '{pid}' outside tenant '{tenant_id}'."
                )

        plaintext_token = f"envsvc_{tenant_id}_{secrets.token_urlsafe(24)}"
        expires_at = (
            datetime.now(UTC) + timedelta(seconds=ttl_seconds) if ttl_seconds is not None else None
        )
        identity = ScopedServiceIdentity(
            service_id=service_id,
            tenant_id=tenant_id,
            name=name,
            allowed_projects=list(dict.fromkeys(allowed_projects)),
            allowed_permissions=list(dict.fromkeys(allowed_permissions)),
            token_sha256=_sha256_hex(plaintext_token),
            created_by=created_by,
            expires_at=expires_at,
        )
        self._service_identities[service_id] = identity
        self._audit.record(
            actor=created_by,
            action="service_identity:create",
            inputs={
                "tenant_id": tenant_id,
                "service_id": service_id,
                "allowed_projects": identity.allowed_projects,
                "allowed_permissions": [p.value for p in identity.allowed_permissions],
            },
            outputs={"created": True},
            policy_decision=PolicyDecision.ALLOW,
        )
        return ServiceIdentityProvisioned(identity=identity, plaintext_token=plaintext_token)

    def revoke_service_identity(
        self,
        *,
        tenant_id: str,
        service_id: str,
        revoked_by: str,
    ) -> ScopedServiceIdentity:
        """Revoke a scoped service identity within its owning tenant."""
        self._require_active_tenant(tenant_id)
        self._require_tenant_admin(tenant_id, revoked_by)
        identity = self._service_identities.get(service_id)
        if identity is None or identity.tenant_id != tenant_id:
            raise TenantIsolationError(
                f"Service identity '{service_id}' not found in tenant '{tenant_id}'."
            )
        identity.revoked = True
        self._audit.record(
            actor=revoked_by,
            action="service_identity:revoke",
            inputs={"tenant_id": tenant_id, "service_id": service_id},
            outputs={"revoked": True},
            policy_decision=PolicyDecision.ALLOW,
        )
        return identity

    def check_access(
        self,
        *,
        actor_id: str,
        target_tenant_id: str,
        permission: Permission,
        project_id: str | None = None,
        resource_kind: TenantResourceKind | None = None,
        service_token: str | None = None,
    ) -> TenantAccessDecision:
        """Fail-closed authorization check enforcing strict tenant, project, and RBAC boundaries."""
        if target_tenant_id not in self._tenants:
            return self._deny_access(
                actor_id=actor_id,
                actor_type="service" if service_token else "user",
                target_tenant_id=target_tenant_id,
                project_id=project_id,
                permission=permission,
                reason=f"Tenant '{target_tenant_id}' does not exist.",
                cross_tenant_blocked=True,
            )

        if service_token is not None:
            return self._check_service_identity_access(
                service_id=actor_id,
                service_token=service_token,
                target_tenant_id=target_tenant_id,
                permission=permission,
                project_id=project_id,
            )

        membership = self._memberships.get((target_tenant_id, actor_id))
        if membership is None or not membership.active:
            return self._deny_access(
                actor_id=actor_id,
                actor_type=ActorType.USER.value,
                target_tenant_id=target_tenant_id,
                project_id=project_id,
                permission=permission,
                reason=(
                    f"Cross-tenant access denied: actor '{actor_id}' is not a member of "
                    f"tenant '{target_tenant_id}'."
                ),
                cross_tenant_blocked=True,
            )

        if project_id is not None:
            project = self._projects.get(project_id)
            if project is None or project.tenant_id != target_tenant_id:
                return self._deny_access(
                    actor_id=actor_id,
                    actor_type=ActorType.USER.value,
                    target_tenant_id=target_tenant_id,
                    project_id=project_id,
                    permission=permission,
                    reason=(
                        f"Cross-tenant project access denied: project '{project_id}' does not "
                        f"belong to tenant '{target_tenant_id}'."
                    ),
                    cross_tenant_blocked=True,
                )

        # Delegate RBAC evaluation to ENVIOR's canonical packages.common_models.identity_access.authorize.
        identity = Identity(
            actor_id=actor_id,
            actor_type=ActorType.USER,
            roles=frozenset(membership.roles),
            project_memberships=frozenset(membership.project_ids),
            attributes={"tenant_id": target_tenant_id},
        )
        resource: Resource | None = None
        if project_id is not None:
            proj = self._projects[project_id]
            resource = Resource(
                resource_type=_RESOURCE_KIND_MAP.get(
                    resource_kind or TenantResourceKind.PROJECT, ResourceType.PROJECT
                ),
                resource_id=project_id,
                project_id=project_id,
                owner_id=proj.owner_id,
                attributes={"tenant_id": target_tenant_id},
            )
        # Tenant-level PROJECT_ADMINs have full access to projects within their own tenant.
        if (
            Role.PROJECT_ADMIN in membership.roles
            and project_id is not None
            and project_id not in identity.project_memberships
        ):
            identity = identity.model_copy(
                update={"project_memberships": identity.project_memberships | {project_id}}
            )

        authz = authorize(identity, permission, resource=resource)
        if not authz.allowed:
            return self._deny_access(
                actor_id=actor_id,
                actor_type=ActorType.USER.value,
                target_tenant_id=target_tenant_id,
                project_id=project_id,
                permission=permission,
                reason=authz.reason,
                cross_tenant_blocked=False,
            )

        return TenantAccessDecision(
            allowed=True,
            reason=authz.reason,
            actor_id=actor_id,
            actor_type=ActorType.USER.value,
            target_tenant_id=target_tenant_id,
            project_id=project_id,
            permission=permission,
            cross_tenant_blocked=False,
        )

    def _check_service_identity_access(
        self,
        *,
        service_id: str,
        service_token: str,
        target_tenant_id: str,
        permission: Permission,
        project_id: str | None,
    ) -> TenantAccessDecision:
        svc = self._service_identities.get(service_id)
        if svc is None:
            return self._deny_access(
                actor_id=service_id,
                actor_type=ActorType.SERVICE.value,
                target_tenant_id=target_tenant_id,
                project_id=project_id,
                permission=permission,
                reason=f"Unknown service identity '{service_id}'.",
                cross_tenant_blocked=True,
            )
        if svc.revoked:
            return self._deny_access(
                actor_id=service_id,
                actor_type=ActorType.SERVICE.value,
                target_tenant_id=target_tenant_id,
                project_id=project_id,
                permission=permission,
                reason=f"Service identity '{service_id}' has been revoked.",
                cross_tenant_blocked=False,
            )
        if svc.expires_at is not None and datetime.now(UTC) >= svc.expires_at:
            return self._deny_access(
                actor_id=service_id,
                actor_type=ActorType.SERVICE.value,
                target_tenant_id=target_tenant_id,
                project_id=project_id,
                permission=permission,
                reason=f"Service identity '{service_id}' has expired.",
                cross_tenant_blocked=False,
            )
        if not hmac.compare_digest(svc.token_sha256, _sha256_hex(service_token)):
            return self._deny_access(
                actor_id=service_id,
                actor_type=ActorType.SERVICE.value,
                target_tenant_id=target_tenant_id,
                project_id=project_id,
                permission=permission,
                reason="Invalid service identity token.",
                cross_tenant_blocked=False,
            )
        if svc.tenant_id != target_tenant_id:
            return self._deny_access(
                actor_id=service_id,
                actor_type=ActorType.SERVICE.value,
                target_tenant_id=target_tenant_id,
                project_id=project_id,
                permission=permission,
                reason=(
                    f"Cross-tenant access denied: service '{service_id}' is bound to "
                    f"tenant '{svc.tenant_id}', not '{target_tenant_id}'."
                ),
                cross_tenant_blocked=True,
            )
        if permission not in svc.allowed_permissions:
            return self._deny_access(
                actor_id=service_id,
                actor_type=ActorType.SERVICE.value,
                target_tenant_id=target_tenant_id,
                project_id=project_id,
                permission=permission,
                reason=f"Service '{service_id}' lacks scoped permission '{permission.value}'.",
                cross_tenant_blocked=False,
            )
        if (
            project_id is not None
            and svc.allowed_projects
            and project_id not in svc.allowed_projects
        ):
            return self._deny_access(
                actor_id=service_id,
                actor_type=ActorType.SERVICE.value,
                target_tenant_id=target_tenant_id,
                project_id=project_id,
                permission=permission,
                reason=f"Service '{service_id}' is not scoped for project '{project_id}'.",
                cross_tenant_blocked=False,
            )
        return TenantAccessDecision(
            allowed=True,
            reason=f"Allowed via scoped service identity '{service_id}'.",
            actor_id=service_id,
            actor_type=ActorType.SERVICE.value,
            target_tenant_id=target_tenant_id,
            project_id=project_id,
            permission=permission,
            cross_tenant_blocked=False,
        )

    def _deny_access(
        self,
        *,
        actor_id: str,
        actor_type: str,
        target_tenant_id: str,
        project_id: str | None,
        permission: Permission,
        reason: str,
        cross_tenant_blocked: bool,
    ) -> TenantAccessDecision:
        self._audit.record(
            actor=actor_id,
            action="access:cross_tenant_denied" if cross_tenant_blocked else "access:denied",
            inputs={
                "tenant_id": target_tenant_id,
                "project_id": project_id,
                "permission": permission.value,
                "actor_type": actor_type,
            },
            outputs={"allowed": False, "reason": reason},
            policy_decision=PolicyDecision.DENY,
        )
        return TenantAccessDecision(
            allowed=False,
            reason=reason,
            actor_id=actor_id,
            actor_type=actor_type,
            target_tenant_id=target_tenant_id,
            project_id=project_id,
            permission=permission,
            cross_tenant_blocked=cross_tenant_blocked,
        )

    def _require_tenant_admin(self, tenant_id: str, actor_id: str) -> UserMembership:
        membership = self._memberships.get((tenant_id, actor_id))
        if membership is None or not membership.active:
            raise TenantIsolationError(
                f"Actor '{actor_id}' is not an active member of tenant '{tenant_id}'."
            )
        if not any(r in {Role.PROJECT_ADMIN, Role.PLATFORM_ADMIN} for r in membership.roles):
            raise TenantIsolationError(
                f"Actor '{actor_id}' requires tenant admin role in tenant '{tenant_id}'."
            )
        return membership

    # ------------------------------------------------------------------
    # Quotas & Billing Attribution
    # ------------------------------------------------------------------

    def set_quota_policy(
        self,
        *,
        tenant_id: str,
        updated_by: str,
        max_projects: int,
        max_storage_mb: float,
        max_jobs_per_day: int,
        max_tokens_per_day: int,
        max_monthly_spend_usd: float,
    ) -> TenantQuotaPolicy:
        """Update per-tenant quota limits with audit logging."""
        self._require_active_tenant(tenant_id)
        self._require_tenant_admin(tenant_id, updated_by)
        policy = TenantQuotaPolicy(
            tenant_id=tenant_id,
            max_projects=max_projects,
            max_storage_mb=max_storage_mb,
            max_jobs_per_day=max_jobs_per_day,
            max_tokens_per_day=max_tokens_per_day,
            max_monthly_spend_usd=max_monthly_spend_usd,
        )
        self._quotas[tenant_id] = policy
        self._audit.record(
            actor=updated_by,
            action="quota:update",
            inputs={"tenant_id": tenant_id, **policy.model_dump(exclude={"tenant_id"})},
            outputs={"updated": True},
            policy_decision=PolicyDecision.ALLOW,
        )
        return policy

    def record_usage(
        self,
        *,
        tenant_id: str,
        project_id: str,
        actor_id: str,
        category: str,
        jobs_delta: int = 0,
        tokens_delta: int = 0,
        storage_mb_delta: float = 0.0,
        cost_usd: float = 0.0,
    ) -> BillingUsageEvent:
        """Enforce tenant quotas fail-closed and record attributed usage."""
        self._require_active_tenant(tenant_id)
        proj = self._projects.get(project_id)
        if proj is None or proj.tenant_id != tenant_id:
            raise TenantIsolationError(
                f"Project '{project_id}' does not belong to tenant '{tenant_id}'."
            )

        quota = self._quotas[tenant_id]
        events = self._usage_events.setdefault(tenant_id, [])
        cur_jobs = sum(e.jobs_delta for e in events)
        cur_tokens = sum(e.tokens_delta for e in events)
        cur_storage = sum(e.storage_mb_delta for e in events)
        cur_spend = sum(e.cost_usd for e in events)

        if cur_jobs + jobs_delta > quota.max_jobs_per_day:
            raise QuotaExceededError(
                f"Tenant '{tenant_id}' exceeded max_jobs_per_day ({quota.max_jobs_per_day})."
            )
        if cur_tokens + tokens_delta > quota.max_tokens_per_day:
            raise QuotaExceededError(
                f"Tenant '{tenant_id}' exceeded max_tokens_per_day ({quota.max_tokens_per_day})."
            )
        if cur_storage + storage_mb_delta > quota.max_storage_mb:
            raise QuotaExceededError(
                f"Tenant '{tenant_id}' exceeded max_storage_mb ({quota.max_storage_mb})."
            )
        if cur_spend + cost_usd > quota.max_monthly_spend_usd:
            raise QuotaExceededError(
                f"Tenant '{tenant_id}' exceeded max_monthly_spend_usd (${quota.max_monthly_spend_usd:.2f})."
            )

        event = BillingUsageEvent(
            event_id=f"usg_{uuid.uuid4().hex[:12]}",
            tenant_id=tenant_id,
            project_id=project_id,
            actor_id=actor_id,
            category=category,
            jobs_delta=jobs_delta,
            tokens_delta=tokens_delta,
            storage_mb_delta=storage_mb_delta,
            cost_usd=cost_usd,
        )
        events.append(event)
        return event

    def get_billing_summary(self, tenant_id: str) -> TenantBillingSummary:
        """Return per-project and per-category billing attribution and quota utilization."""
        if tenant_id not in self._tenants:
            raise TenantNotFoundError(f"Tenant '{tenant_id}' not found.")
        quota = self._quotas[tenant_id]
        events = self._usage_events.get(tenant_id, [])
        total_projects = sum(1 for p in self._projects.values() if p.tenant_id == tenant_id)
        total_jobs = sum(e.jobs_delta for e in events)
        total_tokens = sum(e.tokens_delta for e in events)
        total_storage = round(sum(e.storage_mb_delta for e in events), 4)
        total_cost = round(sum(e.cost_usd for e in events), 6)

        cost_by_project: dict[str, float] = {}
        cost_by_category: dict[str, float] = {}
        for ev in events:
            cost_by_project[ev.project_id] = round(
                cost_by_project.get(ev.project_id, 0.0) + ev.cost_usd, 6
            )
            cost_by_category[ev.category] = round(
                cost_by_category.get(ev.category, 0.0) + ev.cost_usd, 6
            )

        return TenantBillingSummary(
            tenant_id=tenant_id,
            quota=quota,
            total_projects=total_projects,
            total_jobs=total_jobs,
            total_tokens=total_tokens,
            total_storage_mb=total_storage,
            total_cost_usd=total_cost,
            cost_by_project=cost_by_project,
            cost_by_category=cost_by_category,
            utilization_pct={
                "projects": round((total_projects / quota.max_projects) * 100.0, 2),
                "jobs": round((total_jobs / quota.max_jobs_per_day) * 100.0, 2),
                "tokens": round((total_tokens / quota.max_tokens_per_day) * 100.0, 2),
                "storage": round((total_storage / quota.max_storage_mb) * 100.0, 2),
                "spend": round((total_cost / quota.max_monthly_spend_usd) * 100.0, 2),
            },
        )

    # ------------------------------------------------------------------
    # Collaboration & Approval Workflow
    # ------------------------------------------------------------------

    def request_collaboration_approval(
        self,
        *,
        tenant_id: str,
        requester_id: str,
        category: GateCategory,
        action: str,
        resource: str,
        reason: str = "",
        ttl_seconds: int | None = 3600,
    ) -> CollaborationApprovalSummary:
        """Create a tenant-scoped human approval request via ApprovalGateEnforcer."""
        self._require_active_tenant(tenant_id)
        membership = self._memberships.get((tenant_id, requester_id))
        if membership is None or not membership.active:
            raise TenantIsolationError(
                f"Requester '{requester_id}' is not an active member of tenant '{tenant_id}'."
            )
        req = self._approvals.request_approval(
            category=category,
            action=action,
            actor_id=requester_id,
            resource=resource,
            reason=reason,
            ttl_seconds=ttl_seconds,
        )
        self._approval_tenants[req.request_id] = tenant_id
        self._audit.record(
            actor=requester_id,
            action="approval:request",
            inputs={
                "tenant_id": tenant_id,
                "request_id": req.request_id,
                "category": category.value,
                "gated_action": action,
                "resource": resource,
            },
            outputs={"status": req.status.value},
            policy_decision=PolicyDecision.REQUIRE_APPROVAL,
        )
        return self._to_approval_summary(tenant_id, req)

    def decide_collaboration_approval(
        self,
        *,
        tenant_id: str,
        request_id: str,
        approver_id: str,
        approve: bool,
        note: str = "",
    ) -> CollaborationApprovalSummary:
        """Approve or deny a tenant-scoped request; blocks cross-tenant and self-approval."""
        self._require_active_tenant(tenant_id)
        bound_tenant = self._approval_tenants.get(request_id)
        if bound_tenant != tenant_id:
            raise TenantIsolationError(
                f"Approval request '{request_id}' does not belong to tenant '{tenant_id}'."
            )
        membership = self._memberships.get((tenant_id, approver_id))
        if membership is None or not membership.active:
            raise TenantIsolationError(
                f"Cross-tenant approver blocked: '{approver_id}' is not a member of tenant '{tenant_id}'."
            )
        approver_role = next(
            (_ROLE_TO_APPROVER_ROLE[r] for r in membership.roles if r in _ROLE_TO_APPROVER_ROLE),
            "developer",
        )
        if approve:
            req = self._approvals.approve(
                request_id=request_id,
                approver_id=approver_id,
                approver_role=approver_role,
                note=note,
            )
        else:
            req = self._approvals.deny(
                request_id=request_id,
                approver_id=approver_id,
                approver_role=approver_role,
                note=note,
            )
        self._audit.record(
            actor=approver_id,
            action="approval:approve" if approve else "approval:deny",
            inputs={"tenant_id": tenant_id, "request_id": request_id, "note": note},
            outputs={"status": req.status.value},
            policy_decision=PolicyDecision.ALLOW if approve else PolicyDecision.DENY,
        )
        return self._to_approval_summary(tenant_id, req)

    def _to_approval_summary(
        self, tenant_id: str, req: ApprovalRequest
    ) -> CollaborationApprovalSummary:
        return CollaborationApprovalSummary(
            request_id=req.request_id,
            tenant_id=tenant_id,
            category=req.category,
            action=req.action,
            actor_id=req.actor_id,
            resource=req.resource,
            reason=req.reason,
            status=req.status,
            decided_by=req.decided_by,
            decision_note=req.decision_note,
            created_at=req.created_at,
            expires_at=req.expires_at,
        )

    # ------------------------------------------------------------------
    # Audit & Access Review
    # ------------------------------------------------------------------

    def get_tenant_audit_records(self, tenant_id: str) -> list[AuditRecord]:
        """Return tamper-evident audit records scoped strictly to tenant_id."""
        return [rec for rec in self._audit.records if rec.inputs.get("tenant_id") == tenant_id]

    def run_access_review(self, *, tenant_id: str, reviewer_id: str) -> AccessReviewReport:
        """Generate a governance access review report with audit hash-chain verification."""
        if tenant_id not in self._tenants:
            raise TenantNotFoundError(f"Tenant '{tenant_id}' not found.")
        decision = self.check_access(
            actor_id=reviewer_id,
            target_tenant_id=tenant_id,
            permission=Permission.SECURITY_READ,
        )
        if not decision.allowed:
            raise TenantIsolationError(decision.reason)

        memberships = [
            m for (tid, _), m in self._memberships.items() if tid == tenant_id and m.active
        ]
        services = [s for s in self._service_identities.values() if s.tenant_id == tenant_id]
        tenant_audit = self.get_tenant_audit_records(tenant_id)
        perm_changes = sum(
            1 for r in tenant_audit if r.action in {"rbac:membership_grant", "rbac:role_change"}
        )
        denied_cross = sum(1 for r in tenant_audit if r.action == "access:cross_tenant_denied")

        try:
            chain_valid = self._audit.verify_integrity()
        except AuditIntegrityError:
            chain_valid = False

        findings: list[AccessReviewFinding] = []
        now = datetime.now(UTC)
        for m in memberships:
            if Role.PLATFORM_ADMIN in m.roles or Role.PROJECT_ADMIN in m.roles:
                findings.append(
                    AccessReviewFinding(
                        severity="info",
                        subject_id=m.user_id,
                        summary=f"Privileged admin role held: {[r.value for r in m.roles]}",
                    )
                )
        for svc in services:
            if not svc.revoked and svc.expires_at is None:
                findings.append(
                    AccessReviewFinding(
                        severity="warning",
                        subject_id=svc.service_id,
                        summary="Active service identity has no expiration configured.",
                    )
                )
            elif not svc.revoked and svc.expires_at is not None and svc.expires_at <= now:
                findings.append(
                    AccessReviewFinding(
                        severity="warning",
                        subject_id=svc.service_id,
                        summary="Service identity is expired and should be revoked or rotated.",
                    )
                )
        if not chain_valid:
            findings.append(
                AccessReviewFinding(
                    severity="critical",
                    subject_id=tenant_id,
                    summary="Audit log hash-chain integrity verification failed.",
                )
            )

        self._audit.record(
            actor=reviewer_id,
            action="governance:access_review",
            inputs={"tenant_id": tenant_id},
            outputs={
                "memberships": len(memberships),
                "service_identities": len(services),
                "findings": len(findings),
                "audit_chain_valid": chain_valid,
            },
            policy_decision=PolicyDecision.ALLOW,
        )
        return AccessReviewReport(
            review_id=f"rev_{uuid.uuid4().hex[:12]}",
            tenant_id=tenant_id,
            reviewer_id=reviewer_id,
            active_memberships=memberships,
            service_identities=services,
            permission_change_count=perm_changes,
            denied_cross_tenant_attempts=denied_cross,
            audit_chain_valid=chain_valid,
            findings=findings,
        )

    # ------------------------------------------------------------------
    # Data Export & Verified Deletion
    # ------------------------------------------------------------------

    def export_tenant_data(self, *, tenant_id: str, requested_by: str) -> TenantExportBundle:
        """Export strictly tenant-scoped data with a SHA-256 integrity manifest."""
        self._require_active_tenant(tenant_id)
        self._require_tenant_admin(tenant_id, requested_by)

        projects = [p for p in self._projects.values() if p.tenant_id == tenant_id]
        resources = [r for r in self._resources.values() if r.tenant_id == tenant_id]
        memberships = [
            m for (tid, _), m in self._memberships.items() if tid == tenant_id and m.active
        ]
        billing = self.get_billing_summary(tenant_id)
        audit_count = len(self.get_tenant_audit_records(tenant_id))

        export_id = f"exp_{uuid.uuid4().hex[:12]}"
        digest = _canonical_digest(
            {
                "export_id": export_id,
                "tenant_id": tenant_id,
                "projects": [p.model_dump(mode="json") for p in projects],
                "resources": [r.model_dump(mode="json") for r in resources],
                "memberships": [m.model_dump(mode="json") for m in memberships],
                "billing_summary": billing.model_dump(mode="json"),
                "audit_event_count": audit_count,
            }
        )
        self._audit.record(
            actor=requested_by,
            action="data:export",
            inputs={"tenant_id": tenant_id, "export_id": export_id},
            outputs={
                "projects": len(projects),
                "resources": len(resources),
                "manifest_sha256": digest,
            },
            policy_decision=PolicyDecision.ALLOW,
        )
        return TenantExportBundle(
            export_id=export_id,
            tenant_id=tenant_id,
            requested_by=requested_by,
            projects=projects,
            resources=resources,
            memberships=memberships,
            billing_summary=billing,
            audit_event_count=audit_count,
            manifest_sha256=digest,
        )

    def delete_tenant_data(
        self,
        *,
        tenant_id: str,
        requested_by: str,
        approval_request_id: str,
    ) -> TenantDeletionReceipt:
        """Approval-gated, verified purge of all tenant projects, secrets, memory, artifacts, and tokens."""
        tenant = self._require_active_tenant(tenant_id)
        self._require_tenant_admin(tenant_id, requested_by)

        if self._approval_tenants.get(approval_request_id) != tenant_id:
            raise ApprovalBypassError(
                f"Approval '{approval_request_id}' is not bound to tenant '{tenant_id}'."
            )
        self._approvals.enforce(
            category=GateCategory.SENSITIVE_DATA,
            action="tenant:delete_data",
            actor_id=requested_by,
            resource=f"tenant:{tenant_id}",
            approval_id=approval_request_id,
        )

        # Verify DataGovernanceRegistry permits deletion with approval for every asset.
        tenant_resource_keys = [
            key for key, rec in self._resources.items() if rec.tenant_id == tenant_id
        ]
        for key in tenant_resource_keys:
            if not self._data_gov.can_delete(key, has_approval=True):
                raise TenantIsolationError(
                    f"Data governance policy blocks deletion of asset '{key}'."
                )

        deleted_by_kind: dict[str, int] = {k.value: 0 for k in TenantResourceKind}
        for key in tenant_resource_keys:
            rec = self._resources.pop(key)
            deleted_by_kind[rec.kind.value] = deleted_by_kind.get(rec.kind.value, 0) + 1

        project_ids = [pid for pid, p in self._projects.items() if p.tenant_id == tenant_id]
        for pid in project_ids:
            self._projects.pop(pid, None)

        revoked_services = 0
        for svc in self._service_identities.values():
            if svc.tenant_id == tenant_id and not svc.revoked:
                svc.revoked = True
                revoked_services += 1

        for (tid, _), membership in self._memberships.items():
            if tid == tenant_id:
                membership.active = False

        tenant.status = TenantStatus.DELETED

        residual = sum(1 for r in self._resources.values() if r.tenant_id == tenant_id) + sum(
            1 for p in self._projects.values() if p.tenant_id == tenant_id
        )
        deletion_id = f"del_{uuid.uuid4().hex[:12]}"
        receipt_digest = _canonical_digest(
            {
                "deletion_id": deletion_id,
                "tenant_id": tenant_id,
                "approval_request_id": approval_request_id,
                "deleted_projects": len(project_ids),
                "deleted_resources_by_kind": deleted_by_kind,
                "revoked_service_identities": revoked_services,
                "residual_record_count": residual,
            }
        )
        self._audit.record(
            actor=requested_by,
            action="data:delete_tenant",
            inputs={"tenant_id": tenant_id, "approval_request_id": approval_request_id},
            outputs={
                "deletion_id": deletion_id,
                "deleted_projects": len(project_ids),
                "deleted_resources_by_kind": deleted_by_kind,
                "residual_record_count": residual,
                "receipt_sha256": receipt_digest,
            },
            policy_decision=PolicyDecision.ALLOW,
        )
        return TenantDeletionReceipt(
            deletion_id=deletion_id,
            tenant_id=tenant_id,
            requested_by=requested_by,
            approval_request_id=approval_request_id,
            deleted_projects=len(project_ids),
            deleted_resources_by_kind=deleted_by_kind,
            revoked_service_identities=revoked_services,
            residual_record_count=residual,
            verified_clean=residual == 0,
            receipt_sha256=receipt_digest,
        )
