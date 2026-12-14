"""Unit tests for PR 21.2 — Permission boundaries."""

from __future__ import annotations

import pytest

from packages.common_models.permission_boundaries import (
    ActorType,
    Capability,
    PermissionBoundary,
    PermissionBoundaryError,
    check_capability,
    default_boundary_for,
    enforce_capability,
)


def test_default_agent_boundary_allows_sandbox_and_denies_host_shell() -> None:
    boundary = default_boundary_for(ActorType.AGENT, "agent-1")
    assert check_capability(boundary, Capability.READ_REPO) is True
    assert check_capability(boundary, Capability.WRITE_REPO) is True
    assert check_capability(boundary, Capability.EXECUTE_SANDBOX) is True
    assert check_capability(boundary, Capability.EXECUTE_HOST_SHELL) is False
    assert check_capability(boundary, Capability.MANAGE_SECRETS) is False
    assert check_capability(boundary, Capability.APPROVE_ACTION) is False


def test_default_worker_user_service_boundaries() -> None:
    worker = default_boundary_for(ActorType.WORKER, "worker-1")
    user = default_boundary_for(ActorType.USER, "user-1")
    service = default_boundary_for(ActorType.SERVICE, "svc-1")

    assert check_capability(worker, Capability.EXECUTE_SANDBOX) is True
    assert check_capability(worker, Capability.DEPLOY_ENV) is False

    assert check_capability(user, Capability.APPROVE_ACTION) is True
    assert check_capability(user, Capability.EXECUTE_HOST_SHELL) is False

    assert check_capability(service, Capability.DISPATCH_WORKER) is True
    assert check_capability(service, Capability.READ_SECRETS) is True
    assert check_capability(service, Capability.WRITE_REPO) is False


def test_explicit_deny_overrides_allow() -> None:
    boundary = PermissionBoundary(
        actor_type=ActorType.AGENT,
        actor_id="agent-restricted",
        allowed_capabilities=frozenset({Capability.READ_REPO, Capability.WRITE_REPO}),
        denied_capabilities=frozenset({Capability.WRITE_REPO}),
    )
    assert check_capability(boundary, Capability.READ_REPO) is True
    assert check_capability(boundary, Capability.WRITE_REPO) is False


def test_resource_scope_enforcement() -> None:
    boundary = default_boundary_for(
        ActorType.AGENT,
        "agent-scoped",
        resource_scopes=("project:alpha/", "project:beta/"),
    )
    assert (
        check_capability(boundary, Capability.READ_REPO, resource="project:alpha/main.py") is True
    )
    assert (
        check_capability(boundary, Capability.READ_REPO, resource="project:gamma/main.py") is False
    )
    assert check_capability(boundary, Capability.READ_REPO) is True


def test_enforce_capability_raises_permission_boundary_error() -> None:
    boundary = default_boundary_for(ActorType.WORKER, "worker-9")
    enforce_capability(boundary, Capability.EXECUTE_SANDBOX)

    with pytest.raises(
        PermissionBoundaryError, match="worker 'worker-9' lacks capability 'host:shell'"
    ):
        enforce_capability(boundary, Capability.EXECUTE_HOST_SHELL)

    with pytest.raises(PermissionBoundaryError, match="on resource 'project:secret/key'"):
        enforce_capability(boundary, Capability.MANAGE_SECRETS, resource="project:secret/key")
