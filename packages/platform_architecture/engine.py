"""Core Reusable Platform Architecture Engine (PR 1.3 — Phase 3).

Implements:
1. Modular Tenant Context & Organization Provisioning
2. Global Identity & Multi-Org Membership (roles per org, invitations, revocation, workspace switching)
3. Versioned & Audited Organization Configuration Engine
4. Module Registry with Dependency Checks & Server-Side Permission Enforcement
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AccessDeniedError(PermissionError):
    """Raised when server-side module or permission enforcement denies access."""


class ModuleDependencyError(ValueError):
    """Raised when module activation/deactivation violates dependency constraints."""


class ConfigValidationError(ValueError):
    """Raised when an organization configuration payload fails validation."""


ROLE_PERMISSIONS: dict[str, set[str]] = {
    "org_admin": {
        "org:read",
        "org:write",
        "members:manage",
        "config:write",
        "modules:manage",
        "resources:read",
        "resources:write",
        "donations:review",
        "operations:execute",
        "reports:read",
        "integrations:manage",
    },
    "ops_manager": {
        "org:read",
        "resources:read",
        "resources:write",
        "donations:review",
        "operations:execute",
        "reports:read",
    },
    "volunteer": {
        "org:read",
        "resources:read",
        "operations:execute",
    },
    "partner": {
        "org:read",
        "resources:read",
        "reports:read",
    },
    "viewer": {
        "org:read",
        "reports:read",
    },
}


@dataclass
class TenantContext:
    """Explicit tenant execution context for modular backend services."""

    org_id: str
    user_id: str
    role: str
    permissions: set[str]
    session_id: str


@dataclass
class OrganizationRecord:
    """Provisioned organization without requiring code forks."""

    org_id: str
    slug: str
    name: str
    status: str = "active"
    created_at: str = field(default_factory=_utc_now)


@dataclass
class GlobalUser:
    """Global identity record with normalized unique email."""

    user_id: str
    email: str
    display_name: str
    is_active: bool = True
    created_at: str = field(default_factory=_utc_now)


@dataclass
class OrgMembership:
    """Organization-scoped membership allowing distinct roles per organization."""

    membership_id: str
    user_id: str
    org_id: str
    role: str
    status: str = "active"  # active | revoked
    created_at: str = field(default_factory=_utc_now)
    revoked_at: str | None = None


@dataclass
class MembershipInvitation:
    """Expirable invitation to join an organization with a specific role."""

    invitation_id: str
    org_id: str
    email: str
    role: str
    invited_by: str
    token: str
    status: str = "pending"  # pending | accepted | revoked
    created_at: str = field(default_factory=_utc_now)


@dataclass
class WorkspaceSession:
    """Active user session bound to a specific organization workspace."""

    session_id: str
    user_id: str
    active_org_id: str
    active_role: str
    switched_at: str = field(default_factory=_utc_now)


@dataclass
class OrgConfig:
    """Organization-level runtime configuration."""

    profile_name: str
    branding_primary_color: str = "#6b4c35"
    branding_logo_url: str = ""
    contact_email: str = ""
    timezone: str = "UTC"
    resource_categories: list[str] = field(
        default_factory=lambda: ["food", "clothing", "furniture", "household"]
    )
    donation_policies: dict[str, Any] = field(
        default_factory=lambda: {"require_inspection": True, "auto_publish_inventory": False}
    )
    workflow_statuses: list[str] = field(
        default_factory=lambda: ["intake", "review", "approved", "fulfilled", "closed"]
    )
    approval_rules: dict[str, Any] = field(
        default_factory=lambda: {"human_approval_required": True, "min_reviewers": 1}
    )
    notification_settings: dict[str, Any] = field(
        default_factory=lambda: {"email_enabled": True, "sms_enabled": False}
    )
    reporting_preferences: dict[str, Any] = field(
        default_factory=lambda: {"currency": "USD", "fiscal_year_start_month": 1}
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_name": self.profile_name,
            "branding_primary_color": self.branding_primary_color,
            "branding_logo_url": self.branding_logo_url,
            "contact_email": self.contact_email,
            "timezone": self.timezone,
            "resource_categories": list(self.resource_categories),
            "donation_policies": dict(self.donation_policies),
            "workflow_statuses": list(self.workflow_statuses),
            "approval_rules": dict(self.approval_rules),
            "notification_settings": dict(self.notification_settings),
            "reporting_preferences": dict(self.reporting_preferences),
        }


@dataclass
class OrgConfigVersion:
    """Immutable version snapshot of an organization's configuration."""

    org_id: str
    version: int
    config: dict[str, Any]
    updated_by: str
    updated_at: str = field(default_factory=_utc_now)


