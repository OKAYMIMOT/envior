"""PR 0.6 — Architecture decision record set (ADR-003) verification tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.discovery_contracts.governance import (
    ConnectorOperation,
    ConnectorPermissionPolicy,
    DataClassification,
)
from packages.network_orchestration.approval_queue import (
    ActionCategory,
    ActorType,
    ApprovalBypassError,
    ApprovalToken,
)
from workers.intelligence.model_routing import (
    ALLOWED_PLANNING_MODEL,
    ALLOWED_TASK_MODEL,
    select_allowed_model,
    validate_remote_model,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGES_DIR = REPO_ROOT / "packages"
ADR_PATH = REPO_ROOT / "docs" / "discovery-network" / "ADR-003-ARCHITECTURE-DECISION-RECORD-SET.md"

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


def test_adr_003_exists_and_is_versioned() -> None:
    assert ADR_PATH.is_file(), f"Missing {ADR_PATH}"
    content = ADR_PATH.read_text(encoding="utf-8")
    assert "**Status:** Accepted" in content
    assert "**Version:**" in content
    assert "PR 0.6" in content


def test_adr_003_contains_required_sections() -> None:
    content = ADR_PATH.read_text(encoding="utf-8")
    required_sections = [
        "## 1. Modular-Monolith Strategy",
        "## 2. Domain Boundaries & Data Ownership",
        "## 3. Contracts",
        "## 4. Model-Provider Strategy",
        "## 5. Approval Boundaries",
        "## 6. Rejected Alternatives & Reasons",
        "## 7. Architecture Decision Record Index",
    ]
    for section in required_sections:
        assert section in content, f"Missing section: {section}"


def test_adr_003_linked_implementations_and_related_adrs_exist() -> None:
    linked_paths = [
        "apps/control-plane/app/main.py",
        "packages/dscvrysrch/app.py",
        "packages/discovery_contracts/models.py",
        "packages/discovery_contracts/api_contracts.py",
        "packages/discovery_contracts/governance.py",
        "packages/discovery_contracts/benchmarks.py",
        "packages/network_orchestration/approval_queue.py",
        "workers/intelligence/model_routing.py",
        "docs/decisions/0001-aws-multi-account-and-ecs.md",
        "docs/decisions/ADR-001-cli-api-first.md",
        "docs/discovery-network/ADR-001-DISCOVERY-NETWORK-ARCHITECTURE.md",
        "docs/discovery-network/ADR-002-ARCHITECTURE-AND-CONTRACT-RECONCILIATION.md",
    ]
    for rel_path in linked_paths:
        assert (REPO_ROOT / rel_path).exists(), f"Linked artifact missing: {rel_path}"


def test_adr_003_accounts_for_every_top_level_package() -> None:
    content = ADR_PATH.read_text(encoding="utf-8")
    discovered = sorted(
        p.name
        for p in PACKAGES_DIR.iterdir()
        if p.is_dir() and not p.name.startswith(("__", "."))
    )
    missing = [pkg for pkg in discovered if pkg not in content]
    assert not missing, f"Packages missing from ADR-003 domain ownership table: {missing}"


def test_adr_003_documents_all_l3_reusable_capabilities() -> None:
    content = ADR_PATH.read_text(encoding="utf-8")
    missing = [cap for cap in L3_REUSABLE_CAPABILITIES if cap not in content]
    assert not missing, f"L3 reusable capabilities missing from ADR-003: {missing}"


def test_adr_003_model_policy_matches_runtime_implementation() -> None:
    content = ADR_PATH.read_text(encoding="utf-8")
    assert ALLOWED_PLANNING_MODEL in content
    assert ALLOWED_TASK_MODEL in content
    assert select_allowed_model("architecture", tier="advanced_reasoning") == ALLOWED_PLANNING_MODEL
    assert select_allowed_model("coding", tier="advanced_reasoning") == ALLOWED_TASK_MODEL
    assert select_allowed_model("analysis", tier="local_intelligence") == "local-ollama"
    with pytest.raises(ValueError, match="not allowed"):
        validate_remote_model("unapproved-remote-model")


def test_adr_003_approval_boundaries_match_runtime_implementation() -> None:
    content = ADR_PATH.read_text(encoding="utf-8")
    for category in ActionCategory:
        assert category.value in content, f"Missing ActionCategory in ADR-003: {category.value}"
    assert ActorType.HUMAN.value == "human"
    assert issubclass(ApprovalBypassError, PermissionError)
    assert ApprovalToken is not None

    policy = ConnectorPermissionPolicy(
        connector_id="adr-check",
        allowed_classifications=[DataClassification.PERSONAL_SENSITIVE],
        allow_model_inference=True,
    )
    allowed, _ = policy.check_action(
        DataClassification.PERSONAL_SENSITIVE,
        ConnectorOperation.MODEL_INFERENCE,
    )
    assert allowed is False


def test_adr_003_records_rejected_alternatives() -> None:
    content = ADR_PATH.read_text(encoding="utf-8")
    expected_alternatives = [
        "Immediate Microservices Split",
        "Shared Mutable Database Across Systems",
        "Unrestricted Remote Model Selection",
        "Prompt-Only Safety & Approval Gates",
        "Rebuilding Existing L3 Capabilities",
        "Duplicating ENVIOR Pipelines in Discovery",
    ]
    for alt in expected_alternatives:
        assert alt in content, f"Missing rejected alternative: {alt}"
