"""Reusable Platform Architecture engine (PR 1.3 — Phase 3).

Provides:
- Global Identity & Organization Memberships (multi-org roles, invitations, revocation, workspace switching)
- Versioned & Audited Organization Configuration Engine
- Module Registry with Dependency Validation & Server-Side Permission Enforcement
"""

from packages.platform_architecture.engine import (
    AccessDeniedError,
    ConfigValidationError,
    GlobalUser,
    MembershipInvitation,
    ModuleDependencyError,
    ModuleDefinition,
    OrgConfig,
    OrgConfigAuditEntry,
    OrgConfigVersion,
    OrgMembership,
    OrgModuleActivation,
    OrganizationRecord,
    PlatformArchitectureEngine,
    TenantContext,
    WorkspaceSession,
    get_platform_engine,
)

__all__ = [
    "AccessDeniedError",
    "ConfigValidationError",
    "GlobalUser",
    "MembershipInvitation",
    "ModuleDependencyError",
    "ModuleDefinition",
    "OrgConfig",
    "OrgConfigAuditEntry",
    "OrgConfigVersion",
    "OrgMembership",
    "OrgModuleActivation",
    "OrganizationRecord",
    "PlatformArchitectureEngine",
    "TenantContext",
    "WorkspaceSession",
    "get_platform_engine",
]
