"""PR 15.2 — Environment profiles.

Supports local, test, sandbox, and production profiles with explicit differences.
Production settings cannot be accidentally inferred from development defaults.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class EnvironmentName(StrEnum):
    """Supported deployment environment names."""

    LOCAL = "local"
    TEST = "test"
    SANDBOX = "sandbox"
    PRODUCTION = "production"


class ProfileValidationError(ValueError):
    """Raised when an environment profile is invalid or attempts unsafe inference."""


class EnvironmentProfile(BaseModel):
    """Explicit configuration profile for a target environment."""

    name: EnvironmentName
    debug: bool
    auth_required: bool
    allow_mock_services: bool
    strict_tls: bool
    require_approval: bool
    log_level: str
    database_url: str
    secret_provider: str
    allowed_origins: list[str] = Field(default_factory=list)
    max_concurrency: int = Field(ge=1)
    telemetry_enabled: bool


class ProfileDiff(BaseModel):
    """Explicit differences between two environment profiles."""

    base: EnvironmentName
    target: EnvironmentName
    differences: dict[str, tuple[Any, Any]]


_NON_PRODUCTION_DEFAULTS: dict[EnvironmentName, dict[str, Any]] = {
    EnvironmentName.LOCAL: {
        "debug": True,
        "auth_required": False,
        "allow_mock_services": True,
        "strict_tls": False,
        "require_approval": False,
        "log_level": "DEBUG",
        "database_url": "sqlite:///./envior_local.db",
        "secret_provider": "dotenv",
        "allowed_origins": ["http://localhost:3000", "http://127.0.0.1:3000"],
        "max_concurrency": 4,
        "telemetry_enabled": False,
    },
    EnvironmentName.TEST: {
        "debug": True,
        "auth_required": True,
        "allow_mock_services": True,
        "strict_tls": False,
        "require_approval": False,
        "log_level": "WARNING",
        "database_url": "sqlite:///:memory:",
        "secret_provider": "ephemeral_test",
        "allowed_origins": ["http://testserver"],
        "max_concurrency": 2,
        "telemetry_enabled": False,
    },
    EnvironmentName.SANDBOX: {
        "debug": False,
        "auth_required": True,
        "allow_mock_services": False,
        "strict_tls": True,
        "require_approval": False,
        "log_level": "INFO",
        "database_url": "postgresql://sandbox-db.internal:5432/envior_sandbox",
        "secret_provider": "vault_sandbox",
        "allowed_origins": ["https://sandbox.enviorlab.app"],
        "max_concurrency": 16,
        "telemetry_enabled": True,
    },
}

_REQUIRED_PRODUCTION_KEYS = (
    "database_url",
    "secret_provider",
    "allowed_origins",
)

_FORBIDDEN_PROD_DB_PREFIXES = ("sqlite://", "memory://")
_FORBIDDEN_PROD_SECRET_PROVIDERS = {"dotenv", "ephemeral_test", "local", "dev"}


def list_supported_environments() -> list[EnvironmentName]:
    """Return all supported environment names in promotion order."""
    return [
        EnvironmentName.LOCAL,
        EnvironmentName.TEST,
        EnvironmentName.SANDBOX,
        EnvironmentName.PRODUCTION,
    ]


def _validate_production_profile(overrides: dict[str, Any]) -> EnvironmentProfile:
    """Build and strictly validate a production profile without dev-default inference."""
    missing = [
        key for key in _REQUIRED_PRODUCTION_KEYS if key not in overrides or not overrides[key]
    ]
    if missing:
        raise ProfileValidationError(
            "Production profile requires explicit settings and cannot infer from development defaults; "
            f"missing: {', '.join(missing)}"
        )

    db_url = str(overrides["database_url"])
    if (
        db_url.startswith(_FORBIDDEN_PROD_DB_PREFIXES)
        or "localhost" in db_url
        or "127.0.0.1" in db_url
    ):
        raise ProfileValidationError(
            f"Production database_url cannot use local/in-memory development defaults: {db_url}"
        )

    secret_provider = str(overrides["secret_provider"])
    if secret_provider.lower() in _FORBIDDEN_PROD_SECRET_PROVIDERS:
        raise ProfileValidationError(
            f"Production secret_provider cannot use development provider: {secret_provider}"
        )

    if overrides.get("debug", False) is True:
        raise ProfileValidationError("Production profile must have debug=False.")
    if overrides.get("auth_required", True) is False:
        raise ProfileValidationError("Production profile must have auth_required=True.")
    if overrides.get("allow_mock_services", False) is True:
        raise ProfileValidationError("Production profile must have allow_mock_services=False.")
    if overrides.get("strict_tls", True) is False:
        raise ProfileValidationError("Production profile must have strict_tls=True.")
    if overrides.get("require_approval", True) is False:
        raise ProfileValidationError("Production profile must have require_approval=True.")

    return EnvironmentProfile(
        name=EnvironmentName.PRODUCTION,
        debug=False,
        auth_required=True,
        allow_mock_services=False,
        strict_tls=True,
        require_approval=True,
        log_level=str(overrides.get("log_level", "INFO")),
        database_url=db_url,
        secret_provider=secret_provider,
        allowed_origins=list(overrides["allowed_origins"]),
        max_concurrency=int(overrides.get("max_concurrency", 64)),
        telemetry_enabled=bool(overrides.get("telemetry_enabled", True)),
    )


def get_environment_profile(
    env: EnvironmentName | str,
    overrides: dict[str, Any] | None = None,
) -> EnvironmentProfile:
    """Resolve an explicit environment profile.

    Non-production environments (`local`, `test`, `sandbox`) have explicit baseline
    defaults. `production` has no development defaults and requires explicit settings.
    """
    env_name = EnvironmentName(env)
    merged_overrides = dict(overrides or {})

    if env_name == EnvironmentName.PRODUCTION:
        return _validate_production_profile(merged_overrides)

    base = dict(_NON_PRODUCTION_DEFAULTS[env_name])
    base.update(merged_overrides)
    return EnvironmentProfile(name=env_name, **base)


def compare_profiles(
    base: EnvironmentProfile,
    target: EnvironmentProfile,
) -> ProfileDiff:
    """Return explicit field-level differences between two environment profiles."""
    base_data = base.model_dump()
    target_data = target.model_dump()
    differences: dict[str, tuple[Any, Any]] = {}

    for field in base_data:
        if field == "name":
            continue
        if base_data[field] != target_data[field]:
            differences[field] = (base_data[field], target_data[field])

    return ProfileDiff(
        base=base.name,
        target=target.name,
        differences=differences,
    )
