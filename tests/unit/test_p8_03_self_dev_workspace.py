"""Unit and API tests for P8-03 Isolated Self-Development Workspaces."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.common_models.self_dev_workspace import (
    L3_VERIFIED_CAPABILITIES,
    ApprovedProposalRef,
    CleanupOutcome,
    ProposalApprovalStatus,
    ResourceNetworkRestrictions,
    WorkspaceCreateRequest,
    WorkspaceIsolationMode,
    WorkspaceStatus,
)
from workers.security.secrets_management import SecretAccessDeniedError, SecretScope
from workers.security.self_dev_workspace import (
    ProtectedBranchError,
    SandboxIsolationError,
    SelfDevWorkspaceManager,
    UnapprovedProposalError,
    WorkspaceIsolationError,
    is_protected_branch,
)

# Ensure apps/control-plane is importable for FastAPI TestClient
_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.self_dev_workspace_routes import reset_workspace_manager  # noqa: E402

from app.main import app  # noqa: E402


def _init_sample_repo(repo_dir: Path) -> Path:
    """Create a real minimal git repository with source code plus unrelated secrets & user data."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / "src").mkdir(parents=True, exist_ok=True)
    (repo_dir / "src" / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (repo_dir / "tests").mkdir(parents=True, exist_ok=True)
    (repo_dir / "tests" / "test_calc.py").write_text(
        "from src.calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    # Unrelated secrets and user data that must be isolated/stripped from self-dev workspaces.
    (repo_dir / ".env").write_text("PROD_DB_PASSWORD=super_secret_prod_pw\n", encoding="utf-8")
    (repo_dir / "workspaces").mkdir(parents=True, exist_ok=True)
    (repo_dir / "workspaces" / "customer_a.txt").write_text("tenant private data", encoding="utf-8")
    (repo_dir / "private.key").write_text("-----BEGIN PRIVATE KEY-----\nABC\n", encoding="utf-8")

    def _git(*args: str) -> None:
        res = subprocess.run(
            ["git", *args],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"git {args} failed: {res.stderr}"

    _git("init", "-b", "main")
    _git("config", "user.email", "envior-test@example.com")
    _git("config", "user.name", "Envior Test")
    _git("add", ".")
    _git("commit", "-m", "initial commit")
    return repo_dir


def _approved_proposal(
    proposal_id: str = "prop-p8-03-001",
    target_paths: list[str] | None = None,
) -> ApprovedProposalRef:
    return ApprovedProposalRef(
        proposal_id=proposal_id,
        approval_status=ProposalApprovalStatus.APPROVED,
        approved_by="maintainer@envior.dev",
        approved_at=datetime.now(UTC),
        target_paths=target_paths if target_paths is not None else ["src", "tests"],
        summary="Improve calc module safely in isolated workspace",
    )


def test_l3_verified_capabilities_reused() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap in expected:
        assert L3_VERIFIED_CAPABILITIES[cap]["maturity"] == "L3"


@pytest.mark.parametrize(
    "branch",
    ["main", "master", "production", "prod", "release/1.2.0", "hotfix/urgent", "refs/heads/main"],
)
def test_protected_production_branches_blocked(tmp_path: Path, branch: str) -> None:
    assert is_protected_branch(branch)
    repo = _init_sample_repo(tmp_path / "repo")
    manager = SelfDevWorkspaceManager(base_dir=tmp_path / "sdw")
    req = WorkspaceCreateRequest(
        proposal=_approved_proposal(),
        source_repo_path=str(repo),
        target_branch=branch,
    )
    with pytest.raises(ProtectedBranchError):
        manager.provision_workspace(req)


def test_unapproved_proposal_rejected(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path / "repo")
    manager = SelfDevWorkspaceManager(base_dir=tmp_path / "sdw")

    pending = ApprovedProposalRef(
        proposal_id="prop-pending",
        approval_status=ProposalApprovalStatus.PENDING,
        approved_by="maintainer@envior.dev",
    )
    with pytest.raises(UnapprovedProposalError):
        manager.provision_workspace(
            WorkspaceCreateRequest(
                proposal=pending,
                source_repo_path=str(repo),
                target_branch="self-dev/prop-pending",
            )
        )

    missing_approver = ApprovedProposalRef(
        proposal_id="prop-no-approver",
        approval_status=ProposalApprovalStatus.APPROVED,
        approved_by="",
    )
    with pytest.raises(UnapprovedProposalError):
        manager.provision_workspace(
            WorkspaceCreateRequest(
                proposal=missing_approver,
                source_repo_path=str(repo),
                target_branch="self-dev/prop-no-approver",
            )
        )


@pytest.mark.parametrize(
    "mode",
    [WorkspaceIsolationMode.EPHEMERAL_CLONE, WorkspaceIsolationMode.GIT_WORKTREE],
)
def test_isolated_provisioning_strips_secrets_and_user_data(
    tmp_path: Path,
    mode: WorkspaceIsolationMode,
) -> None:
    repo = _init_sample_repo(tmp_path / "repo")
    manager = SelfDevWorkspaceManager(base_dir=tmp_path / "sdw")
    record = manager.provision_workspace(
        WorkspaceCreateRequest(
            proposal=_approved_proposal(),
            source_repo_path=str(repo),
            target_branch=f"self-dev/{mode.value}-1",
            isolation_mode=mode,
        )
    )
    ws_path = Path(record.workspace_path)
    assert ws_path.exists()
    assert (ws_path / "src" / "calc.py").exists()
    # Unrelated secrets and user data must not exist in isolated workspace.
    assert not (ws_path / ".env").exists()
    assert not (ws_path / "workspaces").exists()
    assert not (ws_path / "private.key").exists()
    # Cleanup works cleanly for both ephemeral clone and git worktree.
    cleanup = manager.cleanup_workspace(record.workspace_id, trigger=CleanupOutcome.SUCCESS)
    assert cleanup.workspace_dir_removed is True
    assert not ws_path.exists()
    if mode == WorkspaceIsolationMode.GIT_WORKTREE:
        assert cleanup.worktree_pruned is True


def test_every_change_maps_to_approved_proposal_and_respects_path_isolation(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path / "repo")
    manager = SelfDevWorkspaceManager(base_dir=tmp_path / "sdw")
    record = manager.provision_workspace(
        WorkspaceCreateRequest(
            proposal=_approved_proposal(proposal_id="prop-42", target_paths=["src"]),
            source_repo_path=str(repo),
            target_branch="self-dev/prop-42",
        )
    )

    # Mismatched proposal_id must be rejected.
    with pytest.raises(UnapprovedProposalError):
        manager.apply_change(
            record.workspace_id,
            file_path="src/calc.py",
            content="def add(a, b): return a + b\n",
            proposal_id="prop-other",
        )

    # Path traversal, secrets, and paths outside proposal.target_paths must be rejected.
    for forbidden in ("../escape.py", ".env", "workspaces/leak.txt", "tests/outside.py"):
        with pytest.raises(WorkspaceIsolationError):
            manager.apply_change(
                record.workspace_id,
                file_path=forbidden,
                content="bad",
                proposal_id="prop-42",
            )

    # Authorized proposal-mapped edit succeeds.
    change = manager.apply_change(
        record.workspace_id,
        file_path="src/calc.py",
        content="def add(a: int, b: int) -> int:\n    return a + b\n\ndef mul(a: int, b: int) -> int:\n    return a * b\n",
        proposal_id="prop-42",
    )
    assert change.proposal_id == "prop-42"
    assert change.change_type == "modified"
    assert change.sha256_before != change.sha256_after
    manager.cleanup_workspace(record.workspace_id, trigger=CleanupOutcome.SUCCESS)


def test_scoped_credentials_sandboxed_tests_and_redaction(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path / "repo")
    manager = SelfDevWorkspaceManager(base_dir=tmp_path / "sdw")
    secret_val = "sk-testsecretvalue1234567890"
    manager.register_scoped_secret(
        "SELF_DEV_TOKEN",
        secret_val,
        allowed_scopes=frozenset({SecretScope.EXECUTION}),
    )

    # Requesting an unknown secret fails closed.
    with pytest.raises(SecretAccessDeniedError):
        manager.provision_workspace(
            WorkspaceCreateRequest(
                proposal=_approved_proposal(),
                source_repo_path=str(repo),
                target_branch="self-dev/bad-secret",
                scoped_secret_names=["UNKNOWN_SECRET"],
            )
        )

    record = manager.provision_workspace(
        WorkspaceCreateRequest(
            proposal=_approved_proposal(),
            source_repo_path=str(repo),
            target_branch="self-dev/scoped-cred",
            scoped_secret_names=["SELF_DEV_TOKEN"],
            restrictions=ResourceNetworkRestrictions(allow_network=False, timeout_seconds=30),
        )
    )
    # Lease metadata never exposes raw secret value.
    assert secret_val not in record.model_dump_json()

    # Shell bypass command is blocked by ExecutionSandbox authorization.
    with pytest.raises(SandboxIsolationError):
        manager.run_sandboxed_tests(record.workspace_id, ["bash", "-c", "echo hi"])

    # Sandboxed Python test receives scoped secret in env, and output is redacted.
    run = manager.run_sandboxed_tests(
        record.workspace_id,
        [
            sys.executable,
            "-c",
            "import os; from src.calc import add; assert add(2, 3) == 5; print('TOK=' + os.environ.get('SELF_DEV_TOKEN', ''))",
        ],
    )
    assert run.passed is True
    assert run.network_allowed is False
    assert secret_val not in run.stdout
    assert "[REDACTED]" in run.stdout

    # Capture diff & reproducibility manifest.
    manager.apply_change(
        record.workspace_id,
        file_path="src/calc.py",
        content="def add(a: int, b: int) -> int:\n    return a + b\n# safe edit\n",
        proposal_id=record.proposal.proposal_id,
    )
    diff = manager.capture_diff_and_artifacts(record.workspace_id)
    assert "src/calc.py" in diff.changed_files
    assert "+# safe edit" in diff.unified_diff
    assert diff.artifact_path is not None and Path(diff.artifact_path).exists()
    assert record.reproducibility_manifest is not None
    assert record.reproducibility_manifest.diff_sha256 == diff.diff_sha256

    manager.cleanup_workspace(record.workspace_id, trigger=CleanupOutcome.SUCCESS)


def test_cleanup_occurs_after_success_failure_and_cancellation(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path / "repo")
    manager = SelfDevWorkspaceManager(base_dir=tmp_path / "sdw")

    # 1. Success
    with manager.isolated_session(
        WorkspaceCreateRequest(
            proposal=_approved_proposal("prop-ok"),
            source_repo_path=str(repo),
            target_branch="self-dev/ok",
        )
    ) as ws_ok:
        ok_id = ws_ok.workspace_id
        ok_path = Path(ws_ok.workspace_path)
        manager.apply_change(
            ok_id, file_path="src/calc.py", content="# ok\n", proposal_id="prop-ok"
        )

    rec_ok = manager.get_workspace(ok_id)
    assert rec_ok is not None
    assert rec_ok.status == WorkspaceStatus.CLEANED_UP
    assert rec_ok.cleanup_record is not None
    assert rec_ok.cleanup_record.trigger == CleanupOutcome.SUCCESS
    assert rec_ok.cleanup_record.credentials_revoked is True
    assert rec_ok.cleanup_record.artifacts_preserved is True
    assert not ok_path.exists()

    # 2. Failure
    fail_id = ""
    fail_path = tmp_path / "unset"
    with (
        pytest.raises(RuntimeError, match="boom"),
        manager.isolated_session(
            WorkspaceCreateRequest(
                proposal=_approved_proposal("prop-fail"),
                source_repo_path=str(repo),
                target_branch="self-dev/fail",
            )
        ) as ws_fail,
    ):
        fail_id = ws_fail.workspace_id
        fail_path = Path(ws_fail.workspace_path)
        raise RuntimeError("boom")

    rec_fail = manager.get_workspace(fail_id)
    assert rec_fail is not None
    assert rec_fail.cleanup_record is not None
    assert rec_fail.cleanup_record.trigger == CleanupOutcome.FAILURE
    assert rec_fail.cleanup_record.credentials_revoked is True
    assert not fail_path.exists()

    # 3. Cancellation
    cancel_id = ""
    cancel_path = tmp_path / "unset"
    with (
        pytest.raises(asyncio.CancelledError),
        manager.isolated_session(
            WorkspaceCreateRequest(
                proposal=_approved_proposal("prop-cancel"),
                source_repo_path=str(repo),
                target_branch="self-dev/cancel",
            )
        ) as ws_cancel,
    ):
        cancel_id = ws_cancel.workspace_id
        cancel_path = Path(ws_cancel.workspace_path)
        raise asyncio.CancelledError()

    rec_cancel = manager.get_workspace(cancel_id)
    assert rec_cancel is not None
    assert rec_cancel.cleanup_record is not None
    assert rec_cancel.cleanup_record.trigger == CleanupOutcome.CANCELLATION
    assert rec_cancel.cleanup_record.credentials_revoked is True
    assert not cancel_path.exists()


def test_control_plane_api_end_to_end(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path / "repo")
    reset_workspace_manager(base_dir=tmp_path / "api_sdw")
    client = TestClient(app)

    # Capabilities and protected branches endpoints.
    caps_resp = client.get("/api/v1/self-improvement/workspaces/capabilities/l3")
    assert caps_resp.status_code == 200
    assert "instructor-container-blueprint" in caps_resp.json()

    branches_resp = client.get("/api/v1/self-improvement/workspaces/protected-branches")
    assert branches_resp.status_code == 200
    assert "main" in branches_resp.json()

    # Protected branch blocked via API (403).
    blocked_resp = client.post(
        "/api/v1/self-improvement/workspaces",
        json={
            "proposal": {
                "proposal_id": "prop-api-1",
                "approval_status": "approved",
                "approved_by": "reviewer@envior.dev",
                "target_paths": ["src"],
            },
            "source_repo_path": str(repo),
            "target_branch": "main",
        },
    )
    assert blocked_resp.status_code == 403

    # Provision isolated workspace via API (201).
    create_resp = client.post(
        "/api/v1/self-improvement/workspaces",
        json={
            "proposal": {
                "proposal_id": "prop-api-1",
                "approval_status": "approved",
                "approved_by": "reviewer@envior.dev",
                "target_paths": ["src"],
            },
            "source_repo_path": str(repo),
            "target_branch": "self-dev/prop-api-1",
            "reproducibility_seed": "seed-123",
        },
    )
    assert create_resp.status_code == 201
    ws_id = create_resp.json()["workspace_id"]

    # Apply proposal-mapped change via API.
    edit_resp = client.post(
        f"/api/v1/self-improvement/workspaces/{ws_id}/changes",
        json={
            "proposal_id": "prop-api-1",
            "file_path": "src/calc.py",
            "content": "def add(a: int, b: int) -> int:\n    return a + b\n# api-edit\n",
        },
    )
    assert edit_resp.status_code == 201

    # Run sandboxed test via API.
    test_resp = client.post(
        f"/api/v1/self-improvement/workspaces/{ws_id}/tests",
        json={"command": [sys.executable, "-c", "from src.calc import add; assert add(1, 2) == 3"]},
    )
    assert test_resp.status_code == 200
    assert test_resp.json()["passed"] is True

    # Capture diff artifact via API.
    diff_resp = client.post(f"/api/v1/self-improvement/workspaces/{ws_id}/artifacts/diff")
    assert diff_resp.status_code == 200
    assert "+# api-edit" in diff_resp.json()["unified_diff"]

    # Cleanup via API.
    cleanup_resp = client.post(
        f"/api/v1/self-improvement/workspaces/{ws_id}/cleanup",
        json={"trigger": "success"},
    )
    assert cleanup_resp.status_code == 200
    assert cleanup_resp.json()["workspace_dir_removed"] is True
    assert cleanup_resp.json()["artifacts_preserved"] is True

    # Verify workspace record reflects CLEANED_UP state.
    get_resp = client.get(f"/api/v1/self-improvement/workspaces/{ws_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["status"] == "cleaned_up"
