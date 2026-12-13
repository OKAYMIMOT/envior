"""Unit tests for PR 0.4 — Operational configuration audit."""

from __future__ import annotations

from pathlib import Path

from packages.dscvrysrch.config import DscvrySrchSettings


def test_dscvrysrch_local_defaults_require_no_paid_services(monkeypatch) -> None:
    """Local/sandbox settings should initialize cleanly with zero paid API keys."""
    monkeypatch.delenv("DISCOVERY_ENVIRONMENT", raising=False)
    settings = DscvrySrchSettings(_env_file=None)
    assert settings.environment == "local"
    assert settings.host == "127.0.0.1"
    assert settings.port == 8090


def test_dscvrysrch_separates_test_and_prod_environments() -> None:
    """Settings should cleanly distinguish test/local from prod."""
    test_settings = DscvrySrchSettings(_env_file=None, environment="test")
    prod_settings = DscvrySrchSettings(_env_file=None, environment="prod")
    assert test_settings.environment == "test"
    assert prod_settings.environment == "prod"
    assert test_settings.environment != prod_settings.environment


def test_pr_04_audit_doc_exists_and_has_required_sections() -> None:
    """PR 0.4 audit document must exist and cover required operational topics."""
    audit_path = Path("docs/discovery-network/PR-0.4-OPERATIONAL-CONFIGURATION-AUDIT.md")
    assert audit_path.exists()
    content = audit_path.read_text(encoding="utf-8")
    for heading in (
        "Environment Variables Inventory",
        "Secrets Handling",
        "Local/Test vs. Production Separation",
        "Unavailable or Paid Dependencies",
    ):
        assert heading in content
