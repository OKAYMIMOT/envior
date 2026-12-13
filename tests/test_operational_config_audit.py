"""Unit tests for PR 0.4 — Operational configuration audit."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from packages.dscvrysrch.config import DscvrySrchSettings
from workers.deployment.environment_profiles import (
    EnvironmentName,
    ProfileValidationError,
    compare_profiles,
    get_environment_profile,
)
from workers.intelligence.model_routing import (
    ALLOWED_PLANNING_MODEL,
    ALLOWED_TASK_MODEL,
    redact_secrets,
    select_allowed_model,
    validate_remote_model,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
AUDIT_DOC_PATH = (
    REPO_ROOT / "docs" / "discovery-network" / "PR-0.4-OPERATIONAL-CONFIGURATION-AUDIT.md"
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
    assert AUDIT_DOC_PATH.exists()
    content = AUDIT_DOC_PATH.read_text(encoding="utf-8")
    for heading in (
        "Environment Variables Inventory",
        "Secrets Handling",
        "Local/Test vs. Production Separation",
        "Unavailable/Paid Dependencies",
    ):
        assert heading in content


def test_pr_04_audit_doc_covers_all_l3_capabilities_and_key_env_vars() -> None:
    """PR 0.4 audit must account for all L3-verified capabilities and key operational env vars."""
    content = AUDIT_DOC_PATH.read_text(encoding="utf-8")
    missing_caps = [cap for cap in L3_REUSABLE_CAPABILITIES if cap not in content]
    assert not missing_caps, f"L3 capabilities missing from PR 0.4 audit: {missing_caps}"

    for env_var in (
        "DATABASE_URL",
        "ENVIOR_AUTH_MODE",
        "ENVIOR_BUILDER_DRY_RUN",
        "OLLAMA_HOST",
        "GEMINI_API_KEY",
        "DISCOVERY_ENVIRONMENT",
    ):
        assert env_var in content, f"Expected env var {env_var} in PR 0.4 audit"


def test_gitignore_protects_secrets_and_no_env_files_tracked() -> None:
    """Secret patterns must be gitignored and no .env files may be tracked in git."""
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (".env", ".env.*", "*.pem", "*.key"):
        assert pattern in gitignore

    tracked = subprocess.check_output(
        ["git", "ls-files"],
        cwd=REPO_ROOT,
        text=True,
    ).splitlines()
    secret_files = [
        path
        for path in tracked
        if Path(path).name == ".env"
        or (Path(path).name.startswith(".env.") and Path(path).name != ".env.example")
        or path.endswith((".pem", ".key"))
    ]
    assert not secret_files, f"Tracked secret files found: {secret_files}"


def test_environment_profiles_enforce_local_test_vs_production_separation() -> None:
    """Production profile must never infer dev defaults and differs explicitly from local/test."""
    local_profile = get_environment_profile(EnvironmentName.LOCAL)
    test_profile = get_environment_profile(EnvironmentName.TEST)
    assert local_profile.database_url.startswith("sqlite://")
    assert test_profile.database_url == "sqlite:///:memory:"

    with pytest.raises(ProfileValidationError):
        get_environment_profile(EnvironmentName.PRODUCTION)

    with pytest.raises(ProfileValidationError):
        get_environment_profile(
            EnvironmentName.PRODUCTION,
            {
                "database_url": "sqlite:///./local.db",
                "secret_provider": "aws_secrets_manager",
                "allowed_origins": ["https://enviorlab.app"],
            },
        )

    prod_profile = get_environment_profile(
        EnvironmentName.PRODUCTION,
        {
            "database_url": "postgresql://prod-db.internal:5432/envior",
            "secret_provider": "aws_secrets_manager",
            "allowed_origins": ["https://enviorlab.app"],
        },
    )
    diff = compare_profiles(local_profile, prod_profile)
    assert "database_url" in diff.differences
    assert "secret_provider" in diff.differences
    assert prod_profile.auth_required is True
    assert prod_profile.debug is False


def test_model_routing_and_secret_redaction_policies() -> None:
    """Model policy allows only Neon Low, Hydrogen Low, and local Ollama; secrets are redacted."""
    assert select_allowed_model("planning", tier="advanced_reasoning") == ALLOWED_PLANNING_MODEL
    assert select_allowed_model("coding", tier="advanced_reasoning") == ALLOWED_TASK_MODEL
    assert select_allowed_model("summarize", tier="local_intelligence") == "local-ollama"
    assert validate_remote_model(ALLOWED_PLANNING_MODEL) == ALLOWED_PLANNING_MODEL

    with pytest.raises(ValueError, match="not allowed"):
        validate_remote_model("gpt-4o")

    redacted, changed = redact_secrets("token=supersecret123 sk-abcdefghijklmnop")
    assert changed is True
    assert "supersecret123" not in redacted
    assert "sk-abcdefghijklmnop" not in redacted
