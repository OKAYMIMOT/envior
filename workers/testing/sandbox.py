"""Phase 0 PR B: Fail-closed isolated execution environments for untrusted code."""

from __future__ import annotations

import contextlib
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal


class SandboxIsolationError(RuntimeError):
    """Raised when sandbox isolation cannot be guaranteed (fail-closed)."""


_SAFE_BASE_ENV_KEYS: frozenset[str] = frozenset(
    {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "LANG",
        "LC_ALL",
        "PYTHONUTF8",
        "PYTHONDONTWRITEBYTECODE",
    }
)

_SENSITIVE_KEY_FRAGMENTS: tuple[str, ...] = (
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSWD",
    "API_KEY",
    "PRIVATE_KEY",
    "CREDENTIAL",
    "DATABASE_URL",
    "ENVIOR_",
    "AWS_",
    "GITHUB_",
    "OPENAI_",
    "GEMINI_",
    "ANTHROPIC_",
)


@dataclass(frozen=True)
class SandboxPolicy:
    """Security and resource-limit policy for isolated worker execution."""

    timeout_seconds: int = 60
    max_memory_mb: int = 512
    max_cpu_seconds: int = 30
    max_output_bytes: int = 65_536
    allow_network: bool = False
    backend: Literal["auto", "docker", "subprocess_restricted"] = "auto"
    require_container_isolation: bool = False
    docker_image: str = "python:3.12-slim-bookworm"


@dataclass
class SandboxExecutionResult:
    """Structured audit record of an isolated execution run."""

    command: list[str]
    backend: str
    returncode: int
    stdout: str
    stderr: str
    duration_ms: float
    timed_out: bool = False
    cancelled: bool = False
    cleaned_up: bool = True
    network_allowed: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.cancelled

    def to_dict(self) -> dict[str, Any]:
        return {
            "command": list(self.command),
            "backend": self.backend,
            "returncode": self.returncode,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "duration_ms": round(self.duration_ms, 2),
            "timed_out": self.timed_out,
            "cancelled": self.cancelled,
            "cleaned_up": self.cleaned_up,
            "network_allowed": self.network_allowed,
            "passed": self.passed,
            "metadata": dict(self.metadata),
        }


def _is_sensitive_env_key(key: str) -> bool:
    upper = key.upper()
    return any(frag in upper for frag in _SENSITIVE_KEY_FRAGMENTS)


def build_sanitized_env(
    disposable_workspace: Path,
    sandbox_support_dir: Path,
    *,
    policy: SandboxPolicy,
) -> dict[str, str]:
    """Construct a minimal worker environment with zero control-plane secrets."""
    env: dict[str, str] = {}
    for key in _SAFE_BASE_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None and not _is_sensitive_env_key(key):
            env[key] = val

    tmp_dir = disposable_workspace / ".sandbox_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    env["TMP"] = str(tmp_dir)
    env["TEMP"] = str(tmp_dir)
    env["TMPDIR"] = str(tmp_dir)
    env["HOME"] = str(disposable_workspace)
    env["USERPROFILE"] = str(disposable_workspace)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    env["ENVIOR_SANDBOX_ACTIVE"] = "1"
    env["ENVIOR_SANDBOX_ALLOW_NETWORK"] = "1" if policy.allow_network else "0"
    env["ENVIOR_SANDBOX_ROOT"] = str(disposable_workspace.resolve())
    env["PYTHONPATH"] = os.pathsep.join([str(sandbox_support_dir), str(disposable_workspace)])
    return env


def _force_remove_readonly(func: Any, path: str, _exc: Any) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def _validate_no_symlink_escape(root: Path) -> None:
    """Fail closed if root or any descendant is a symlink escaping root."""
    if root.is_symlink():
        raise SandboxIsolationError(f"Refusing symlink workspace root: {root}")
    resolved_root = root.resolve()
    for dirpath, dirnames, filenames in os.walk(resolved_root, followlinks=False):
        base = Path(dirpath)
        for name in list(dirnames) + list(filenames):
            entry = base / name
            if entry.is_symlink():
                raise SandboxIsolationError(f"Refusing symlink inside workspace: {entry}")


