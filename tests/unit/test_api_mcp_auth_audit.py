"""Phase 0 PR C tests: API & MCP authorization audit, anti-escalation, rate & payload limits."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from packages.common_models.rbac import Permission, Role
from packages.envior_mcp.adapter import EnviorMcpAdapter

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "control-plane"))
from app.auth import authorize_project_access  # noqa: E402

from app.main import _RATE_LIMIT_BUCKETS, app  # noqa: E402

client = TestClient(app)


def test_token_mode_blocks_role_header_privilege_escalation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIOR_AUTH_MODE", "token")
    monkeypatch.setenv("ENVIOR_API_TOKEN", "scoped-token")
    monkeypatch.setenv("ENVIOR_API_TOKEN_ROLE", "read_only_viewer")

    # Even if attacker sends X-User-Role: platform_admin, token role cannot be escalated!
    resp = client.post(
        "/api/v1/compositions/intake",
        headers={
            "Authorization": "Bearer scoped-token",
            "X-User-Role": "platform_admin",
        },
        json={"project_name": "demo-app", "prompt": "Build an inventory API"},
    )
    assert resp.status_code == 403


def test_cross_user_and_cross_project_authorization() -> None:
    # Non-member developer cannot access another user's project
    with pytest.raises(HTTPException) as exc_info:
        authorize_project_access(
            Role.DEVELOPER,
            Permission.PROJECT_READ,
            actor_id="user-b",
            project_owner_id="user-a",
            member_ids={"user-c"},
        )
    assert exc_info.value.status_code == 403

    # Project member developer CAN access their own project
    authorize_project_access(
        Role.DEVELOPER,
        Permission.PROJECT_READ,
        actor_id="user-c",
        project_owner_id="user-a",
        member_ids={"user-c"},
    )

    # Platform admin has cross-project access
    authorize_project_access(
        Role.PLATFORM_ADMIN,
        Permission.PROJECT_READ,
        actor_id="admin-1",
        project_owner_id="user-a",
    )


def test_mcp_cannot_bypass_rbac_or_traverse_api_paths() -> None:
    calls: list[tuple[str, str]] = []
    adapter_ro = EnviorMcpAdapter(
        requester=lambda m, p, _b=None: calls.append((m, p)) or {"ok": True},
        caller_role=Role.READ_ONLY_VIEWER,
        is_project_member=True,
    )

    # Read-only viewer can read repositories
    assert adapter_ro.call_tool("repository.list") == {"ok": True}

    # Read-only viewer CANNOT invoke composition.plan or repository.analyze
    with pytest.raises(PermissionError, match="lacks permission"):
        adapter_ro.call_tool("composition.plan", {"project_name": "demo"})
    with pytest.raises(PermissionError, match="lacks permission"):
        adapter_ro.call_tool("repository.analyze", {"repo_id": "repo-1"})

    # Path traversal in repo_id is rejected
    adapter_admin = EnviorMcpAdapter(
        requester=lambda m, p, _b=None: {"method": m, "path": p},
        caller_role=Role.PLATFORM_ADMIN,
    )
    with pytest.raises(ValueError, match="Invalid path segment"):
        adapter_admin.call_tool("software_dna.get", {"repo_id": "../projects"})


def test_payload_limit_and_rate_limit_standardized_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _RATE_LIMIT_BUCKETS.clear()
    monkeypatch.setenv("ENVIOR_MAX_REQUEST_BYTES", "32")
    resp_large = client.post(
        "/api/v1/compositions/intake",
        headers={"X-User-Role": "platform_admin"},
        json={"project_name": "demo-app", "prompt": "x" * 100},
    )
    assert resp_large.status_code == 413
    assert resp_large.json()["error_code"] == "PAYLOAD_TOO_LARGE"

    monkeypatch.delenv("ENVIOR_MAX_REQUEST_BYTES", raising=False)
    monkeypatch.setenv("ENVIOR_RATE_LIMIT_PER_MINUTE", "2")
    _RATE_LIMIT_BUCKETS.clear()
    assert client.get("/health").status_code == 200
    assert client.get("/health").status_code == 200
    resp_429 = client.get("/health")
    assert resp_429.status_code == 429
    assert resp_429.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
    _RATE_LIMIT_BUCKETS.clear()
