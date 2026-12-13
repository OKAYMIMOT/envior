"""Role- and resource-aware identity and authorization policy (PR 21.1)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from packages.common_models.rbac import (
    PLATFORM_WIDE_ROLES,
    ROLE_PERMISSIONS,
    Permission,
    Role,
)


class ActorType(StrEnum):
    """Canonical identity actor types."""

    USER = "user"
    AGENT = "agent"
    WORKER = "worker"
    SERVICE = "service"


class ResourceType(StrEnum):
    """Canonical resource types subject to authorization."""

    PLATFORM = "platform"
    INFRA = "infra"
    PROJECT = "project"
    ENVIRONMENT = "environment"
    JOB = "job"
    SECRET = "secret"
    ARTIFACT = "artifact"
    SECURITY = "security"


class Identity(BaseModel):
    """Authenticated principal with roles and resource/project memberships."""

    actor_id: str = Field(..., min_length=1)
    actor_type: ActorType = ActorType.USER
    roles: frozenset[Role] = Field(default_factory=frozenset)
    project_memberships: frozenset[str] = Field(default_factory=frozenset)
    attributes: dict[str, str] = Field(default_factory=dict)


class Resource(BaseModel):
    """Target resource for role- and resource-aware authorization."""

    resource_type: ResourceType
    resource_id: str = Field(..., min_length=1)
    project_id: str | None = None
    owner_id: str | None = None
    attributes: dict[str, str] = Field(default_factory=dict)


class AuthorizationDecision(BaseModel):
    """Result of an authorization policy evaluation."""

    allowed: bool
    reason: str
    permission: Permission
    matched_role: Role | None = None


class AuthorizationError(PermissionError):
    """Raised when an identity is not authorized to perform an action on a resource."""

    def __init__(self, decision: AuthorizationDecision) -> None:
        self.decision = decision
        super().__init__(decision.reason)


def authorize(
    identity: Identity,
    permission: Permission,
    resource: Resource | None = None,
) -> AuthorizationDecision:
    """Evaluate role- and resource-aware authorization for an identity."""
    if not identity.roles:
        return AuthorizationDecision(
            allowed=False,
            reason=f"Identity '{identity.actor_id}' has no assigned roles.",
            permission=permission,
        )

    roles_with_perm = [role for role in identity.roles if permission in ROLE_PERMISSIONS[role]]
    if not roles_with_perm:
        return AuthorizationDecision(
            allowed=False,
            reason=f"Identity '{identity.actor_id}' lacks permission '{permission.value}'.",
            permission=permission,
        )

    # Platform-wide roles bypass project membership checks.
    for role in roles_with_perm:
        if role in PLATFORM_WIDE_ROLES:
            return AuthorizationDecision(
                allowed=True,
                reason=f"Allowed via platform-wide role '{role.value}'.",
                permission=permission,
                matched_role=role,
            )

    # Project-scoped roles: evaluate against resource context.
    matched_role = roles_with_perm[0]

    if resource is None:
        if permission == Permission.PROJECT_CREATE or identity.project_memberships:
            return AuthorizationDecision(
                allowed=True,
                reason=f"Allowed via role '{matched_role.value}'.",
                permission=permission,
                matched_role=matched_role,
            )
        return AuthorizationDecision(
            allowed=False,
            reason=f"Identity '{identity.actor_id}' has no project memberships for '{permission.value}'.",
            permission=permission,
        )

    if resource.project_id is not None:
        if resource.project_id in identity.project_memberships:
            return AuthorizationDecision(
                allowed=True,
                reason=(
                    f"Allowed via role '{matched_role.value}' "
                    f"for project '{resource.project_id}'."
                ),
                permission=permission,
                matched_role=matched_role,
            )
        return AuthorizationDecision(
            allowed=False,
            reason=(
                f"Identity '{identity.actor_id}' is not a member of "
                f"project '{resource.project_id}'."
            ),
            permission=permission,
        )

    if resource.owner_id is not None:
        if resource.owner_id == identity.actor_id:
            return AuthorizationDecision(
                allowed=True,
                reason=f"Allowed as owner '{identity.actor_id}' with role '{matched_role.value}'.",
                permission=permission,
                matched_role=matched_role,
            )
        return AuthorizationDecision(
            allowed=False,
            reason=(
                f"Identity '{identity.actor_id}' is not the owner of "
                f"resource '{resource.resource_id}'."
            ),
            permission=permission,
        )

    if permission == Permission.PROJECT_CREATE:
        return AuthorizationDecision(
            allowed=True,
            reason=f"Allowed via role '{matched_role.value}' for project creation.",
            permission=permission,
            matched_role=matched_role,
        )

    return AuthorizationDecision(
        allowed=False,
        reason=(
            f"Resource '{resource.resource_id}' has no project or owner scope "
            f"for non-platform role '{matched_role.value}'."
        ),
        permission=permission,
    )


def require_authorization(
    identity: Identity,
    permission: Permission,
    resource: Resource | None = None,
) -> AuthorizationDecision:
    """Enforce authorization and raise AuthorizationError if denied."""
    decision = authorize(identity, permission, resource)
    if not decision.allowed:
        raise AuthorizationError(decision)
    return decision