def _write_sitecustomize(support_dir: Path, *, allow_network: bool, max_cpu_seconds: int) -> None:
    """Write a sandbox sitecustomize.py that enforces network & CPU guards in Python workers."""
    code = (
        "import os\n"
        "import socket\n\n"
        f"_ALLOW_NETWORK = {allow_network!r}\n"
        f"_MAX_CPU = {int(max_cpu_seconds)}\n\n"
        "if not _ALLOW_NETWORK:\n"
        "    _orig_connect = socket.socket.connect\n"
        "    _orig_connect_ex = socket.socket.connect_ex\n"
        "    _orig_create_conn = socket.create_connection\n"
        "    def _is_loopback(addr):\n"
        "        host = addr[0] if isinstance(addr, tuple) and addr else str(addr)\n"
        "        return host in ('127.0.0.1', '::1', 'localhost')\n"
        "    def _guarded_connect(self, addr):\n"
        "        if _is_loopback(addr):\n"
        "            return _orig_connect(self, addr)\n"
        '        raise PermissionError("Outbound network access is disabled in sandbox.")\n'
        "    def _guarded_connect_ex(self, addr):\n"
        "        if _is_loopback(addr):\n"
        "            return _orig_connect_ex(self, addr)\n"
        '        raise PermissionError("Outbound network access is disabled in sandbox.")\n'
        "    def _guarded_create_conn(addr, *args, **kwargs):\n"
        "        if _is_loopback(addr):\n"
        "            return _orig_create_conn(addr, *args, **kwargs)\n"
        '        raise PermissionError("Outbound network access is disabled in sandbox.")\n'
        "    socket.socket.connect = _guarded_connect\n"
        "    socket.socket.connect_ex = _guarded_connect_ex\n"
        "    socket.create_connection = _guarded_create_conn\n\n"
        "try:\n"
        "    import resource\n"
        "    resource.setrlimit(resource.RLIMIT_CPU, (_MAX_CPU, _MAX_CPU))\n"
        "except Exception:\n"
        "    pass\n"
    )
    (support_dir / "sitecustomize.py").write_text(code, encoding="utf-8")


class DisposableWorkspace:
    """Context manager creating a disposable copy of a workspace and safely cleaning it up."""

    def __init__(self, source_workspace: Path) -> None:
        self._source = source_workspace
        self._base_dir: Path | None = None
        self.workspace_dir: Path | None = None
        self.support_dir: Path | None = None
        self.cleaned_up: bool = False

    def __enter__(self) -> DisposableWorkspace:
        if not self._source.is_dir():
            raise SandboxIsolationError(f"Workspace directory not found: {self._source}")
        _validate_no_symlink_escape(self._source)

        self._base_dir = Path(tempfile.mkdtemp(prefix="envior-sandbox-"))
        self.workspace_dir = self._base_dir / "workspace"
        self.support_dir = self._base_dir / "support"
        self.support_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(self._source, self.workspace_dir, symlinks=False)
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        if self._base_dir and self._base_dir.exists():
            shutil.rmtree(self._base_dir, onerror=_force_remove_readonly)
        self.cleaned_up = self._base_dir is None or not self._base_dir.exists()