@dataclass
class OrgConfigAuditEntry:
    """Audit trail entry for organization configuration mutations."""

    audit_id: str
    org_id: str
    version: int
    actor_user_id: str
    changed_fields: list[str]
    timestamp: str = field(default_factory=_utc_now)


@dataclass
class ModuleDefinition:
    """Registry definition for an activatable platform module."""

    module_key: str
    display_name: str
    description: str
    dependencies: list[str] = field(default_factory=list)
    required_permissions: list[str] = field(default_factory=list)
    config_schema: dict[str, str] = field(default_factory=dict)
    core: bool = False


@dataclass
class OrgModuleActivation:
    """Tracks whether a module is enabled for a specific organization."""

    org_id: str
    module_key: str
    enabled: bool
    module_config: dict[str, Any] = field(default_factory=dict)
    updated_by: str = "system"
    updated_at: str = field(default_factory=_utc_now)


class PlatformArchitectureEngine:
    """In-memory repository & service layer for Reusable Platform Architecture."""

    def __init__(self) -> None:
        self._orgs: dict[str, OrganizationRecord] = {}
        self._org_slugs: dict[str, str] = {}
        self._users: dict[str, GlobalUser] = {}
        self._email_to_user: dict[str, str] = {}
        self._memberships: dict[tuple[str, str], OrgMembership] = {}
        self._invitations: dict[str, MembershipInvitation] = {}
        self._sessions: dict[str, WorkspaceSession] = {}
        self._config_versions: dict[str, list[OrgConfigVersion]] = {}
        self._config_audit: dict[str, list[OrgConfigAuditEntry]] = {}
        self._modules: dict[str, ModuleDefinition] = {}
        self._org_modules: dict[tuple[str, str], OrgModuleActivation] = {}

        self._register_default_modules()
        self._seed_default_platform()

    def _register_default_modules(self) -> None:
        defaults = [
            ModuleDefinition(
                module_key="platform_core",
                display_name="Platform Core",
                description="Identity, organizations, memberships, permissions, and audit.",
                dependencies=[],
                required_permissions=["org:read"],
                config_schema={"timezone": "string"},
                core=True,
            ),
            ModuleDefinition(
                module_key="resource_engine",
                display_name="Resource Engine",
                description="Donations, inventory lots, individual assets, and reservations.",
                dependencies=["platform_core"],
                required_permissions=["resources:read"],
                config_schema={"allow_negative_stock": "boolean"},
            ),
            ModuleDefinition(
                module_key="operations_engine",
                display_name="Operations Engine",
                description="Intake, review, fulfillment, scheduling, pickup, and delivery.",
                dependencies=["platform_core", "resource_engine"],
                required_permissions=["operations:execute"],
                config_schema={"require_delivery_signature": "boolean"},
            ),
            ModuleDefinition(
                module_key="intelligence_engine",
                display_name="Intelligence Engine",
                description="AI classification, matching recommendations, forecasting, and Q&A.",
                dependencies=["platform_core", "resource_engine"],
                required_permissions=["reports:read"],
                config_schema={"human_approval_required": "boolean"},
            ),
            ModuleDefinition(
                module_key="integration_engine",
                display_name="Integration Engine",
                description="MovingOn and external partner signed webhook gateway.",
                dependencies=["platform_core", "resource_engine"],
                required_permissions=["integrations:manage"],
                config_schema={"replay_window_seconds": "integer"},
            ),
        ]
        for mod in defaults:
            self._modules[mod.module_key] = mod

    def _seed_default_platform(self) -> None:
        org = self.provision_organization(
            slug="harborlight-hq",
            name="Harborlight Community Network",
            contact_email="ops@harborlight.example",
            timezone_name="America/Los_Angeles",
        )
        admin = self.register_user(
            email="admin@harborlight.example",
            display_name="Harborlight Admin",
        )
        self.add_membership(user_id=admin.user_id, org_id=org.org_id, role="org_admin")
        self.activate_module(org.org_id, "resource_engine", actor_user_id=admin.user_id)
        self.activate_module(org.org_id, "operations_engine", actor_user_id=admin.user_id)

    # ------------------------------------------------------------------
    # Organization Provisioning
    # ------------------------------------------------------------------
    def provision_organization(
        self,
        *,
        slug: str,
        name: str,
        contact_email: str = "",
        timezone_name: str = "UTC",
        actor_user_id: str = "system",
    ) -> OrganizationRecord:
        norm_slug = slug.strip().lower()
        if not norm_slug:
            raise ConfigValidationError("Organization slug cannot be empty.")
        if norm_slug in self._org_slugs:
            raise ConfigValidationError(f"Organization slug '{norm_slug}' already exists.")

        org_id = f"org_{secrets.token_hex(6)}"
        org = OrganizationRecord(org_id=org_id, slug=norm_slug, name=name.strip() or norm_slug)
        self._orgs[org_id] = org
        self._org_slugs[norm_slug] = org_id

        initial_cfg = OrgConfig(
            profile_name=org.name,
            contact_email=contact_email,
            timezone=timezone_name,
        )
        self._config_versions[org_id] = [
            OrgConfigVersion(
                org_id=org_id,
                version=1,
                config=initial_cfg.to_dict(),
                updated_by=actor_user_id,
            )
        ]
        self._config_audit[org_id] = [
            OrgConfigAuditEntry(
                audit_id=f"aud_{secrets.token_hex(6)}",
                org_id=org_id,
                version=1,
                actor_user_id=actor_user_id,
                changed_fields=["initial_provision"],
            )
        ]
        # Core module is always enabled on new organizations
        self._org_modules[(org_id, "platform_core")] = OrgModuleActivation(
            org_id=org_id,
            module_key="platform_core",
            enabled=True,
            updated_by=actor_user_id,
        )
        return org

    def list_organizations(self) -> list[OrganizationRecord]:
        return list(self._orgs.values())

    def get_organization(self, org_id: str) -> OrganizationRecord:
        if org_id not in self._orgs:
            raise KeyError(f"Organization '{org_id}' not found.")
        return self._orgs[org_id]

    # ------------------------------------------------------------------
    # Global Identity & Multi-Org Membership (PR 16)
    # ------------------------------------------------------------------
    def register_user(self, *, email: str, display_name: str) -> GlobalUser:
        norm_email = email.strip().lower()
        if "@" not in norm_email:
            raise ValueError("Valid email address is required.")
        if norm_email in self._email_to_user:
            raise ValueError(f"Email '{norm_email}' is already registered.")
        user_id = f"usr_{secrets.token_hex(6)}"
        user = GlobalUser(
            user_id=user_id,
            email=norm_email,
            display_name=display_name.strip() or norm_email,
        )
        self._users[user_id] = user
        self._email_to_user[norm_email] = user_id
        return user

    def list_users(self) -> list[GlobalUser]:
        return list(self._users.values())

    def add_membership(self, *, user_id: str, org_id: str, role: str) -> OrgMembership:
        if user_id not in self._users:
            raise KeyError(f"User '{user_id}' not found.")
        if org_id not in self._orgs:
            raise KeyError(f"Organization '{org_id}' not found.")
        if role not in ROLE_PERMISSIONS:
            raise ValueError(f"Unknown role '{role}'. Allowed: {sorted(ROLE_PERMISSIONS)}")

        membership = OrgMembership(
            membership_id=f"mem_{secrets.token_hex(6)}",
            user_id=user_id,
            org_id=org_id,
            role=role,
            status="active",
        )
        self._memberships[(user_id, org_id)] = membership
        return membership

    def invite_member(
        self, *, org_id: str, email: str, role: str, invited_by: str
    ) -> MembershipInvitation:
        if org_id not in self._orgs:
            raise KeyError(f"Organization '{org_id}' not found.")
        if role not in ROLE_PERMISSIONS:
            raise ValueError(f"Unknown role '{role}'.")
        norm_email = email.strip().lower()
        inv = MembershipInvitation(
            invitation_id=f"inv_{secrets.token_hex(6)}",
            org_id=org_id,
            email=norm_email,
            role=role,
            invited_by=invited_by,
            token=secrets.token_urlsafe(24),
        )
        self._invitations[inv.invitation_id] = inv
        return inv

    def accept_invitation(self, *, invitation_id: str, user_id: str) -> OrgMembership:
        inv = self._invitations.get(invitation_id)
        if inv is None or inv.status != "pending":
            raise ValueError("Invitation is invalid or no longer pending.")
        user = self._users.get(user_id)
        if user is None:
            raise KeyError(f"User '{user_id}' not found.")
        if user.email != inv.email:
            raise AccessDeniedError("Invitation email does not match authenticated user.")
        inv.status = "accepted"
        return self.add_membership(user_id=user_id, org_id=inv.org_id, role=inv.role)

    def revoke_membership(self, *, user_id: str, org_id: str) -> OrgMembership:
        mem = self._memberships.get((user_id, org_id))
        if mem is None:
            raise KeyError("Membership not found.")
        mem.status = "revoked"
        mem.revoked_at = _utc_now()
        # Invalidate any active workspace sessions for this user in the revoked org
        for sid, sess in list(self._sessions.items()):
            if sess.user_id == user_id and sess.active_org_id == org_id:
                del self._sessions[sid]
        return mem

    def list_user_memberships(self, user_id: str) -> list[OrgMembership]:
        return [
            m
            for m in self._memberships.values()
            if m.user_id == user_id and m.status == "active"
        ]

    def switch_workspace(self, *, user_id: str, target_org_id: str) -> WorkspaceSession:
        mem = self._memberships.get((user_id, target_org_id))
        if mem is None or mem.status != "active":
            raise AccessDeniedError(
                f"User '{user_id}' does not have an active membership in '{target_org_id}'."
            )
        session = WorkspaceSession(
            session_id=f"ses_{secrets.token_hex(8)}",
            user_id=user_id,
            active_org_id=target_org_id,
            active_role=mem.role,
        )
        self._sessions[session.session_id] = session
        return session

    def build_tenant_context(self, *, session_id: str) -> TenantContext:
        sess = self._sessions.get(session_id)
        if sess is None:
            raise AccessDeniedError("Invalid or revoked workspace session.")
        mem = self._memberships.get((sess.user_id, sess.active_org_id))
        if mem is None or mem.status != "active":
            raise AccessDeniedError("Membership is no longer active.")
        return TenantContext(
            org_id=sess.active_org_id,
            user_id=sess.user_id,
            role=mem.role,
            permissions=set(ROLE_PERMISSIONS.get(mem.role, set())),
            session_id=session_id,
        )

    # ------------------------------------------------------------------
    # Organization Configuration Engine (PR 17)
    # ------------------------------------------------------------------
    def get_org_config(self, org_id: str) -> OrgConfigVersion:
        versions = self._config_versions.get(org_id)
        if not versions:
            raise KeyError(f"Organization '{org_id}' not found.")
        return versions[-1]

    def get_org_config_history(self, org_id: str) -> list[OrgConfigVersion]:
        if org_id not in self._config_versions:
            raise KeyError(f"Organization '{org_id}' not found.")
        return list(self._config_versions[org_id])

    def get_org_config_audit(self, org_id: str) -> list[OrgConfigAuditEntry]:
        if org_id not in self._config_audit:
            raise KeyError(f"Organization '{org_id}' not found.")
        return list(self._config_audit[org_id])

    def update_org_config(
        self, *, org_id: str, updates: dict[str, Any], actor_user_id: str
    ) -> OrgConfigVersion:
        current = self.get_org_config(org_id)
        merged = dict(current.config)
        allowed_keys = set(OrgConfig(profile_name="").to_dict().keys())
        unknown = set(updates.keys()) - allowed_keys
        if unknown:
            raise ConfigValidationError(f"Unknown configuration keys: {sorted(unknown)}")

        if "branding_primary_color" in updates:
            color = str(updates["branding_primary_color"])
            if not (color.startswith("#") and len(color) in {4, 7}):
                raise ConfigValidationError("branding_primary_color must be a hex color (#RGB or #RRGGBB).")
        if "resource_categories" in updates and not isinstance(updates["resource_categories"], list):
            raise ConfigValidationError("resource_categories must be a list of strings.")
        if "workflow_statuses" in updates and not updates["workflow_statuses"]:
            raise ConfigValidationError("workflow_statuses cannot be empty.")

        changed_fields: list[str] = []
        for k, v in updates.items():
            if merged.get(k) != v:
                merged[k] = v
                changed_fields.append(k)

        new_version = OrgConfigVersion(
            org_id=org_id,
            version=current.version + 1,
            config=merged,
            updated_by=actor_user_id,
        )
        self._config_versions[org_id].append(new_version)
        self._config_audit[org_id].append(
            OrgConfigAuditEntry(
                audit_id=f"aud_{secrets.token_hex(6)}",
                org_id=org_id,
                version=new_version.version,
                actor_user_id=actor_user_id,
                changed_fields=changed_fields or ["no_op"],
            )
        )
        return new_version

    # ------------------------------------------------------------------
    # Module Registry & Server-Side Permissions (PR 18)
    # ------------------------------------------------------------------
    def list_modules(self) -> list[ModuleDefinition]:
        return list(self._modules.values())

    def get_org_modules(self, org_id: str) -> list[OrgModuleActivation]:
        if org_id not in self._orgs:
            raise KeyError(f"Organization '{org_id}' not found.")
        result: list[OrgModuleActivation] = []
        for mod_key in self._modules:
            act = self._org_modules.get((org_id, mod_key))
            if act is None:
                act = OrgModuleActivation(org_id=org_id, module_key=mod_key, enabled=False)
            result.append(act)
        return result

    def activate_module(
        self,
        org_id: str,
        module_key: str,
        *,
        actor_user_id: str,
        module_config: dict[str, Any] | None = None,
    ) -> OrgModuleActivation:
        if org_id not in self._orgs:
            raise KeyError(f"Organization '{org_id}' not found.")
        mod = self._modules.get(module_key)
        if mod is None:
            raise KeyError(f"Module '{module_key}' not registered.")

        missing_deps = [
            dep
            for dep in mod.dependencies
            if not (
                (org_id, dep) in self._org_modules and self._org_modules[(org_id, dep)].enabled
            )
        ]
        if missing_deps:
            raise ModuleDependencyError(
                f"Cannot activate '{module_key}' for '{org_id}': missing active dependencies {missing_deps}."
            )

        act = OrgModuleActivation(
            org_id=org_id,
            module_key=module_key,
            enabled=True,
            module_config=dict(module_config or {}),
            updated_by=actor_user_id,
        )
        self._org_modules[(org_id, module_key)] = act
        return act

    def deactivate_module(
        self, org_id: str, module_key: str, *, actor_user_id: str
    ) -> OrgModuleActivation:
        if org_id not in self._orgs:
            raise KeyError(f"Organization '{org_id}' not found.")
        mod = self._modules.get(module_key)
        if mod is None:
            raise KeyError(f"Module '{module_key}' not registered.")
        if mod.core:
            raise ModuleDependencyError(f"Core module '{module_key}' cannot be deactivated.")

        dependents = [
            other.module_key
            for other in self._modules.values()
            if module_key in other.dependencies
            and (org_id, other.module_key) in self._org_modules
            and self._org_modules[(org_id, other.module_key)].enabled
        ]
        if dependents:
            raise ModuleDependencyError(
                f"Cannot deactivate '{module_key}': active dependents {dependents} require it."
            )

        act = OrgModuleActivation(
            org_id=org_id,
            module_key=module_key,
            enabled=False,
            updated_by=actor_user_id,
        )
        self._org_modules[(org_id, module_key)] = act
        return act

    def enforce_module_access(
        self,
        *,
        org_id: str,
        user_id: str,
        module_key: str,
        required_permission: str | None = None,
    ) -> dict[str, Any]:
        """Server-side enforcement of membership, module activation, and permission."""
        mem = self._memberships.get((user_id, org_id))
        if mem is None or mem.status != "active":
            raise AccessDeniedError(
                f"Access denied: user '{user_id}' has no active membership in '{org_id}'."
            )
        mod = self._modules.get(module_key)
        if mod is None:
            raise AccessDeniedError(f"Access denied: unknown module '{module_key}'.")

        act = self._org_modules.get((org_id, module_key))
        if act is None or not act.enabled:
            raise AccessDeniedError(
                f"Access denied: module '{module_key}' is not active for organization '{org_id}'."
            )

        user_perms = ROLE_PERMISSIONS.get(mem.role, set())
        needed = set(mod.required_permissions)
        if required_permission:
            needed.add(required_permission)
        missing_perms = sorted(needed - user_perms)
        if missing_perms:
            raise AccessDeniedError(
                f"Access denied: role '{mem.role}' lacks permissions {missing_perms}."
            )

        return {
            "allowed": True,
            "org_id": org_id,
            "user_id": user_id,
            "role": mem.role,
            "module_key": module_key,
            "checked_permissions": sorted(needed),
        }

    def snapshot(self) -> dict[str, Any]:
        """Return a summary snapshot for Control Plane & Dashboard rendering."""
        return {
            "organizations": [
                {
                    "org_id": o.org_id,
                    "slug": o.slug,
                    "name": o.name,
                    "status": o.status,
                    "config_version": self._config_versions[o.org_id][-1].version,
                    "active_modules": [
                        a.module_key
                        for a in self.get_org_modules(o.org_id)
                        if a.enabled
                    ],
                }
                for o in self._orgs.values()
            ],
            "users_count": len(self._users),
            "active_memberships_count": sum(
                1 for m in self._memberships.values() if m.status == "active"
            ),
            "registered_modules": [
                {
                    "module_key": m.module_key,
                    "display_name": m.display_name,
                    "description": m.description,
                    "dependencies": m.dependencies,
                    "required_permissions": m.required_permissions,
                    "core": m.core,
                }
                for m in self._modules.values()
            ],
        }


_ENGINE: PlatformArchitectureEngine | None = None


def get_platform_engine() -> PlatformArchitectureEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = PlatformArchitectureEngine()
    return _ENGINE
