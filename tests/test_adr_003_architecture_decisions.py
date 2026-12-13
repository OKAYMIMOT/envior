from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ADR_PATH = REPO_ROOT / "docs" / "discovery-network" / "ADR-003-ARCHITECTURE-DECISION-RECORD-SET.md"


def test_adr_003_exists_and_is_versioned():
    assert ADR_PATH.exists(), f"Missing {ADR_PATH}"
    content = ADR_PATH.read_text(encoding="utf-8")
    assert "**Status:** Accepted" in content
    assert "**Version:**" in content
    assert "PR 0.6" in content


def test_adr_003_contains_required_sections():
    content = ADR_PATH.read_text(encoding="utf-8")
    required_sections = [
        "## 1. Modular-Monolith Strategy",
        "## 2. Domain Boundaries & Data Ownership",
        "## 3. Contracts",
        "## 4. Model-Provider Strategy",
        "## 5. Approval Boundaries",
        "## 6. Rejected Alternatives & Reasons",
    ]
    for section in required_sections:
        assert section in content, f"Missing section: {section}"


def test_adr_003_linked_implementations_exist():
    linked_paths = [
        "apps/control-plane/app/main.py",
        "packages/dscvrysrch/app.py",
        "packages/discovery_contracts/models.py",
        "packages/discovery_contracts/api_contracts.py",
        "packages/discovery_contracts/governance.py",
        "packages/network_orchestration/approval_queue.py",
        "workers/intelligence/model_routing.py",
    ]
    for rel_path in linked_paths:
        assert (REPO_ROOT / rel_path).exists(), f"Linked implementation missing: {rel_path}"
