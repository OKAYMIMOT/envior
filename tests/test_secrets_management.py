"""Unit tests for PR 21.4 — Secrets management."""

from __future__ import annotations

import pytest

from workers.security.secrets_management import (
    SecretAccessDeniedError,
    SecretLeakageError,
    SecretScope,
    SecretVault,
)


def _make_vault() -> SecretVault:
    vault = SecretVault()
    vault.register_secret("DB_PASSWORD", "super-secret-db-pass-99")
    vault.register_secret("STRIPE_KEY", "sk-test1234567890abcdef1234")
    vault.register_secret(
        "LOG_ONLY_TOKEN",
        "log-token-xyz",
        allowed_scopes=frozenset({SecretScope.LOG}),
    )
    return vault


def test_register_secret_rejects_empty() -> None:
    vault = SecretVault()
    with pytest.raises(ValueError):
        vault.register_secret("", "value")
    with pytest.raises(ValueError):
        vault.register_secret("NAME", "")


def test_inject_into_env_requires_server_authorization() -> None:
    vault = _make_vault()
    with pytest.raises(SecretAccessDeniedError):
        vault.inject_into_env(["DB_PASSWORD"], actor_authorized=False)


def test_inject_into_env_rejects_unknown_or_disallowed_scope() -> None:
    vault = _make_vault()
    with pytest.raises(SecretAccessDeniedError):
        vault.inject_into_env(["NON_EXISTENT"], actor_authorized=True)
    with pytest.raises(SecretAccessDeniedError):
        vault.inject_into_env(["LOG_ONLY_TOKEN"], actor_authorized=True)


def test_inject_into_env_succeeds_without_mutating_base_env() -> None:
    vault = _make_vault()
    base = {"PATH": "/usr/bin"}
    env = vault.inject_into_env(
        ["DB_PASSWORD", "STRIPE_KEY"], base_env=base, actor_authorized=True
    )
    assert env["DB_PASSWORD"] == "super-secret-db-pass-99"
    assert env["STRIPE_KEY"] == "sk-test1234567890abcdef1234"
    assert env["PATH"] == "/usr/bin"
    assert "DB_PASSWORD" not in base


def test_redact_text_across_prompts_logs_artifacts_and_exports() -> None:
    vault = _make_vault()
    raw = (
        "Connecting with super-secret-db-pass-99 and "
        "Bearer my-jwt-token.123 and ghp_abcdefghijklmnopqrstuvwx"
    )
    for fn in (
        vault.sanitize_prompt,
        vault.sanitize_log,
        vault.sanitize_artifact,
        vault.sanitize_export,
    ):
        cleaned = fn(raw)
        assert "super-secret-db-pass-99" not in cleaned
        assert "my-jwt-token.123" not in cleaned
        assert "ghp_abcdefghijklmnopqrstuvwx" not in cleaned
        assert "[REDACTED]" in cleaned


def test_sanitize_dict_nested() -> None:
    vault = _make_vault()
    payload = {
        "user": "alice",
        "credentials": {
            "db": "super-secret-db-pass-99",
            "keys": ["AKIAIOSFODNN7EXAMPLE", "safe-value"],
        },
    }
    cleaned = vault.sanitize_dict(payload)
    assert cleaned["user"] == "alice"
    assert cleaned["credentials"]["db"] == "[REDACTED]"
    assert cleaned["credentials"]["keys"] == ["[REDACTED]", "safe-value"]


def test_assert_no_secret_leak_blocks_disallowed_scopes() -> None:
    vault = _make_vault()
    for scope in (
        SecretScope.PROMPT,
        SecretScope.LOG,
        SecretScope.ARTIFACT,
        SecretScope.EXPORT,
    ):
        with pytest.raises(SecretLeakageError):
            vault.assert_no_secret_leak("leaked: super-secret-db-pass-99", scope)
        with pytest.raises(SecretLeakageError):
            vault.assert_no_secret_leak("token=sk-1234567890abcdef1234", scope)

    # Execution scope is allowed
    vault.assert_no_secret_leak("super-secret-db-pass-99", SecretScope.EXECUTION)
