"""P8-03 — Isolated self-development workspaces manager.

Lets ENVIOR safely modify and verify its own code in isolated git worktrees
or ephemeral clones while enforcing:
1. Protected production branch guards (main, master, production, release/*, hotfix/*).
2. Approved proposal enforcement (every change maps to an approved proposal).
3. Isolation from unrelated secrets and user data (.env*, workspaces/, *.key, *.pem).
4. Scoped credential leasing via ``workers.security.secrets_management.SecretVault``.
5. Sandboxed tests with network/resource restrictions via ``workers.testing.sandbox``
   and ``workers.security.execution_sandbox``.
6. Artifact and unified diff capture plus deterministic reproducibility manifests.
7. Guaranteed cleanup on success, failure, or cancellation.
"""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.common_models.self_dev_workspace import (
    DEFAULT_EXCLUDED_DATA_PATTERNS,
    PROTECTED_BRANCH_PATTERNS,
    ApprovedProposalRef,
    CleanupOutcome,
    CleanupRecord,
    DiffCaptureArtifact,
    ProposalApprovalStatus,
    ReproducibilityManifest,
    ResourceNetworkRestrictions,
    SandboxedTestRun,
    ScopedCredentialLease,
    SelfDevWorkspaceRecord,
    WorkspaceChangeRecord,
    WorkspaceCreateRequest,
    WorkspaceIsolationMode,
    WorkspaceStatus,
)
from workers.security.execution_sandbox import authorize_execution
from workers.security.secrets_management import (
    SecretAccessDeniedError,
    SecretScope,
    SecretVault,
)
from workers.testing.sandbox import (
    SandboxIsolationError,
    SandboxPolicy,
    _validate_no_symlink_escape,
    build_sanitized_env,
)


class ProtectedBranchError(PermissionError):
    """Raised when self-modification targets a protected production branch."""


class UnapprovedProposalError(PermissionError):
    """Raised when a workspace or edit is not backed by an approved proposal."""


class WorkspaceIsolationError(PermissionError):
    """Raised when a workspace violates path, secret, or user-data isolation."""


def _force_remove_readonly(func: Callable[..., Any], path: str, _exc_info: Any) -> None:
    """Windows-safe rmtree error handler for read-only .git object files."""
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except OSError:
        pass


def _safe_rmtree(path: Path) -> bool:
    """Remove a directory tree safely across Windows and POSIX."""
    if not path.exists():
        return True
    shutil.rmtree(path, onerror=_force_remove_readonly)
    return not path.exists()


def _normalize_branch_name(branch: str) -> str:
    cleaned = branch.strip()
    for prefix in ("refs/heads/", "refs/remotes/origin/", "origin/"):
        if cleaned.lower().startswith(prefix):
            cleaned = cleaned[len(prefix) :]
    return cleaned


def is_protected_branch(branch: str) -> bool:
    """Return True if *branch* matches any protected production branch pattern."""
    normalized = _normalize_branch_name(branch).lower()
    if not normalized:
        return True
    for pattern in PROTECTED_BRANCH_PATTERNS:
        if fnmatch.fnmatch(normalized, pattern.lower()):
            return True
    return False


def validate_approved_proposal(proposal: ApprovedProposalRef) -> None:
    """Enforce that the proposal is explicitly approved before self-modification."""
    if proposal.approval_status != ProposalApprovalStatus.APPROVED:
        raise UnapprovedProposalError(
            f"Proposal '{proposal.proposal_id}' has status '{proposal.approval_status.value}'; "
            "only approved proposals may provision or modify self-dev workspaces."
        )
    if not proposal.approved_by or not proposal.approved_by.strip():
        raise UnapprovedProposalError(
            f"Proposal '{proposal.proposal_id}' is missing an approver identity ('approved_by')."
        )


def _matches_excluded_data(rel_path: str) -> bool:
    """Return True if *rel_path* targets unrelated secrets or user data."""
    normalized = rel_path.replace("\\", "/").lstrip("/")
    parts = [p for p in normalized.split("/") if p]
    for pattern in DEFAULT_EXCLUDED_DATA_PATTERNS:
        pat_lower = pattern.lower()
        if fnmatch.fnmatch(normalized.lower(), pat_lower):
            return True
        if any(fnmatch.fnmatch(part.lower(), pat_lower) for part in parts):
            return True
    return False