def _map_command_for_docker(command: list[str]) -> list[str]:
    """Map host Python interpreter paths to the container's ``python`` binary."""
    if not command:
        return []
    mapped = list(command)
    first = mapped[0]
    basename = Path(first.replace("\\", "/")).name.lower()
    if (
        first == sys.executable
        or basename in {"python", "python3", "python.exe", "python3.exe"}
        or basename.startswith("python3.")
    ):
        mapped[0] = "python"
    return mapped


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        proc = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class IsolatedSandboxRunner:
    """Fail-closed runner for untrusted builds, tests, and generated-code execution."""

    def __init__(self, policy: SandboxPolicy | None = None) -> None:
        self.policy = policy or SandboxPolicy()

    def _select_backend(self) -> str:
        require_container = (
            self.policy.require_container_isolation
            or os.getenv("ENVIOR_SANDBOX_REQUIRE_CONTAINER", "0") == "1"
        )
        if self.policy.backend == "docker" or require_container:
            if not _docker_available():
                raise SandboxIsolationError(
                    "Container isolation is required but Docker daemon is unavailable. "
                    "Refusing to fall back to host execution."
                )
            return "docker"
        if self.policy.backend == "subprocess_restricted":
            return "subprocess_restricted"
        if _docker_available():
            return "docker"
        return "subprocess_restricted"

    def run_command(
        self,
        workspace_dir: Path,
        command: list[str],
        *,
        cancel_event: threading.Event | None = None,
    ) -> SandboxExecutionResult:
        """Execute a command inside a disposable isolated workspace with limits and auditing."""
        if not command:
            raise ValueError("Command must not be empty.")

        backend = self._select_backend()
        start = time.monotonic()

        with DisposableWorkspace(workspace_dir) as disposable:
            assert disposable.workspace_dir is not None
            assert disposable.support_dir is not None

            if backend == "docker":
                exec_cmd = [
                    "docker",
                    "run",
                    "--rm",
                    "--read-only",
                    "--tmpfs",
                    "/tmp:rw,noexec,nosuid,size=64m",
                    "--memory",
                    f"{self.policy.max_memory_mb}m",
                    "--cpus",
                    "1",
                    "--pids-limit",
                    "64",
                    "--cap-drop",
                    "ALL",
                    "--security-opt",
                    "no-new-privileges",
                    "--user",
                    "65534:65534",
                    "-v",
                    f"{disposable.workspace_dir.resolve()}:/workspace:rw",
                    "-w",
                    "/workspace",
                ]
                if not self.policy.allow_network:
                    exec_cmd.extend(["--network", "none"])
                exec_cmd.append(self.policy.docker_image)
                exec_cmd.extend(_map_command_for_docker(command))
                exec_env: dict[str, str] | None = None
                exec_cwd: str | None = None
            else:
                _write_sitecustomize(
                    disposable.support_dir,
                    allow_network=self.policy.allow_network,
                    max_cpu_seconds=self.policy.max_cpu_seconds,
                )
                exec_cmd = list(command)
                exec_env = build_sanitized_env(
                    disposable.workspace_dir,
                    disposable.support_dir,
                    policy=self.policy,
                )
                exec_cwd = str(disposable.workspace_dir)

            timed_out = False
            cancelled = False
            proc = subprocess.Popen(
                exec_cmd,
                cwd=exec_cwd,
                env=exec_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )

            max_bytes = self.policy.max_output_bytes
            stdout_chunks: list[str] = []
            stderr_chunks: list[str] = []

            def _drain_stream(stream: Any, sink: list[str]) -> None:
                if stream is None:
                    return
                collected = 0
                try:
                    while True:
                        chunk = stream.read(4096)
                        if not chunk:
                            break
                        if collected < max_bytes:
                            remaining = max_bytes - collected
                            sink.append(chunk[:remaining])
                            collected += len(chunk[:remaining])
                except (OSError, ValueError):
                    pass
                finally:
                    with contextlib.suppress(OSError):
                        stream.close()

            out_thread = threading.Thread(
                target=_drain_stream, args=(proc.stdout, stdout_chunks), daemon=True
            )
            err_thread = threading.Thread(
                target=_drain_stream, args=(proc.stderr, stderr_chunks), daemon=True
            )
            out_thread.start()
            err_thread.start()

            deadline = start + self.policy.timeout_seconds
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    proc.kill()
                    break
                if time.monotonic() >= deadline:
                    timed_out = True
                    proc.kill()
                    break
                time.sleep(0.05)

            proc.wait()
            out_thread.join(timeout=2.0)
            err_thread.join(timeout=2.0)
            stdout = "".join(stdout_chunks)
            stderr = "".join(stderr_chunks)
            returncode = proc.returncode if proc.returncode is not None else -1

        duration_ms = (time.monotonic() - start) * 1000.0
        return SandboxExecutionResult(
            command=list(command),
            backend=backend,
            returncode=returncode,
            stdout=stdout[:max_bytes],
            stderr=stderr[:max_bytes],
            duration_ms=duration_ms,
            timed_out=timed_out,
            cancelled=cancelled,
            cleaned_up=disposable.cleaned_up,
            network_allowed=self.policy.allow_network,
            metadata={
                "timeout_seconds": self.policy.timeout_seconds,
                "max_memory_mb": self.policy.max_memory_mb,
                "max_cpu_seconds": self.policy.max_cpu_seconds,
                "source_workspace": str(workspace_dir),
            },
        )

    def run_pytest(
        self,
        workspace_dir: Path,
        *,
        pytest_args: list[str] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> SandboxExecutionResult:
        """Run pytest inside the isolated sandbox."""
        cmd = [sys.executable, "-m", "pytest", "-q", *(pytest_args or [])]
        return self.run_command(workspace_dir, cmd, cancel_event=cancel_event)
