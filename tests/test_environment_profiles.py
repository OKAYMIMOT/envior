"""Unit tests for PR 15.2 — Environment profiles."""

import pytest

from workers.deployment.environment_profiles import (
    EnvironmentName,
    ProfileValidationError,
    compare_profiles,
    get_environment_profile,
    list_supported_environments,
)


def _valid_prod_overrides() -> dict:
    return {
        "database_url": "postgresql://prod-db.internal:5432/envior_prod",
        "secret_provider": "aws_secrets_manager",
        "allowed_origins": ["https://enviorlab.app"],
    }


def test_list_supported_environments() -> None:
    assert list_supported_environments() == [
        EnvironmentName.LOCAL,
        EnvironmentName.TEST,
        EnvironmentName.SANDBOX,
        EnvironmentName.PRODUCTION,
    ]


def test_non_production_profiles_have_explicit_differences() -> None:
    local = get_environment_profile("local")
    test = get_environment_profile(EnvironmentName.TEST)
    sandbox = get_environment_profile(EnvironmentName.SANDBOX)

    assert local.debug is True
    assert local.auth_required is False
    assert test.auth_required is True
    assert test.database_url == "sqlite:///:memory:"
    assert sandbox.debug is False
    assert sandbox.strict_tls is True
    assert sandbox.allow_mock_services is False

    diff = compare_profiles(local, sandbox)
    assert diff.base == EnvironmentName.LOCAL
    assert diff.target == EnvironmentName.SANDBOX
    assert "debug" in diff.differences
    assert diff.differences["debug"] == (True, False)
    assert "strict_tls" in diff.differences
    assert diff.differences["strict_tls"] == (False, True)


def test_production_profile_requires_explicit_settings() -> None:
    with pytest.raises(ProfileValidationError, match="cannot infer from development defaults"):
        get_environment_profile(EnvironmentName.PRODUCTION)

    with pytest.raises(ProfileValidationError, match="missing: secret_provider, allowed_origins"):
        get_environment_profile(
            EnvironmentName.PRODUCTION,
            {"database_url": "postgresql://prod-db.internal:5432/envior_prod"},
        )


def test_production_profile_rejects_dev_defaults_and_unsafe_flags() -> None:
    bad_db = _valid_prod_overrides()
    bad_db["database_url"] = "sqlite:///./envior_local.db"
    with pytest.raises(ProfileValidationError, match="database_url"):
        get_environment_profile("production", bad_db)

    bad_secret = _valid_prod_overrides()
    bad_secret["secret_provider"] = "dotenv"
    with pytest.raises(ProfileValidationError, match="secret_provider"):
        get_environment_profile("production", bad_secret)

    for unsafe_flag, unsafe_value in [
        ("debug", True),
        ("auth_required", False),
        ("allow_mock_services", True),
        ("strict_tls", False),
        ("require_approval", False),
    ]:
        overrides = _valid_prod_overrides()
        overrides[unsafe_flag] = unsafe_value
        with pytest.raises(ProfileValidationError, match=unsafe_flag):
            get_environment_profile("production", overrides)


def test_production_profile_valid() -> None:
    prod = get_environment_profile(EnvironmentName.PRODUCTION, _valid_prod_overrides())
    assert prod.name == EnvironmentName.PRODUCTION
    assert prod.debug is False
    assert prod.auth_required is True
    assert prod.allow_mock_services is False
    assert prod.strict_tls is True
    assert prod.require_approval is True
    assert prod.telemetry_enabled is True