def validate_workspace_path_isolation(
    workspace_root: Path,
    rel_path: str,
    allowed_target_paths: list[str],
) -> Path:
    """Validate that *rel_path* stays inside *workspace_root*, avoids secrets/user data,
    and falls within the approved proposal's authorized target paths.
    """
    cleaned = rel_path.replace("\\", "/").strip()
    if not cleaned or cleaned.startswith("/") or ":" in cleaned.split("/")[0]:
        raise WorkspaceIsolationError(
            f"Absolute or invalid workspace path '{rel_path}' is not permitted."
        )
    rel_obj = Path(cleaned)
    if ".." in rel_obj.parts or ".git" in rel_obj.parts:
        raise WorkspaceIsolationError(
            f"Path traversal or .git modification in '{rel_path}' is blocked."
        )
    if _matches_excluded_data(cleaned):
        raise WorkspaceIsolationError(
            f"Path '{rel_path}' targets excluded secret or unrelated user-data scope."
        )

    resolved_root = workspace_root.resolve()
    candidate = (resolved_root / rel_obj).resolve()
    try:
        candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise WorkspaceIsolationError(
            f"Resolved path '{candidate}' escapes workspace root '{resolved_root}'."
        ) from exc

    if allowed_target_paths:
        normalized_allowed = [
            p.replace("\\", "/").strip().strip("/") for p in allowed_target_paths if p.strip()
        ]
        if normalized_allowed and not any(
            cleaned == prefix or cleaned.startswith(f"{prefix}/")
            for prefix in normalized_allowed
        ):
            raise WorkspaceIsolationError(
                f"Path '{rel_path}' is outside the approved proposal's target_paths "
                f"{normalized_allowed}."
            )
    return candidate


