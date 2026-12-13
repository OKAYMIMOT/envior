"""PR 0.3 — Architecture and contract reconciliation verification tests."""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGES_DIR = REPO_ROOT / "packages"
ADR_002_PATH = (
    REPO_ROOT
    / "docs"
    / "discovery-network"
    / "ADR-002-ARCHITECTURE-AND-CONTRACT-RECONCILIATION.md"
)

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
    "agent_orchestration",
    "discovery_memory",
    "discovery_ui",
    "foundry_ui",
    "benchmarks",
)

L3_REUSABLE_CAPABILITIES = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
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
                            rel = py_file.relative_to(REPO_ROOT)
                            violations.append(f"{rel} imports {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    parts = node.module.split(".")
                    if len(parts) >= 2 and parts[0] == "packages" and parts[1] in others:
                        rel = py_file.relative_to(REPO_ROOT)
                        violations.append(f"{rel} imports from {node.module}")
    assert not violations, f"Cross-system boundary violations found: {violations}"


def test_adr_002_exists_with_owners_and_migration_paths() -> None:
    """ADR-002 (PR 0.3) exists and documents domain owners and migration paths."""
    assert ADR_002_PATH.is_file(), "Missing ADR-002-ARCHITECTURE-AND-CONTRACT-RECONCILIATION.md"
    text = ADR_002_PATH.read_text(encoding="utf-8")
    assert "PR 0.3" in text
    assert "Owner" in text
    assert "Migration Path" in text


def test_every_top_level_package_is_accounted_for_in_adr_002() -> None:
    """Every top-level package under packages/ must be documented in ADR-002."""
    text = ADR_002_PATH.read_text(encoding="utf-8")
    discovered = sorted(
        p.name
        for p in PACKAGES_DIR.iterdir()
        if p.is_dir() and not p.name.startswith(("__", "."))
    )
    missing = [pkg for pkg in discovered if pkg not in text]
    assert not missing, f"Packages missing from ADR-002 reconciliation: {missing}"


def test_adr_002_documents_l3_reusable_capabilities() -> None:
    """ADR-002 documents all L3-verified ENVIOR capabilities for reuse-first enforcement."""
    text = ADR_002_PATH.read_text(encoding="utf-8")
    missing = [cap for cap in L3_REUSABLE_CAPABILITIES if cap not in text]
    assert not missing, f"L3 capabilities missing from ADR-002: {missing}"
