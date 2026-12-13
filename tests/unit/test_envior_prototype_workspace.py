"""Unit tests for PR 9.4 — Isolated prototype workspace."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.envior_integration import (
    DataClassification,
    ExecutionQuota,
    NetworkPolicy,
    PrototypeWorkspaceManager,
    SecretStripper,
    WorkspaceError,
    WorkspaceInput,
)


def test_create_workspace_with_synthetic_and_public_inputs(tmp_path: Path) -> None:
    manager = PrototypeWorkspaceManager(base_dir=tmp_path)
    ws = manager.create_workspace(
        workspace_id="proto-9-4",
        inputs=[
            WorkspaceInput(
                name="data/sample.json",
                content='{"ok": true}',
                classification=DataClassification.PUBLIC,
            ),
            WorkspaceInput(
                name="README.md",
                content="# Public",
                classification=DataClassification.PUBLIC,
            ),
        ],
    )
    assert ws.root_path.exists()
    assert (ws.root_path / "data" / "sample.json").read_text(encoding="utf-8") == '{"ok": true}'
    assert (ws.root_path / "README.md").read_text(encoding="utf-8") == "# Public"
    assert manager.cleanup_workspace(ws) is True
    assert not ws.root_path.exists()
    assert ws.cleaned_up is True
    # Idempotent cleanup
    assert manager.cleanup_workspace(ws) is True


def test_rejects_disallowed_classification_and_path_traversal(tmp_path: Path) -> None:
    manager = PrototypeWorkspaceManager(base_dir=tmp_path)
    with pytest.raises(WorkspaceError, match="disallowed classification"):
        manager.create_workspace(
            workspace_id="proto-bad-class",
            inputs=[
                WorkspaceInput(
                    name="secret.txt",
                    content="internal",
                    classification=DataClassification.CONFIDENTIAL,
                )
            ],
        )

    with pytest.raises(WorkspaceError, match="Invalid workspace_id"):
        manager.create_workspace(workspace_id="../escape")

    with pytest.raises(WorkspaceError, match="Path traversal"):
        manager.create_workspace(
            workspace_id="proto-traversal",
            inputs=[WorkspaceInput(name="../outside.txt", content="nope")],
        )


def test_enforces_execution_quotas(tmp_path: Path) -> None:
    manager = PrototypeWorkspaceManager(base_dir=tmp_path)
    with pytest.raises(WorkspaceError, match="must be positive"):
        ExecutionQuota(max_cpu_seconds=0)

    quota = ExecutionQuota(max_files=1, max_disk_mb=1)
    with pytest.raises(WorkspaceError, match="exceeds quota max_files"):
        manager.create_workspace(
            workspace_id="proto-quota-files",
            inputs=[
                WorkspaceInput(name="a.txt", content="1"),
                WorkspaceInput(name="b.txt", content="2"),
            ],
            quota=quota,
        )

    with pytest.raises(WorkspaceError, match="exceeds quota"):
        manager.create_workspace(
            workspace_id="proto-quota-disk",
            inputs=[WorkspaceInput(name="big.txt", content="x" * (1024 * 1024 + 1))],
            quota=quota,
        )


def test_secret_stripping_env_and_text(tmp_path: Path) -> None:
    stripped_env = SecretStripper.strip_env(
        {
            "OPENAI_API_KEY": "sk-1234567890abcdef1234",
            "DB_PASSWORD": "hunter2",
            "APP_ENV": "sandbox",
        }
    )
    assert stripped_env == {"APP_ENV": "sandbox"}

    manager = PrototypeWorkspaceManager(base_dir=tmp_path)
    ws = manager.create_workspace(
        workspace_id="proto-secrets",
        inputs=[
            WorkspaceInput(
                name="config.txt",
                content="token=ghp_1234567890abcdefghij1234",
            )
        ],
        env={"STRIPE_SECRET": "sk_test_123", "MODE": "test"},
    )
    try:
        assert ws.env == {"MODE": "test"}
        content = (ws.root_path / "config.txt").read_text(encoding="utf-8")
        assert "ghp_" not in content
        assert "[REDACTED_SECRET]" in content
    finally:
        manager.cleanup_workspace(ws)


def test_network_policy_enforcement(tmp_path: Path) -> None:
    manager = PrototypeWorkspaceManager(base_dir=tmp_path)
    ws_deny = manager.create_workspace(
        workspace_id="proto-net-deny",
        network_policy=NetworkPolicy.DENY_ALL,
    )
    ws_local = manager.create_workspace(
        workspace_id="proto-net-local",
        network_policy=NetworkPolicy.SYNTHETIC_LOCAL_ONLY,
    )
    ws_allow = manager.create_workspace(
        workspace_id="proto-net-allow",
        network_policy=NetworkPolicy.ALLOWLIST_ONLY,
        allowed_hosts=("pypi.org",),
    )
    try:
        assert manager.check_network_access(ws_deny, "localhost") is False
        assert manager.check_network_access(ws_local, "localhost") is True
        assert manager.check_network_access(ws_local, "example.com") is False
        assert manager.check_network_access(ws_allow, "pypi.org") is True
        assert manager.check_network_access(ws_allow, "evil.com") is False
    finally:
        manager.cleanup_workspace(ws_deny)
        manager.cleanup_workspace(ws_local)
        manager.cleanup_workspace(ws_allow)
