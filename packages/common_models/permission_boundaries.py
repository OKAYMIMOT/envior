"""Explicit permission boundaries and capabilities for agents, workers, users, and services."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class ActorType(StrEnum):
    """Canonical actor categories subject to permission boundaries."""

    AGENT = "agent"
    WORKER = "worker"
    USER = "user"
    SERVICE = "service"


class Capability(StrEnum):
    """Explicit capabilities that can be granted or denied to an actor."""

    READ_REPO = "repo:read"
    WRITE_REPO = "repo:write"
    EXECUTE_SANDBOX = "sandbox:execute"
    EXECUTE_HOST_SHELL = "host:shell"
    READ_SECRETS = "secrets:read"
    MANAGE_SECRETS = "secrets:manage"
    DEPLOY_ENV = "env:deploy"
    ADMINISTER_PLATFORM = "platform:administer"
    CALL_EXTERNAL_API = "external:api"
    DISPATCH_WORKER = "worker:dispatch"
    APPROVE_ACTION = "action:approve"


DEFAULT_ACTOR_CAPABILITIES: dict[ActorType, frozenset[Capability]] = {
    ActorType.AGENT: frozenset(
        {
            Capability.READ_REPO,
            Capability.WRITE_REPO,
            Capability.EXECUTE_SANDBOX,
        }
    ),
    ActorType.WORKER: frozenset(
        {
            Capability.READ_REPO,
            Capability.EXECUTE_SANDBOX,
            Capability.CALL_EXTERNAL_API,
        }
    ),
    ActorType.USER: frozenset(
        {
            Capability.READ_REPO,
            Capability.WRITE_REPO,
            Capability.DEPLOY_ENV,
            Capability.APPROVE_ACTION,
        }
    ),
    ActorType.SERVICE: frozenset(
        {
            Capability.READ_REPO,
            Capability.DISPATCH_WORKER,
            Capability.CALL_EXTERNAL_API,
            Capability.READ_SECRETS,
        }
    ),
}


class PermissionBoundaryError(PermissionError):
    """Raised when an actor attempts an action outside its permission boundary."""


class PermissionBoundary(BaseModel):
    """Explicit capability boundary for an actor."""

    actor_type: ActorType
    actor_id: str
    allowed_capabilities: frozenset[Capability] = Field(default_factory=frozenset)
    denied_capabilities: frozenset[Capability] = Field(default_factory=frozenset)
    resource_scopes: tuple[str, ...] = ()


def default_boundary_for(
    actor_type: ActorType,
    actor_id: str,
    *,
    resource_scopes: tuple[str, ...] = (),
) -> PermissionBoundary:
    """Create a PermissionBoundary with default capabilities for the given actor type."""
    return PermissionBoundary(
        actor_type=actor_type,
        actor_id=actor_id,
        allowed_capabilities=DEFAULT_ACTOR_CAPABILITIES[actor_type],
        resource_scopes=resource_scopes,
    )


def check_capability(
    boundary: PermissionBoundary,
    capability: Capability,
    *,
    resource: str | None = None,
) -> bool:
    """Return True if the boundary permits the capability (and optional resource scope)."""
    if capability in boundary.denied_capabilities:
        return False
    if capability not in boundary.allowed_capabilities:
        return False
    if resource is not None and boundary.resource_scopes:
        return any(resource.startswith(scope) for scope in boundary.resource_scopes)
    return True


def enforce_capability(
    boundary: PermissionBoundary,
    capability: Capability,
    *,
    resource: str | None = None,
) -> None:
    """Raise PermissionBoundaryError if the boundary does not permit the capability."""
    if not check_capability(boundary, capability, resource=resource):
        scope_detail = f" on resource '{resource}'" if resource is not None else ""
        raise PermissionBoundaryError(
            f"{boundary.actor_type.value} '{boundary.actor_id}' lacks capability "
            f"'{capability.value}'{scope_detail}"
        )
