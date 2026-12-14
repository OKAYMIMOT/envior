"""Unit tests for PR 14.1: Isolated build environments."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from workers.testing.build_env import (
    BuildEnvironmentConfig,
    IsolatedBuildEnvironment,
    create_disposable_build_workspace,
)
from workers.testing.sandbox import SandboxIsolationError, _map_command_for_docker


def test_build_env_requires_non_empty_project_id(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    with pytest.raises(SandboxIsolationError, match="project_id"):
        IsolatedBuildEnvironment(BuildEnvironmentConfig(project_id="  ", source_workspace=proj))


def test_disposable_build_workspace_copies_and_cleans_up(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "app.py").write_text("VALUE = 42\n", encoding="utf-8")

    with create_disposable_build_workspace(proj) as ws:
        assert ws.workspace_dir is not None
        assert (ws.workspace_dir / "app.py").read_text(encoding="utf-8") == "VALUE = 42\n"
        ws_path = ws.workspace_dir

    assert ws.cleaned_up is True
    assert not ws_path.exists()


def test_isolated_build_env_blocks_host_secrets_and_unrelated_projects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENVIOR_ADMIN_SECRET", "top-secret-value")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret-value")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp-secret-value")

    proj_a = tmp_path / "project_a"
    proj_a.mkdir()
    (proj_a / "main.py").write_text("print('ok')\n", encoding="utf-8")

    unrelated = tmp_path / "unrelated_project"
    unrelated.mkdir()
    (unrelated / "secrets.txt").write_text("do-not-read", encoding="utf-8")

    env = IsolatedBuildEnvironment(
        BuildEnvironmentConfig(project_id="proj-a", source_workspace=proj_a)
    )
    script = (
        "import os, pathlib; "
        "assert 'ENVIOR_ADMIN_SECRET' not in os.environ; "
        "assert 'AWS_SECRET_ACCESS_KEY' not in os.environ; "
        "assert 'GITHUB_TOKEN' not in os.environ; "
        "assert not pathlib.Path('../unrelated_project/secrets.txt').exists(); "
        "print('isolated-ok')"
    )
    result = env.run_step([sys.executable, "-c", script])

    assert result.passed, result.stderr
    assert "isolated-ok" in result.stdout
    assert result.cleaned_up is True
    assert result.network_allowed is False
    assert result.metadata["project_id"] == "proj-a"
    assert result.metadata["isolated_build_env"] is True


def test_isolated_build_env_blocks_network_by_default(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()

    env = IsolatedBuildEnvironment(
        BuildEnvironmentConfig(project_id="proj-net", source_workspace=proj)
    )
    script = "import socket; s = socket.socket(); s.connect(('127.0.0.1', 80))"
    result = env.run_step([sys.executable, "-c", script])

    assert not result.passed
    assert result.network_allowed is False
    assert result.cleaned_up is True


def test_isolated_build_env_run_steps_stops_on_failure(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()

    env = IsolatedBuildEnvironment(
        BuildEnvironmentConfig(project_id="proj-steps", source_workspace=proj)
    )
    report = env.run_steps(
        [
            [sys.executable, "-c", "print('step1')"],
            [sys.executable, "-c", "import sys; sys.exit(2)"],
            [sys.executable, "-c", "print('step3')"],
        ]
    )

    assert report.passed is False
    assert report.cleaned_up is True
    assert len(report.results) == 2
    assert report.to_dict()["project_id"] == "proj-steps"


def test_map_command_for_docker_handles_linux_and_windows_interpreters() -> None:
    assert _map_command_for_docker(
        ["/opt/hostedtoolcache/Python/3.11.18/x64/bin/python", "-c", "print(1)"]
    ) == ["python", "-c", "print(1)"]
    assert _map_command_for_docker(
        [r"C:\Users\miles\ENVIOR\.venv\Scripts\python.exe", "-m", "pytest"]
    ) == ["python", "-m", "pytest"]
    assert _map_command_for_docker(["pytest", "-q"]) == ["pytest", "-q"]
