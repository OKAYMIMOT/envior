"""Isolated prototype workspace management for ENVIOR (PR 9.4).

Creates bounded, secret-stripped prototype workspaces with synthetic/public
inputs, execution quotas, network policy enforcement, and deterministic cleanup.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from packages.envior_integration.request_contract import DataClassification


class WorkspaceError(ValueError):
    """Raised when workspace creation, policy, or quota validation fails."""


class NetworkPolicy(str, Enum):
    """Network access policy for an isolated prototype workspace."""

    DENY_ALL = "deny_all"
    ALLOWLIST_ONLY = "allowlist_only"
    SYNTHETIC_LOCAL_ONLY = "synthetic_local_only"


@dataclass(frozen=True)
class ExecutionQuota:
    """Resource and execution quotas enforced on a prototype workspace."""

    max_cpu_seconds: int = 60
    max_memory_mb: int = 512
    max_disk_mb: int = 100
    max_wall_seconds: int = 120
    max_files: int = 100

    def __post_init__(self) -> None:
        if self.max_cpu_seconds <= 0 or self.max_wall_seconds <= 0:
            raise WorkspaceError("CPU and wall time quotas must be positive")
        if self.max_memory_mb <= 0 or self.max_disk_mb <= 0:
            raise WorkspaceError("Memory and disk quotas must be positive")
        if self.max_files <= 0:
            raise WorkspaceError("max_files quota must be positive")


@dataclass(frozen=True)
class WorkspaceInput:
    """An input file placed into a prototype workspace."""

    name: str
    content: str
    classification: DataClassification = DataClassification.PUBLIC


_SECRET_KEY_PATTERN = re.compile(
    r"(API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_KEY|CREDENTIAL|AUTH)",
    re.IGNORECASE,
)

_SECRET_VALUE_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)

_SAFE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class SecretStripper:
    """Strips secret environment variables and inline credential patterns."""

    @staticmethod
    def strip_env(env: dict[str, str] | None) -> dict[str, str]:
        if not env:
            return {}
        return {
            k: v
            for k, v in env.items()
            if not _SECRET_KEY_PATTERN.search(k)
        }

    @staticmethod
    def strip_text(text: str) -> str:
        sanitized = text
        for pattern in _SECRET_VALUE_PATTERNS:
            sanitized = pattern.sub("[REDACTED_SECRET]", sanitized)
        return sanitized


@dataclass
class PrototypeWorkspace:
    """Represents a bounded, isolated prototype workspace."""

    workspace_id: str
    root_path: Path
    quota: ExecutionQuota
    network_policy: NetworkPolicy
    allowed_hosts: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    cleaned_up: bool = False


class PrototypeWorkspaceManager:
    """Creates, validates, and cleans up isolated prototype workspaces."""

    _ALLOWED_CLASSIFICATIONS = frozenset({DataClassification.PUBLIC})

    def __init__(self, base_dir: Path | None = None) -> None:
        self._base_dir = base_dir

    def create_workspace(
        self,
        workspace_id: str,
        inputs: list[WorkspaceInput] | None = None,
        quota: ExecutionQuota | None = None,
        network_policy: NetworkPolicy = NetworkPolicy.DENY_ALL,
        allowed_hosts: tuple[str, ...] = (),
        env: dict[str, str] | None = None,
    ) -> PrototypeWorkspace:
        if not _SAFE_ID_PATTERN.match(workspace_id):
            raise WorkspaceError(f"Invalid workspace_id: {workspace_id!r}")

        effective_quota = quota or ExecutionQuota()
        items = inputs or []

        if len(items) > effective_quota.max_files:
            raise WorkspaceError(
                f"Input file count {len(items)} exceeds quota max_files={effective_quota.max_files}"
            )

        total_bytes = 0
        for item in items:
            if item.classification not in self._ALLOWED_CLASSIFICATIONS:
                raise WorkspaceError(
                    f"Input {item.name!r} has disallowed classification {item.classification.value}"
                )
            total_bytes += len(item.content.encode("utf-8"))

        max_bytes = effective_quota.max_disk_mb * 1024 * 1024
        if total_bytes > max_bytes:
            raise WorkspaceError(
                f"Total input size {total_bytes} bytes exceeds quota {max_bytes} bytes"
            )

        if self._base_dir is not None:
            self._base_dir.mkdir(parents=True, exist_ok=True)
            root_path = Path(
                tempfile.mkdtemp(prefix=f"{workspace_id}_", dir=str(self._base_dir))
            )
        else:
            root_path = Path(tempfile.mkdtemp(prefix=f"{workspace_id}_"))

        try:
            for item in items:
                target = (root_path / item.name).resolve()
                if not str(target).startswith(str(root_path.resolve())):
                    raise WorkspaceError(f"Path traversal detected in input {item.name!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    SecretStripper.strip_text(item.content),
                    encoding="utf-8",
                )
        except Exception:
            shutil.rmtree(root_path, ignore_errors=True)
            raise

        sanitized_env = SecretStripper.strip_env(env)
        return PrototypeWorkspace(
            workspace_id=workspace_id,
            root_path=root_path,
            quota=effective_quota,
            network_policy=network_policy,
            allowed_hosts=allowed_hosts,
            env=sanitized_env,
        )

    @staticmethod
    def check_network_access(workspace: PrototypeWorkspace, host: str) -> bool:
        if workspace.cleaned_up:
            return False
        if workspace.network_policy == NetworkPolicy.DENY_ALL:
            return False
        if workspace.network_policy == NetworkPolicy.SYNTHETIC_LOCAL_ONLY:
            return host in {"localhost", "127.0.0.1", "::1"}
        return host in workspace.allowed_hosts

    @staticmethod
    def cleanup_workspace(workspace: PrototypeWorkspace) -> bool:
        if workspace.cleaned_up:
            return True
        if workspace.root_path.exists():
            shutil.rmtree(workspace.root_path, ignore_errors=False)
        workspace.cleaned_up = True
        return True
