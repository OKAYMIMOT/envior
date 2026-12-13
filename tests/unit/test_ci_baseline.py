"""Unit tests for PR 0.2 — CI and test baseline integrity."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

import yaml

from workers.foundry.assembler import _render_web_ui_html

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_ci_workflow_defines_required_baseline_jobs() -> None:
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    assert ci_path.exists(), "Expected .github/workflows/ci.yml to exist"

    workflow = yaml.safe_load(ci_path.read_text(encoding="utf-8"))
    jobs = workflow.get("jobs", {})
    for required_job in ("python-checks", "builder-preview-e2e", "secret-scan", "trivy-scan"):
        assert required_job in jobs, f"Missing CI job: {required_job}"

    python_steps = jobs["python-checks"].get("steps", [])
    combined_runs = "\n".join(str(step.get("run", "")) for step in python_steps)
    assert "ruff check ." in combined_runs
    assert "mypy packages" in combined_runs
    assert "pytest" in combined_runs


def test_pyproject_defines_python311_and_pytest_baseline() -> None:
    pyproject_path = REPO_ROOT / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    assert data["project"]["requires-python"] == ">=3.11"
    assert data["tool"]["ruff"]["target-version"] == "py311"
    assert data["tool"]["mypy"]["strict"] is True
    assert data["tool"]["pytest"]["ini_options"]["testpaths"] == ["tests"]


def test_assembler_parses_cleanly_for_python311_and_renders_l3_capabilities() -> None:
    assembler_path = REPO_ROOT / "workers" / "foundry" / "assembler.py"
    source = assembler_path.read_text(encoding="utf-8")
    ast.parse(source, filename=str(assembler_path), feature_version=(3, 11))

    html = _render_web_ui_html(
        project_name="BaselineCheck",
        primary="records",
        cap_names=[
            "instructor-container-blueprint",
            "instructor-data-models",
            "instructor-api-subsystem",
            "resend-python-container-blueprint",
            "openai-swarm-data-models",
            "qdrant-client-data-models",
            "unleash-client-python-container-blueprint",
            "stripe-python-api-subsystem",
        ],
    )
    assert "AI Agents" in html
    assert "Semantic Search" in html
    assert "Flags &amp; Billing" in html
    assert "sec-agents" in html
    assert "sec-search" in html
    assert "sec-ops" in html


def test_pr02_baseline_doc_records_commands_and_classifications() -> None:
    doc_path = REPO_ROOT / "docs" / "discovery-network" / "PR-0.2-CI-TEST-BASELINE.md"
    assert doc_path.exists()
    content = doc_path.read_text(encoding="utf-8")
    assert "pytest" in content
    assert "ruff" in content
    assert "mypy" in content
    assert "skipped" in content.lower()
