"""Unit tests for PR 0.1 — Repository and ecosystem baseline audit."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
AUDIT_DOC = REPO_ROOT / "docs" / "discovery-network" / "PR-0.1-BASELINE-AUDIT.md"


def test_pr01_audit_document_exists_and_has_required_sections() -> None:
    assert AUDIT_DOC.is_file(), f"Missing audit document: {AUDIT_DOC}"
    content = AUDIT_DOC.read_text(encoding="utf-8")
    required_sections = [
        "## 1. Existing Inventory",
        "## 2. Capability Matrix",
        "## 3. Baseline Test Commands & Evidence",
        "## 4. Contradictions, Risks & Recommended Sequence",
    ]
    for section in required_sections:
        assert section in content, f"Missing required section: {section}"


def test_pr01_referenced_core_paths_exist() -> None:
    expected_paths = [
        "AGENTS.md",
        "pyproject.toml",
        "apps/control-plane",
        "apps/dashboard",
        "packages/common_models",
        "packages/envior_cli",
        "packages/envior_mcp",
        "packages/dscvrysrch",
        "packages/discovery_contracts",
        "workers/intelligence/model_routing.py",
        "workers/foundry",
        ".github/workflows/ci.yml",
    ]
    for rel_path in expected_paths:
        target = REPO_ROOT / rel_path
        assert target.exists(), f"Referenced path does not exist: {rel_path}"
