"""Unit tests for PR 21.1 — Role- and resource-aware identity and access."""

from __future__ import annotations

import pytest

from packages.common_models.identity_access import (
    ActorType,
    AuthorizationError,
    Identity,
    Resource,
    ResourceType,
    authorize,
    require_authorization,
)
from packages.common_models.rbac import Permission, Role


def test_platform_admin_allowed_across_projects() -> None:
    identity = Identity(
        actor_id="admin-1",
        actor_type=ActorType.USER,
        roles=frozenset({Role.PLATFORM_ADMIN}),
    )
    resource = Resource(
        resource_type=ResourceType.ENVIRONMENT,
        resource_id="env-123",
        project_id="proj-999",
    )
    decision = authorize(identity, Permission.ENV_DEPLOY, resource)
    assert decision.allowed is True
    assert decision.matched_role == Role.PLATFORM_ADMIN


def test_developer_allowed_in_member_project_and_denied_outside() -> None:
    identity = Identity(
        actor_id="dev-1",
        actor_type=ActorType.USER,
        roles=frozenset({Role.DEVELOPER}),
        project_memberships=frozenset({"proj-1"}),
    )
    member_resource = Resource(
        resource_type=ResourceType.ENVIRONMENT,
        resource_id="env-1",
        project_id="proj-1",
    )
    other_resource = Resource(
        resource_type=ResourceType.ENVIRONMENT,
        resource_id="env-2",
        project_id="proj-2",
    )

    assert authorize(identity, Permission.ENV_DEPLOY, member_resource).allowed is True
    denied = authorize(identity, Permission.ENV_DEPLOY, other_resource)
    assert denied.allowed is False
    assert "not a member" in denied.reason


def test_viewer_denied_deploy_even_in_member_project() -> None:
    identity = Identity(
        actor_id="viewer-1",
        actor_type=ActorType.AGENT,
        roles=frozenset({Role.READ_ONLY_VIEWER}),
        project_memberships=frozenset({"proj-1"}),
    )
    resource = Resource(
        resource_type=ResourceType.ENVIRONMENT,
        resource_id="env-1",
        project_id="proj-1",
    )
    assert authorize(identity, Permission.PROJECT_READ, resource).allowed is True
    denied = authorize(identity, Permission.ENV_DEPLOY, resource)
    assert denied.allowed is False
    assert "lacks permission" in denied.reason


def test_owner_scoped_resource_access() -> None:
    owner = Identity(
        actor_id="worker-1",
        actor_type=ActorType.WORKER,
        roles=frozenset({Role.DEVELOPER}),
    )
    other = Identity(
        actor_id="worker-2",
        actor_type=ActorType.WORKER,
        roles=frozenset({Role.DEVELOPER}),
    )
    resource = Resource(
        resource_type=ResourceType.JOB,
        resource_id="job-42",
        owner_id="worker-1",
    )

    assert authorize(owner, Permission.ENV_CREATE, resource).allowed is True
    assert authorize(other, Permission.ENV_CREATE, resource).allowed is False


def test_no_roles_denied_and_require_authorization_raises() -> None:
    identity = Identity(actor_id="svc-1", actor_type=ActorType.SERVICE)
    resource = Resource(
        resource_type=ResourceType.PROJECT,
        resource_id="proj-1",
        project_id="proj-1",
    )
    with pytest.raises(AuthorizationError):
        require_authorization(identity, Permission.PROJECT_READ, resource)


def test_project_admin_can_create_project_without_existing_project_scope() -> None:
    identity = Identity(
        actor_id="padmin-1",
        actor_type=ActorType.USER,
        roles=frozenset({Role.PROJECT_ADMIN}),
    )
    decision = require_authorization(identity, Permission.PROJECT_CREATE)
    assert decision.allowed is True
    assert decision.matched_role == Role.PROJECT_ADMIN
