"""PR 21.3 — Execution sandbox: isolate code execution and untrusted content.

Reuses ``workers.testing.sandbox`` primitives (``SandboxPolicy``,
``SandboxExecutionResult``, ``SandboxIsolationError``, ``build_sanitized_env``,
``_validate_no_symlink_escape``) and adds:
- Server-side execution authorization & bypass-attempt rejection
- Untrusted content isolation & sanitization
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from workers.testing.sandbox import (
    SandboxExecutionResult,
    SandboxIsolationError,
    SandboxPolicy,
    _validate_no_symlink_escape,
    build_sanitized_env,
)

_SHELL_BYPASS_BINARIES: frozenset[str] = frozenset(
    {"sh", "bash", "zsh", "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh"}
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"<\s*/?\s*system\s*>", re.IGNORECASE),
    re.compile(r"\$\([^)]+\)"),  # $(cmd)
    re.compile(r"`[^`]+`"),  # backtick subshell
)

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class ContentTrustLevel(StrEnum):
    TRUSTED = "trusted"
    UNTRUSTED = "untrusted"
    QUARANTINED = "quarantined"


@dataclass(frozen=True)
class UntrustedContentPolicy:
    max_bytes: int = 131_072
    strip_control_chars: bool = True
    quarantine_on_injection: bool = True


@dataclass(frozen=True)
class IsolatedContent:
    source: str
    trust_level: ContentTrustLevel
    sanitized_text: str
    findings: tuple[str, ...] = field(default_factory=tuple)

    def as_envelope(self) -> str:
        """Wrap content in an explicit untrusted-data boundary."""
        return (
            f"<<<UNTRUSTED_CONTENT source={self.source!r} "
            f"trust={self.trust_level.value}>>>\n"
            f"{self.sanitized_text}\n"
            f"<<<END_UNTRUSTED_CONTENT>>>"
        )


def isolate_untrusted_content(
    content: str,
    *,
    source: str,
    policy: UntrustedContentPolicy | None = None,
) -> IsolatedContent:
    """Isolate and sanitize untrusted external content."""
    pol = policy or UntrustedContentPolicy()
    encoded = content.encode("utf-8", errors="replace")
    findings: list[str] = []

    if len(encoded) > pol.max_bytes:
        encoded = encoded[: pol.max_bytes]
        findings.append(f"truncated_to_{pol.max_bytes}_bytes")

    text = encoded.decode("utf-8", errors="replace")
    if pol.strip_control_chars:
        cleaned = _CONTROL_CHAR_RE.sub("", text)
        if cleaned != text:
            findings.append("stripped_control_chars")
        text = cleaned

    for pat in _INJECTION_PATTERNS:
        if pat.search(text):
            findings.append(f"injection_pattern:{pat.pattern}")

    trust = (
        ContentTrustLevel.QUARANTINED
        if (
            pol.quarantine_on_injection
            and any(f.startswith("injection_pattern:") for f in findings)
        )
        else ContentTrustLevel.UNTRUSTED
    )
    return IsolatedContent(
        source=source,
        trust_level=trust,
        sanitized_text=text,
        findings=tuple(findings),
    )


def authorize_execution(
    actor: str,
    command: list[str],
    *,
    workspace: Path,
    policy: SandboxPolicy,
    approved: bool = False,
) -> None:
    """Server-side authorization check; fails closed on bypass attempts."""
    if not actor or not actor.strip():
        raise SandboxIsolationError("Actor identity is required for sandboxed execution.")
    if not command:
        raise SandboxIsolationError("Empty command is not permitted.")

    exe_name = Path(command[0]).name.lower()
    if exe_name in _SHELL_BYPASS_BINARIES and not approved:
        raise SandboxIsolationError(
            f"Direct shell invocation '{exe_name}' is blocked without explicit approval."
        )

    for arg in command:
        if ".." in Path(arg).parts:
            raise SandboxIsolationError(
                f"Path traversal ('..') in command argument '{arg}' is blocked."
            )

    if policy.allow_network and not approved:
        raise SandboxIsolationError("Network access in sandbox requires explicit approval.")

    if workspace.exists():
        _validate_no_symlink_escape(workspace)


class ExecutionSandbox:
    """Fail-closed execution sandbox reusing ENVIOR's testing sandbox primitives."""

    def __init__(self, policy: SandboxPolicy | None = None) -> None:
        self.policy = policy or SandboxPolicy()

    def run(
        self,
        command: list[str],
        *,
        workspace: Path,
        actor: str = "system",
        approved: bool = False,
    ) -> SandboxExecutionResult:
        authorize_execution(
            actor,
            command,
            workspace=workspace,
            policy=self.policy,
            approved=approved,
        )

        start = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="envior_exec_sandbox_") as tmp_dir:
            tmp_path = Path(tmp_dir)
            disposable_ws = tmp_path / "workspace"
            support_dir = tmp_path / "support"
            support_dir.mkdir(parents=True, exist_ok=True)

            if workspace.exists():
                shutil.copytree(workspace, disposable_ws, symlinks=False)
            else:
                disposable_ws.mkdir(parents=True, exist_ok=True)

            env = build_sanitized_env(disposable_ws, support_dir, policy=self.policy)
            timed_out = False
            try:
                proc = subprocess.run(
                    command,
                    cwd=str(disposable_ws),
                    env=env,
                    capture_output=True,
                    timeout=self.policy.timeout_seconds,
                    check=False,
                )
                returncode = proc.returncode
                stdout = proc.stdout[: self.policy.max_output_bytes].decode(
                    "utf-8", errors="replace"
                )
                stderr = proc.stderr[: self.policy.max_output_bytes].decode(
                    "utf-8", errors="replace"
                )
            except subprocess.TimeoutExpired as exc:
                timed_out = True
                returncode = -1
                stdout = (exc.stdout or b"")[: self.policy.max_output_bytes].decode(
                    "utf-8", errors="replace"
                )
                stderr = (exc.stderr or b"")[: self.policy.max_output_bytes].decode(
                    "utf-8", errors="replace"
                )

        duration_ms = (time.perf_counter() - start) * 1000.0
        return SandboxExecutionResult(
            command=list(command),
            backend="subprocess_restricted",
            returncode=returncode,
            stdout=stdout,
            stderr=stderr,
            duration_ms=duration_ms,
            timed_out=timed_out,
            cleaned_up=True,
            network_allowed=self.policy.allow_network,
            metadata={"actor": actor, "approved": approved},
        )