def _run_git(args: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _compute_reproducibility_hash(
    *,
    proposal_id: str,
    isolation_mode: WorkspaceIsolationMode,
    source_commit: str,
    branch_name: str,
    restrictions: ResourceNetworkRestrictions,
    diff_sha256: str | None,
    reproducibility_seed: str | None,
) -> str:
    payload = {
        "proposal_id": proposal_id,
        "isolation_mode": isolation_mode.value,
        "source_commit": source_commit,
        "branch_name": branch_name,
        "restrictions": restrictions.model_dump(mode="json"),
        "diff_sha256": diff_sha256,
        "reproducibility_seed": reproducibility_seed,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class SelfDevWorkspaceManager:
    """Manages isolated self-development workspaces with fail-closed security controls."""

    def __init__(
        self,
        *,
        base_dir: Path | None = None,
        secret_vault: SecretVault | None = None,
    ) -> None:
        self._owns_base_dir = base_dir is None
        self.base_dir = (
            Path(tempfile.mkdtemp(prefix="envior_self_dev_"))
            if base_dir is None
            else Path(base_dir)
        )
        self.workspaces_dir = self.base_dir / "workspaces"
        self.artifacts_dir = self.base_dir / "artifacts"
        self.workspaces_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self.secret_vault = secret_vault if secret_vault is not None else SecretVault()
        self._records: dict[str, SelfDevWorkspaceRecord] = {}
        self._seeds: dict[str, str | None] = {}

    def register_scoped_secret(
        self,
        name: str,
        value: str,
        *,
        allowed_scopes: frozenset[SecretScope] | None = None,
    ) -> None:
        """Register a secret in the manager's SecretVault for scoped execution leasing."""
        self.secret_vault.register_secret(name, value, allowed_scopes=allowed_scopes)

    def _issue_credential_lease(
        self,
        *,
        actor: str,
        secret_names: list[str],
    ) -> ScopedCredentialLease:
        if secret_names:
            # Fail-closed validation: verify every requested secret exists and is EXECUTION-scoped.
            self.secret_vault.inject_into_env(
                secret_names,
                base_env={},
                actor_authorized=True,
            )
        return ScopedCredentialLease(
            lease_id=f"lease-{uuid.uuid4().hex[:12]}",
            actor=actor,
            secret_names=list(secret_names),
            allowed_scopes=[SecretScope.EXECUTION.value],
        )

    def _strip_excluded_data(self, workspace_path: Path) -> None:
        """Remove unrelated secrets and user-data directories/files from an isolated workspace."""
        for root, dirs, files in os.walk(workspace_path, topdown=True):
            root_path = Path(root)
            rel_root = root_path.relative_to(workspace_path)
            if ".git" in dirs:
                dirs.remove(".git")
            for d_name in list(dirs):
                rel_d = (rel_root / d_name).as_posix()
                if _matches_excluded_data(rel_d):
                    _safe_rmtree(root_path / d_name)
                    dirs.remove(d_name)
            for f_name in files:
                rel_f = (rel_root / f_name).as_posix()
                if _matches_excluded_data(rel_f):
                    with suppress(OSError):
                        (root_path / f_name).unlink()

    def _provision_ephemeral_clone(
        self,
        source_repo: Path,
        workspace_path: Path,
        target_branch: str,
    ) -> str:
        clone_proc = _run_git(
            ["clone", "--no-hardlinks", str(source_repo), str(workspace_path)],
            cwd=source_repo,
        )
        if clone_proc.returncode != 0:
            raise WorkspaceIsolationError(
                f"Failed to create ephemeral clone from '{source_repo}': {clone_proc.stderr.strip()}"
            )
        checkout_proc = _run_git(["checkout", "-b", target_branch], cwd=workspace_path)
        if checkout_proc.returncode != 0:
            _safe_rmtree(workspace_path)
            raise WorkspaceIsolationError(
                f"Failed to create isolated branch '{target_branch}': {checkout_proc.stderr.strip()}"
            )
        # Detach origin remote so self-dev workspace cannot push directly to upstream.
        _run_git(["remote", "remove", "origin"], cwd=workspace_path)
        self._strip_excluded_data(workspace_path)
        rev_proc = _run_git(["rev-parse", "HEAD"], cwd=workspace_path)
        return rev_proc.stdout.strip() or "unknown"

    def _provision_git_worktree(
        self,
        source_repo: Path,
        workspace_path: Path,
        target_branch: str,
    ) -> str:
        wt_proc = _run_git(
            ["worktree", "add", "-b", target_branch, str(workspace_path), "HEAD"],
            cwd=source_repo,
        )
        if wt_proc.returncode != 0:
            raise WorkspaceIsolationError(
                f"Failed to create isolated git worktree '{target_branch}': {wt_proc.stderr.strip()}"
            )
        self._strip_excluded_data(workspace_path)
        rev_proc = _run_git(["rev-parse", "HEAD"], cwd=workspace_path)
        return rev_proc.stdout.strip() or "unknown"

    def provision_workspace(
        self,
        request: WorkspaceCreateRequest,
    ) -> SelfDevWorkspaceRecord:
        """Provision a new isolated self-development workspace for an approved proposal."""
        validate_approved_proposal(request.proposal)

        if is_protected_branch(request.target_branch):
            raise ProtectedBranchError(
                f"Target branch '{request.target_branch}' is a protected production branch; "
                "self-modification cannot write directly to protected branches."
            )

        source_repo = Path(request.source_repo_path).resolve()
        if not source_repo.exists() or not (source_repo / ".git").exists():
            raise WorkspaceIsolationError(
                f"Source repository '{source_repo}' does not exist or is not a git repository."
            )

        lease = self._issue_credential_lease(
            actor=request.actor,
            secret_names=request.scoped_secret_names,
        )

        workspace_id = f"sdw-{uuid.uuid4().hex[:12]}"
        workspace_path = (self.workspaces_dir / workspace_id).resolve()

        if request.isolation_mode == WorkspaceIsolationMode.GIT_WORKTREE:
            base_commit = self._provision_git_worktree(
                source_repo, workspace_path, request.target_branch
            )
        else:
            base_commit = self._provision_ephemeral_clone(
                source_repo, workspace_path, request.target_branch
            )

        repro_hash = _compute_reproducibility_hash(
            proposal_id=request.proposal.proposal_id,
            isolation_mode=request.isolation_mode,
            source_commit=base_commit,
            branch_name=request.target_branch,
            restrictions=request.restrictions,
            diff_sha256=None,
            reproducibility_seed=request.reproducibility_seed,
        )
        manifest = ReproducibilityManifest(
            workspace_id=workspace_id,
            proposal_id=request.proposal.proposal_id,
            isolation_mode=request.isolation_mode,
            source_commit=base_commit,
            branch_name=request.target_branch,
            python_version=sys.version.split()[0],
            restrictions=request.restrictions,
            diff_sha256=None,
            reproducibility_seed=request.reproducibility_seed,
            reproducibility_hash=repro_hash,
        )

        record = SelfDevWorkspaceRecord(
            workspace_id=workspace_id,
            proposal=request.proposal,
            isolation_mode=request.isolation_mode,
            source_repo_path=str(source_repo),
            workspace_path=str(workspace_path),
            branch_name=request.target_branch,
            base_commit=base_commit,
            status=WorkspaceStatus.READY,
            credential_lease=lease,
            restrictions=request.restrictions,
            reproducibility_manifest=manifest,
        )
        self._records[workspace_id] = record
        self._seeds[workspace_id] = request.reproducibility_seed
        return record

    def get_workspace(self, workspace_id: str) -> SelfDevWorkspaceRecord | None:
        return self._records.get(workspace_id)

    def list_workspaces(self) -> list[SelfDevWorkspaceRecord]:
        return list(self._records.values())

    def _require_active_workspace(self, workspace_id: str) -> SelfDevWorkspaceRecord:
        record = self._records.get(workspace_id)
        if record is None:
            raise KeyError(f"Workspace '{workspace_id}' not found.")
        if record.status in {WorkspaceStatus.CLEANED_UP, WorkspaceStatus.CANCELLED}:
            raise WorkspaceIsolationError(
                f"Workspace '{workspace_id}' is no longer active (status={record.status.value})."
            )
        return record

    def apply_change(
        self,
        workspace_id: str,
        *,
        file_path: str,
        content: str,
        proposal_id: str,
    ) -> WorkspaceChangeRecord:
        """Apply a file change inside an isolated workspace, enforcing proposal linkage."""
        record = self._require_active_workspace(workspace_id)
        if proposal_id != record.proposal.proposal_id:
            raise UnapprovedProposalError(
                f"Change proposal_id '{proposal_id}' does not match workspace's approved "
                f"proposal '{record.proposal.proposal_id}'."
            )

        workspace_root = Path(record.workspace_path)
        target = validate_workspace_path_isolation(
            workspace_root,
            file_path,
            record.proposal.target_paths,
        )
        existed = target.exists()
        sha_before = _sha256_bytes(target.read_bytes()) if existed else None
        target.parent.mkdir(parents=True, exist_ok=True)
        encoded = content.encode("utf-8")
        target.write_bytes(encoded)
        sha_after = _sha256_bytes(encoded)

        change = WorkspaceChangeRecord(
            file_path=file_path.replace("\\", "/"),
            proposal_id=proposal_id,
            change_type="modified" if existed else "added",
            sha256_before=sha_before,
            sha256_after=sha_after,
        )
        record.changes.append(change)
        record.updated_at = datetime.now(UTC)
        return change

    def run_sandboxed_tests(
        self,
        workspace_id: str,
        command: list[str],
    ) -> SandboxedTestRun:
        """Execute tests in a fail-closed restricted sandbox with scoped credentials."""
        record = self._require_active_workspace(workspace_id)
        if record.credential_lease.revoked:
            raise SecretAccessDeniedError(
                f"Credential lease '{record.credential_lease.lease_id}' has been revoked."
            )

        workspace_root = Path(record.workspace_path)
        policy = SandboxPolicy(
            timeout_seconds=record.restrictions.timeout_seconds,
            max_memory_mb=record.restrictions.max_memory_mb,
            max_cpu_seconds=record.restrictions.max_cpu_seconds,
            max_output_bytes=record.restrictions.max_output_bytes,
            allow_network=record.restrictions.allow_network,
            require_container_isolation=record.restrictions.require_container_isolation,
        )

        # Enforce server-side execution authorization (blocks shell bypasses, '..' args, unapproved network).
        authorize_execution(
            record.credential_lease.actor,
            command,
            workspace=workspace_root,
            policy=policy,
            approved=False,
        )
        _validate_no_symlink_escape(workspace_root)

        record.status = WorkspaceStatus.RUNNING_TESTS
        start = time.perf_counter()
        timed_out = False
        tmp_dir = Path(tempfile.mkdtemp(prefix="envior_sdw_sandbox_"))
        try:
            disposable_ws = tmp_dir / "workspace"
            support_dir = tmp_dir / "support"
            support_dir.mkdir(parents=True, exist_ok=True)
            shutil.copytree(
                workspace_root,
                disposable_ws,
                symlinks=False,
                ignore=shutil.ignore_patterns(".git"),
            )

            env = build_sanitized_env(disposable_ws, support_dir, policy=policy)
            if record.credential_lease.secret_names:
                env = self.secret_vault.inject_into_env(
                    record.credential_lease.secret_names,
                    base_env=env,
                    actor_authorized=True,
                )

            try:
                proc = subprocess.run(
                    command,
                    cwd=str(disposable_ws),
                    env=env,
                    capture_output=True,
                    timeout=policy.timeout_seconds,
                    check=False,
                )
                returncode = proc.returncode
                raw_stdout = proc.stdout[: policy.max_output_bytes].decode(
                    "utf-8", errors="replace"
                )
                raw_stderr = proc.stderr[: policy.max_output_bytes].decode(
                    "utf-8", errors="replace"
                )
            except subprocess.TimeoutExpired as exc:
                timed_out = True
                returncode = -1
                raw_stdout = (exc.stdout or b"")[: policy.max_output_bytes].decode(
                    "utf-8", errors="replace"
                )
                raw_stderr = (exc.stderr or b"")[: policy.max_output_bytes].decode(
                    "utf-8", errors="replace"
                )
        finally:
            _safe_rmtree(tmp_dir)

        duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
        safe_stdout = self.secret_vault.redact_text(raw_stdout)
        safe_stderr = self.secret_vault.redact_text(raw_stderr)

        run_record = SandboxedTestRun(
            run_id=f"test-{uuid.uuid4().hex[:12]}",
            workspace_id=workspace_id,
            command=list(command),
            backend="subprocess_restricted",
            returncode=returncode,
            passed=(returncode == 0 and not timed_out),
            stdout=safe_stdout,
            stderr=safe_stderr,
            duration_ms=duration_ms,
            timed_out=timed_out,
            cancelled=False,
            network_allowed=policy.allow_network,
        )
        record.test_runs.append(run_record)
        record.status = WorkspaceStatus.READY
        record.updated_at = datetime.now(UTC)
        return run_record

    def capture_diff_and_artifacts(self, workspace_id: str) -> DiffCaptureArtifact:
        """Capture redacted unified diff and update the preserved reproducibility manifest."""
        record = self._records.get(workspace_id)
        if record is None:
            raise KeyError(f"Workspace '{workspace_id}' not found.")

        workspace_root = Path(record.workspace_path)
        if not workspace_root.exists():
            if record.diff_artifact is not None:
                return record.diff_artifact
            raise WorkspaceIsolationError(
                f"Workspace directory '{workspace_root}' no longer exists."
            )

        # Stage intent-to-add for untracked files so `git diff` captures new files cleanly.
        _run_git(["add", "-N", "."], cwd=workspace_root)
        diff_proc = _run_git(["diff", "--no-color"], cwd=workspace_root)
        redacted_diff = self.secret_vault.redact_text(diff_proc.stdout)
        diff_sha256 = _sha256_bytes(redacted_diff.encode("utf-8"))

        status_proc = _run_git(["status", "--porcelain"], cwd=workspace_root)
        changed_files = sorted(
            {
                line[3:].strip()
                for line in status_proc.stdout.splitlines()
                if len(line) > 3 and line[3:].strip()
            }
            | {c.file_path for c in record.changes}
        )

        artifact_dir = self.artifacts_dir / workspace_id
        artifact_dir.mkdir(parents=True, exist_ok=True)
        patch_path = artifact_dir / "changes.patch"
        patch_path.write_text(redacted_diff, encoding="utf-8")

        artifact = DiffCaptureArtifact(
            artifact_id=f"diff-{uuid.uuid4().hex[:12]}",
            workspace_id=workspace_id,
            proposal_id=record.proposal.proposal_id,
            base_commit=record.base_commit,
            branch_name=record.branch_name,
            changed_files=changed_files,
            unified_diff=redacted_diff,
            diff_sha256=diff_sha256,
            artifact_path=str(patch_path),
            redacted=True,
        )
        record.diff_artifact = artifact

        seed = self._seeds.get(workspace_id)
        repro_hash = _compute_reproducibility_hash(
            proposal_id=record.proposal.proposal_id,
            isolation_mode=record.isolation_mode,
            source_commit=record.base_commit,
            branch_name=record.branch_name,
            restrictions=record.restrictions,
            diff_sha256=diff_sha256,
            reproducibility_seed=seed,
        )
        manifest = ReproducibilityManifest(
            workspace_id=workspace_id,
            proposal_id=record.proposal.proposal_id,
            isolation_mode=record.isolation_mode,
            source_commit=record.base_commit,
            branch_name=record.branch_name,
            python_version=sys.version.split()[0],
            restrictions=record.restrictions,
            diff_sha256=diff_sha256,
            reproducibility_seed=seed,
            reproducibility_hash=repro_hash,
        )
        record.reproducibility_manifest = manifest
        (artifact_dir / "reproducibility_manifest.json").write_text(
            manifest.model_dump_json(indent=2), encoding="utf-8"
        )
        record.updated_at = datetime.now(UTC)
        return artifact

    def cleanup_workspace(
        self,
        workspace_id: str,
        *,
        trigger: CleanupOutcome = CleanupOutcome.MANUAL,
    ) -> CleanupRecord:
        """Tear down an isolated workspace, revoke credentials, and preserve artifacts."""
        record = self._records.get(workspace_id)
        if record is None:
            raise KeyError(f"Workspace '{workspace_id}' not found.")

        workspace_root = Path(record.workspace_path)
        source_repo = Path(record.source_repo_path)

        # Capture diff/artifacts before deletion if workspace still exists.
        if workspace_root.exists():
            with suppress(Exception):
                self.capture_diff_and_artifacts(workspace_id)

        # Revoke scoped credential lease.
        record.credential_lease.revoked = True
        record.credential_lease.revoked_at = datetime.now(UTC)

        worktree_pruned = False
        if record.isolation_mode == WorkspaceIsolationMode.GIT_WORKTREE and source_repo.exists():
            _run_git(["worktree", "remove", "--force", str(workspace_root)], cwd=source_repo)
            _run_git(["worktree", "prune"], cwd=source_repo)
            _run_git(["branch", "-D", record.branch_name], cwd=source_repo)
            worktree_pruned = True

        dir_removed = _safe_rmtree(workspace_root)
        artifacts_preserved = (
            record.diff_artifact is not None
            and record.diff_artifact.artifact_path is not None
            and Path(record.diff_artifact.artifact_path).exists()
        )

        cleanup = CleanupRecord(
            workspace_id=workspace_id,
            trigger=trigger,
            workspace_dir_removed=dir_removed,
            worktree_pruned=worktree_pruned,
            credentials_revoked=record.credential_lease.revoked,
            artifacts_preserved=artifacts_preserved,
        )
        record.cleanup_record = cleanup
        record.status = WorkspaceStatus.CLEANED_UP
        record.updated_at = datetime.now(UTC)
        return cleanup

    @contextmanager
    def isolated_session(
        self,
        request: WorkspaceCreateRequest,
    ) -> Iterator[SelfDevWorkspaceRecord]:
        """Context manager guaranteeing cleanup on success, failure, or cancellation."""
        record = self.provision_workspace(request)
        outcome = CleanupOutcome.SUCCESS
        try:
            yield record
        except (KeyboardInterrupt, asyncio.CancelledError):
            outcome = CleanupOutcome.CANCELLATION
            raise
        except Exception:
            outcome = CleanupOutcome.FAILURE
            raise
        finally:
            self.cleanup_workspace(record.workspace_id, trigger=outcome)


__all__ = [
    "ProtectedBranchError",
    "SandboxIsolationError",
    "SecretAccessDeniedError",
    "SelfDevWorkspaceManager",
    "UnapprovedProposalError",
    "WorkspaceIsolationError",
    "is_protected_branch",
    "validate_approved_proposal",
    "validate_workspace_path_isolation",
]
