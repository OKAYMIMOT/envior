"""PR 1.19 (9.1): Environment separation, startup validation, secret redaction, and operator runbook."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

VALID_ENVIRONMENTS = ("development", "demo", "staging", "production")

FORBIDDEN_PROD_SECRETS = {
    "",
    "dev-secret",
    "dev-secret-key",
    "changeme",
    "secret",
    "test-secret",
    "harborlight-dev",
    "placeholder",
    "default",
}

SENSITIVE_KEY_PATTERNS = (
    "secret",
    "password",
    "token",
    "api_key",
    "apikey",
    "private_key",
    "credential",
    "auth",
)

LEAST_PRIVILEGE_ROLES = {"app_rw", "least_privilege", "scoped_rw", "pantry_app"}
FORBIDDEN_PRIVILEGED_ROLES = {"superuser", "postgres", "root", "admin", "owner", "sa"}


@dataclass(frozen=True)
class EnvironmentConfig:
    """Typed runtime configuration for Harborlight Big Bear."""

    env: str = "development"
    database_url: str = "sqlite:///./harborlight_dev.db"
    secret_key: str = "dev-secret-key"
    debug: bool = True
    tls_enabled: bool = False
    session_cookie_secure: bool = False
    session_cookie_httponly: bool = True
    session_cookie_samesite: str = "lax"
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1")
    db_role_mode: str = "app_rw"
    object_storage_role_mode: str = "scoped_rw"
    demo_data_isolated: bool = True
    dependency_pin_policy: str = "pinned-lockfile"
    extra_secrets: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "EnvironmentConfig":
        source = os.environ if environ is None else environ
        env = source.get("HARBORLIGHT_ENV", "development").strip().lower()
        hosts_raw = source.get("HARBORLIGHT_ALLOWED_HOSTS", "localhost,127.0.0.1")
        allowed_hosts = tuple(h.strip() for h in hosts_raw.split(",") if h.strip())

        def _bool(key: str, default: bool) -> bool:
            raw = source.get(key)
            if raw is None:
                return default
            return raw.strip().lower() in {"1", "true", "yes", "on"}

        extra: dict[str, str] = {}
        for k, v in source.items():
            if k.startswith("HARBORLIGHT_") and any(
                pat in k.lower() for pat in SENSITIVE_KEY_PATTERNS
            ):
                if k != "HARBORLIGHT_SECRET_KEY":
                    extra[k] = v

        is_prod = env == "production"
        return cls(
            env=env,
            database_url=source.get(
                "HARBORLIGHT_DATABASE_URL",
                "" if is_prod else "sqlite:///./harborlight_dev.db",
            ).strip(),
            secret_key=source.get(
                "HARBORLIGHT_SECRET_KEY",
                "" if is_prod else "dev-secret-key",
            ).strip(),
            debug=_bool("HARBORLIGHT_DEBUG", not is_prod),
            tls_enabled=_bool("HARBORLIGHT_TLS_ENABLED", is_prod),
            session_cookie_secure=_bool("HARBORLIGHT_SESSION_COOKIE_SECURE", is_prod),
            session_cookie_httponly=_bool("HARBORLIGHT_SESSION_COOKIE_HTTPONLY", True),
            session_cookie_samesite=source.get(
                "HARBORLIGHT_SESSION_COOKIE_SAMESITE", "lax"
            )
            .strip()
            .lower(),
            allowed_hosts=allowed_hosts,
            db_role_mode=source.get("HARBORLIGHT_DB_ROLE_MODE", "app_rw")
            .strip()
            .lower(),
            object_storage_role_mode=source.get(
                "HARBORLIGHT_OBJECT_STORAGE_ROLE_MODE", "scoped_rw"
            )
            .strip()
            .lower(),
            demo_data_isolated=_bool("HARBORLIGHT_DEMO_DATA_ISOLATED", True),
            dependency_pin_policy=source.get(
                "HARBORLIGHT_DEPENDENCY_PIN_POLICY", "pinned-lockfile"
            ).strip(),
            extra_secrets=extra,
        )


@dataclass
class ValidationResult:
    """Outcome of startup environment validation."""

    valid: bool
    env: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    redacted_config: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "env": self.env,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "redacted_config": dict(self.redacted_config),
        }


def redact_database_url(url: str) -> str:
    """Redact credentials embedded in a database URL."""
    if not url:
        return ""
    try:
        parts = urlsplit(url)
        if parts.password or parts.username:
            host = parts.hostname or ""
            port = f":{parts.port}" if parts.port else ""
            user = parts.username or ""
            netloc = f"{user}:***REDACTED***@{host}{port}" if user else f"***REDACTED***@{host}{port}"
            return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    except ValueError:
        return "***REDACTED***"
    return url


def redact_config_for_diagnostics(config: EnvironmentConfig) -> dict[str, Any]:
    """Return a safe, secret-free diagnostic view of the configuration."""
    return {
        "env": config.env,
        "database_url": redact_database_url(config.database_url),
        "secret_key": "***REDACTED***" if config.secret_key else "(unset)",
        "secret_key_length": len(config.secret_key),
        "debug": config.debug,
        "tls_enabled": config.tls_enabled,
        "session_cookie_secure": config.session_cookie_secure,
        "session_cookie_httponly": config.session_cookie_httponly,
        "session_cookie_samesite": config.session_cookie_samesite,
        "allowed_hosts": list(config.allowed_hosts),
        "db_role_mode": config.db_role_mode,
        "object_storage_role_mode": config.object_storage_role_mode,
        "demo_data_isolated": config.demo_data_isolated,
        "dependency_pin_policy": config.dependency_pin_policy,
        "extra_secrets": {k: "***REDACTED***" for k in sorted(config.extra_secrets)},
    }


def validate_environment_config(config: EnvironmentConfig) -> ValidationResult:
    """Validate environment separation, startup requirements, and production guardrails."""
    errors: list[str] = []
    warnings: list[str] = []

    if config.env not in VALID_ENVIRONMENTS:
        errors.append(
            f"Unsupported HARBORLIGHT_ENV '{config.env}'. Must be one of: {', '.join(VALID_ENVIRONMENTS)}."
        )

    if not config.database_url:
        errors.append("HARBORLIGHT_DATABASE_URL is required.")

    if not config.secret_key:
        errors.append("HARBORLIGHT_SECRET_KEY is required.")

    if not config.session_cookie_httponly:
        errors.append("HARBORLIGHT_SESSION_COOKIE_HTTPONLY must be enabled.")

    if config.session_cookie_samesite not in {"lax", "strict"}:
        errors.append(
            "HARBORLIGHT_SESSION_COOKIE_SAMESITE must be 'lax' or 'strict'."
        )

    if config.db_role_mode in FORBIDDEN_PRIVILEGED_ROLES:
        errors.append(
            f"Database role '{config.db_role_mode}' violates least-privilege policy."
        )

    if config.object_storage_role_mode in FORBIDDEN_PRIVILEGED_ROLES:
        errors.append(
            f"Object storage role '{config.object_storage_role_mode}' violates least-privilege policy."
        )

    if config.env == "production":
        if config.debug:
            errors.append("HARBORLIGHT_DEBUG must be false in production.")
        if not config.tls_enabled:
            errors.append("HARBORLIGHT_TLS_ENABLED must be true in production.")
        if not config.session_cookie_secure:
            errors.append(
                "HARBORLIGHT_SESSION_COOKIE_SECURE must be true in production."
            )
        if (
            config.secret_key.lower() in FORBIDDEN_PROD_SECRETS
            or len(config.secret_key) < 32
        ):
            errors.append(
                "HARBORLIGHT_SECRET_KEY must be a managed secret of at least 32 characters and not a development default in production."
            )
        if config.database_url.lower().startswith("sqlite"):
            errors.append(
                "SQLite database URLs are rejected in production; use PostgreSQL."
            )
        elif not re.match(r"^postgres(ql)?(\+\w+)?://", config.database_url.lower()):
            errors.append(
                "Production HARBORLIGHT_DATABASE_URL must use a PostgreSQL scheme."
            )
        if not config.allowed_hosts or "*" in config.allowed_hosts:
            errors.append(
                "HARBORLIGHT_ALLOWED_HOSTS must explicitly list hostnames without wildcards in production."
            )
        if any(h in {"localhost", "127.0.0.1"} for h in config.allowed_hosts):
            warnings.append(
                "Production allowed_hosts contains localhost/127.0.0.1; remove unless required for local reverse-proxy health checks."
            )
        if config.db_role_mode not in LEAST_PRIVILEGE_ROLES:
            errors.append(
                f"Production db_role_mode '{config.db_role_mode}' must be a least-privilege role ({', '.join(sorted(LEAST_PRIVILEGE_ROLES))})."
            )
        if config.object_storage_role_mode not in LEAST_PRIVILEGE_ROLES:
            errors.append(
                f"Production object_storage_role_mode '{config.object_storage_role_mode}' must be a least-privilege role ({', '.join(sorted(LEAST_PRIVILEGE_ROLES))})."
            )
    elif config.env in {"demo", "staging"}:
        if not config.demo_data_isolated:
            errors.append(
                "Demo/staging environments must enforce HARBORLIGHT_DEMO_DATA_ISOLATED=true."
            )
        if "prod" in config.database_url.lower():
            errors.append(
                "Demo/staging HARBORLIGHT_DATABASE_URL must not reference production databases."
            )
        if not config.tls_enabled:
            warnings.append(
                "TLS is disabled in demo/staging; enable TLS before external access."
            )
    elif config.env == "development":
        if config.secret_key.lower() in FORBIDDEN_PROD_SECRETS:
            warnings.append(
                "Development default secret key in use (acceptable locally, rejected in production)."
            )

    return ValidationResult(
        valid=len(errors) == 0,
        env=config.env,
        errors=errors,
        warnings=warnings,
        redacted_config=redact_config_for_diagnostics(config),
    )


def get_supported_platforms() -> dict[str, Any]:
    """Return supported OS, runtime, database, browser versions, and dependency policy."""
    return {
        "operating_systems": [
            {"name": "Ubuntu LTS", "versions": "22.04+, 24.04+", "role": "production/staging"},
            {"name": "Debian Stable", "versions": "12+", "role": "production/container"},
            {"name": "Windows / macOS", "versions": "Windows 11 / macOS 14+", "role": "local development"},
        ],
        "runtime": {
            "python": ">=3.11,<3.14",
            "asgi_server": "uvicorn>=0.30,<1.0",
            "framework": "fastapi>=0.115,<1.0",
        },
        "database": {
            "production": "PostgreSQL 15+ (least-privilege app_rw role, TLS required)",
            "staging_demo": "PostgreSQL 15+ (isolated demo/staging database)",
            "development": "SQLite 3.40+ or local PostgreSQL 15+",
        },
        "browsers": [
            {"name": "Google Chrome / Chromium", "support": "Latest 2 major versions"},
            {"name": "Microsoft Edge", "support": "Latest 2 major versions"},
            {"name": "Mozilla Firefox", "support": "Latest 2 major / ESR versions"},
            {"name": "Apple Safari", "support": "Latest 2 major versions (macOS/iOS)"},
        ],
        "dependency_policy": {
            "pinning": "All production dependencies pinned in lockfile/requirements with hashes reviewed before upgrade.",
            "upgrade_cadence": "Monthly security review; immediate patch for High/Critical CVEs.",
            "verification": "Run pytest, ruff, and Bandit security checks on exact upgrade commit before deployment.",
        },
    }


def get_operator_runbook() -> dict[str, Any]:
    """Return structured operator runbook for install, lifecycle, migrations, rollback, and support."""
    return {
        "service": "harborlight-big-bear-production",
        "steps": {
            "install": [
                "Verify Python >=3.11 and PostgreSQL 15+ connectivity.",
                "Create isolated virtual environment: python -m venv .venv",
                "Install pinned dependencies from lockfile/pyproject.",
                "Configure environment variables via managed secret store (never commit .env to Git).",
                "Run startup validation via POST /api/v1/environment/validate or CLI check.",
            ],
            "start": [
                "Activate virtual environment and export managed environment variables.",
                "Start ASGI server: uvicorn app.main:app --host 0.0.0.0 --port 8000",
                "Verify GET /health returns 200 OK and GET /api/v1/environment/readiness returns ready.",
            ],
            "stop": [
                "Send SIGTERM to uvicorn process for graceful request draining.",
                "Confirm zero active connections before halting dependent services.",
            ],
            "restart": [
                "Execute stop procedure, verify configuration validation, then execute start procedure.",
                "Confirm readiness endpoint transitions to ready.",
            ],
            "health_checks": [
                "Liveness: GET /health (process alive)",
                "Readiness: GET /api/v1/environment/readiness (config valid, dependencies ready)",
                "Security gate: GET /api/v1/ci/security",
            ],
            "migrations": [
                "Take verified database backup before running schema migrations.",
                "Apply forward migrations in maintenance window or zero-downtime compatible step.",
                "Verify schema version and run smoke tests.",
            ],
            "rollback": [
                "Stop new application version and redeploy previous known-good release commit SHA.",
                "If schema migration was applied, run tested downgrade or restore pre-migration backup.",
                "Verify GET /health and GET /api/v1/environment/readiness after rollback.",
            ],
            "support": [
                "Collect redacted diagnostics from GET /api/v1/environment/profile (never export raw secrets).",
                "Escalate operational incidents to designated Big Bear Pantry Operations Lead and Envior maintainer.",
            ],
        },
    }


def evaluate_readiness(config: EnvironmentConfig | None = None) -> dict[str, Any]:
    """Evaluate service readiness based on active environment validation."""
    active_config = config if config is not None else EnvironmentConfig.from_env()
    validation = validate_environment_config(active_config)
    return {
        "status": "ready" if validation.valid else "not_ready",
        "liveness": "ok",
        "env": active_config.env,
        "checks": {
            "config_valid": validation.valid,
            "tls_enforced": active_config.tls_enabled,
            "cookie_secure": active_config.session_cookie_secure,
            "least_privilege_db": active_config.db_role_mode not in FORBIDDEN_PRIVILEGED_ROLES,
            "least_privilege_storage": active_config.object_storage_role_mode not in FORBIDDEN_PRIVILEGED_ROLES,
        },
        "errors": validation.errors,
        "warnings": validation.warnings,
        "redacted_config": validation.redacted_config,
    }
