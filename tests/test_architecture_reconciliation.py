"""PR 0.3 — Architecture and contract reconciliation verification tests."""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGES_DIR = REPO_ROOT / "packages"

SPECIALIZED_SYSTEMS = (
    "frontier",
    "evidence",
    "failure_lab",
    "pattern",
    "aftermath",
    "humanity_atlas",
    "ghost",
)

CORE_PACKAGES = (
    "discovery_contracts",
    "dscvrysrch",
    "envior_integration",
    "network_orchestration",
)


def test_reconciled_packages_exist_and_import() -> None:
    """All reconciled Discovery Network packages exist and are importable."""
    for pkg in (*CORE_PACKAGES, *SPECIALIZED_SYSTEMS):
        assert (PACKAGES_DIR / pkg / "__init__.py").is_file(), f"Missing package: {pkg}"
        mod = importlib.import_module(f"packages.{pkg}")
        assert mod is not None


def test_specialized_systems_have_no_cross_system_imports() -> None:
    """Specialized systems must not directly import each other's internals."""
    violations: list[str] = []
    for system in SPECIALIZED_SYSTEMS:
        sys_dir = PACKAGES_DIR / system
        others = set(SPECIALIZED_SYSTEMS) - {system}
        for py_file in sys_dir.rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        parts = alias.name.split(".")
                        if len(parts) >= 2 and parts[0] == "packages" and parts[1] in others:
                            violations.append(f"{py_file.relative_to(REPO_ROOT)} imports {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    parts = node.module.split(".")
                    if len(parts) >= 2 and parts[0] == "packages" and parts[1] in others:
                        violations.append(f"{py_file.relative_to(REPO_ROOT)} imports from {node.module}")
    assert not violations, f"Cross-system boundary violations found: {violations}"


def test_adr_002_exists_with_owners_and_migration_paths() -> None:
    """ADR-002 (PR 0.3) exists and documents domain owners and migration paths."""
    adr = REPO_ROOT / "docs" / "discovery-network" / "ADR-002-ARCHITECTURE-AND-CONTRACT-RECONCILIATION.md"
    assert adr.is_file(), "Missing ADR-002-ARCHITECTURE-AND-CONTRACT-RECONCILIATION.md"
    text = adr.read_text(encoding="utf-8")
    assert "PR 0.3" in text
    assert "Owner" in text
    assert "Migration Path" in text
