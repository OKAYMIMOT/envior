"""Unit tests for PR 0.1 — Repository and ecosystem baseline audit."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
AUDIT_DOC = REPO_ROOT / "docs" / "discovery-network" / "PR-0.1-BASELINE-AUDIT.md"

L3_REUSABLE_CAPABILITIES = [
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
]


def test_pr01_audit_document_exists_and_has_required_sections() -> None:
    assert AUDIT_DOC.is_file(), f"Missing audit document: {AUDIT_DOC}"
    content = AUDIT_DOC.read_text(encoding="utf-8")
    required_sections = [
        "## 1. Existing Inventory",
        "## 2. Architecture Diagram & Dependency Map",
        "## 3. Capability Matrix",
        "## 4. Baseline Test Commands & Evidence",
        "## 5. Contradictions, Risk Register & Recommended Sequence",
    ]
    for section in required_sections:
        assert section in content, f"Missing required section: {section}"
    assert "```mermaid" in content, "Audit document must include an architecture diagram"


def test_pr01_referenced_core_paths_exist() -> None:
    expected_paths = [
        "AGENTS.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
        "pyproject.toml",
        "apps/control-plane",
        "apps/dashboard",
        "packages/common_models",
        "packages/envior_cli",
        "packages/envior_mcp",
        "packages/dscvrysrch",
        "packages/discovery_contracts",
        "packages/discovery_memory",
        "packages/agent_orchestration",
        "packages/benchmarks",
        "packages/foundry_ui",
        "packages/discovery_ui",
        "workers/intelligence/model_routing.py",
        "workers/foundry",
        "workers/security",
        "workers/deployment",
        ".github/workflows/ci.yml",
    ]
    for rel_path in expected_paths:
        target = REPO_ROOT / rel_path
        assert target.exists(), f"Referenced path does not exist: {rel_path}"


def test_pr01_l3_reusable_capabilities_documented() -> None:
    content = AUDIT_DOC.read_text(encoding="utf-8")
    for capability in L3_REUSABLE_CAPABILITIES:
        assert capability in content, f"Missing L3 reusable capability in audit: {capability}"
