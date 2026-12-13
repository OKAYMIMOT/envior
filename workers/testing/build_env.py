"""PR 14.1: Isolated build environments for disposable, resource- and network-restricted builds."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from workers.testing.sandbox import (
    DisposableWorkspace,
    IsolatedSandboxRunner,
    SandboxExecutionResult,
    SandboxIsolationError,
    SandboxPolicy,
)


@dataclass(frozen=True)
class BuildEnvironmentConfig:
    """Configuration for an isolated, disposable build environment."""

    project_id: str
    source_workspace: Path
    timeout_seconds: int = 120
    max_memory_mb: int = 512
    max_cpu_seconds: int = 60
    max_output_bytes: int = 65_536
    allow_network: bool = False
    require_container_isolation: bool = False
    docker_image: str = "python:3.12-slim-bookworm"

    def to_sandbox_policy(self) -> SandboxPolicy:
        """Convert build environment limits into a SandboxPolicy."""
        return SandboxPolicy(
            timeout_seconds=self.timeout_seconds,
            max_memory_mb=self.max_memory_mb,
            max_cpu_seconds=self.max_cpu_seconds,
            max_output_bytes=self.max_output_bytes,
            allow_network=self.allow_network,
            require_container_isolation=self.require_container_isolation,
            docker_image=self.docker_image,
        )


@dataclass
class BuildEnvironmentReport:
    """Summary of an isolated build environment execution."""

    project_id: str
    results: list[SandboxExecutionResult] = field(default_factory=list)
    cleaned_up: bool = True

    @property
    def passed(self) -> bool:
        return bool(self.results) and all(r.passed for r in self.results)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "passed": self.passed,
            "cleaned_up": self.cleaned_up,
            "steps": [r.to_dict() for r in self.results],
        }


class IsolatedBuildEnvironment:
    """Disposable, resource- and network-restricted build environment for a single project."""

    def __init__(self, config: BuildEnvironmentConfig) -> None:
        if not config.project_id or not config.project_id.strip():
            raise SandboxIsolationError("project_id must be a non-empty string")
        self.config = config
        self.policy = config.to_sandbox_policy()
        self._runner = IsolatedSandboxRunner(self.policy)

    def run_step(self, command: list[str], *, cancel_event: Any = None) -> SandboxExecutionResult:
        """Execute a single build/test command inside a disposable workspace."""
        result = self._runner.run_command(
            self.config.source_workspace,
            command,
            cancel_event=cancel_event,
        )
        result.metadata["project_id"] = self.config.project_id
        result.metadata["isolated_build_env"] = True
        return result

    def run_steps(self, commands: list[list[str]]) -> BuildEnvironmentReport:
        """Execute a sequence of build steps, stopping on the first failure."""
        report = BuildEnvironmentReport(project_id=self.config.project_id)
        for cmd in commands:
            res = self.run_step(cmd)
            report.results.append(res)
            report.cleaned_up = report.cleaned_up and res.cleaned_up
            if not res.passed:
                break
        return report


def create_disposable_build_workspace(source_workspace: Path) -> DisposableWorkspace:
    """Create a disposable workspace context manager for isolated builds."""
    return DisposableWorkspace(source_workspace)
