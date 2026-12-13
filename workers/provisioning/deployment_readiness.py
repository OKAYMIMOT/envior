"""PR 15.1: Deployment readiness assessment.

Evidence-based, environment-specific readiness checks across configuration,
secrets, migrations, security, backups, observability, and rollback.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    SANDBOX = "sandbox"
    PRODUCTION = "production"


class CheckCategory(StrEnum):
    CONFIGURATION = "configuration"
    SECRETS = "secrets"
    MIGRATIONS = "migrations"
    SECURITY = "security"
    BACKUPS = "backups"
    OBSERVABILITY = "observability"
    ROLLBACK = "rollback"


class CheckStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    WARNING = "warning"
    SKIPPED = "skipped"


REQUIRED_CATEGORIES_BY_ENV: dict[Environment, set[CheckCategory]] = {
    Environment.LOCAL: {CheckCategory.CONFIGURATION},
    Environment.TEST: {
        CheckCategory.CONFIGURATION,
        CheckCategory.MIGRATIONS,
        CheckCategory.SECURITY,
    },
    Environment.SANDBOX: {
        CheckCategory.CONFIGURATION,
        CheckCategory.SECRETS,
        CheckCategory.MIGRATIONS,
        CheckCategory.SECURITY,
        CheckCategory.OBSERVABILITY,
    },
    Environment.PRODUCTION: set(CheckCategory),
}

_PLACEHOLDER_SECRET_VALUES = {"", "changeme", "default", "secret", "test", "dev", "placeholder"}


@dataclass(frozen=True)
class ReadinessCheckResult:
    category: CheckCategory
    name: str
    status: CheckStatus
    evidence: dict[str, Any]
    message: str
    required_for_env: bool


@dataclass(frozen=True)
class DeploymentReadinessReport:
    environment: Environment
    ready: bool
    checks: list[ReadinessCheckResult] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)
    missing_categories: list[str] = field(default_factory=list)


def _check_configuration(
    env: Environment, data: dict[str, Any] | None, required: bool
) -> ReadinessCheckResult:
    if data is None:
        return ReadinessCheckResult(
            category=CheckCategory.CONFIGURATION,
            name="configuration_check",
            status=CheckStatus.FAILED if required else CheckStatus.SKIPPED,
            evidence={"provided": False},
            message="Configuration evidence not provided.",
            required_for_env=required,
        )

    required_keys = data.get("required_keys", [])
    present_keys = set(data.get("present_keys", []))
    missing_keys = [k for k in required_keys if k not in present_keys]
    debug_enabled = bool(data.get("debug", False))

    if missing_keys:
        return ReadinessCheckResult(
            category=CheckCategory.CONFIGURATION,
            name="configuration_check",
            status=CheckStatus.FAILED,
            evidence={"missing_keys": missing_keys, "debug": debug_enabled},
            message=f"Missing required configuration keys: {', '.join(missing_keys)}.",
            required_for_env=required,
        )

    if env == Environment.PRODUCTION and debug_enabled:
        return ReadinessCheckResult(
            category=CheckCategory.CONFIGURATION,
            name="configuration_check",
            status=CheckStatus.FAILED,
            evidence={"missing_keys": [], "debug": True},
            message="Debug mode must be disabled in production.",
            required_for_env=required,
        )

    return ReadinessCheckResult(
        category=CheckCategory.CONFIGURATION,
        name="configuration_check",
        status=CheckStatus.PASSED,
        evidence={"checked_keys": len(required_keys), "debug": debug_enabled},
        message="Configuration verified.",
        required_for_env=required,
    )


def _check_secrets(
    env: Environment, data: dict[str, Any] | None, required: bool
) -> ReadinessCheckResult:
    if data is None:
        return ReadinessCheckResult(
            category=CheckCategory.SECRETS,
            name="secrets_check",
            status=CheckStatus.FAILED if required else CheckStatus.SKIPPED,
            evidence={"provided": False},
            message="Secrets evidence not provided.",
            required_for_env=required,
        )

    required_secrets = data.get("required_secrets", [])
    provided_secrets: dict[str, str] = data.get("provided_secrets", {})
    missing = [s for s in required_secrets if s not in provided_secrets or not provided_secrets[s]]

    if missing:
        return ReadinessCheckResult(
            category=CheckCategory.SECRETS,
            name="secrets_check",
            status=CheckStatus.FAILED,
            evidence={"missing_secrets": missing},
            message=f"Missing required secrets: {', '.join(missing)}.",
            required_for_env=required,
        )

    if env == Environment.PRODUCTION:
        weak = [
            k for k, v in provided_secrets.items()
            if str(v).strip().lower() in _PLACEHOLDER_SECRET_VALUES
        ]
        if weak:
            return ReadinessCheckResult(
                category=CheckCategory.SECRETS,
                name="secrets_check",
                status=CheckStatus.FAILED,
                evidence={"weak_secrets": weak},
                message=f"Placeholder or weak secrets detected for production: {', '.join(weak)}.",
                required_for_env=required,
            )

    return ReadinessCheckResult(
        category=CheckCategory.SECRETS,
        name="secrets_check",
        status=CheckStatus.PASSED,
        evidence={"verified_count": len(required_secrets)},
        message="Secrets verified.",
        required_for_env=required,
    )


def _check_migrations(
    env: Environment, data: dict[str, Any] | None, required: bool
) -> ReadinessCheckResult:
    if data is None:
        return ReadinessCheckResult(
            category=CheckCategory.MIGRATIONS,
            name="migrations_check",
            status=CheckStatus.FAILED if required else CheckStatus.SKIPPED,
            evidence={"provided": False},
            message="Migration evidence not provided.",
            required_for_env=required,
        )

    pending_count = int(data.get("pending_count", 0))
    applied_version = data.get("applied_version")

    if pending_count > 0:
        return ReadinessCheckResult(
            category=CheckCategory.MIGRATIONS,
            name="migrations_check",
            status=CheckStatus.FAILED,
            evidence={"pending_count": pending_count, "applied_version": applied_version},
            message=f"{pending_count} pending database migration(s) must be applied.",
            required_for_env=required,
        )

    if not applied_version:
        return ReadinessCheckResult(
            category=CheckCategory.MIGRATIONS,
            name="migrations_check",
            status=CheckStatus.FAILED,
            evidence={"pending_count": pending_count, "applied_version": applied_version},
            message="Applied migration version is missing.",
            required_for_env=required,
        )

    return ReadinessCheckResult(
        category=CheckCategory.MIGRATIONS,
        name="migrations_check",
        status=CheckStatus.PASSED,
        evidence={"pending_count": 0, "applied_version": applied_version},
        message="Database migrations are up to date.",
        required_for_env=required,
    )


def _check_security(
    env: Environment, data: dict[str, Any] | None, required: bool
) -> ReadinessCheckResult:
    if data is None:
        return ReadinessCheckResult(
            category=CheckCategory.SECURITY,
            name="security_check",
            status=CheckStatus.FAILED if required else CheckStatus.SKIPPED,
            evidence={"provided": False},
            message="Security scan evidence not provided.",
            required_for_env=required,
        )

    scan_passed = bool(data.get("scan_passed", False))
    critical = int(data.get("critical_findings", 0))
    high = int(data.get("high_findings", 0))

    if not scan_passed or critical > 0 or (env == Environment.PRODUCTION and high > 0):
        return ReadinessCheckResult(
            category=CheckCategory.SECURITY,
            name="security_check",
            status=CheckStatus.FAILED,
            evidence={
                "scan_passed": scan_passed,
                "critical_findings": critical,
                "high_findings": high,
            },
            message="Security gate failed due to scan status or unresolved findings.",
            required_for_env=required,
        )

    return ReadinessCheckResult(
        category=CheckCategory.SECURITY,
        name="security_check",
        status=CheckStatus.PASSED,
        evidence={"scan_passed": True, "critical_findings": critical, "high_findings": high},
        message="Security checks passed.",
        required_for_env=required,
    )


def _check_backups(
    env: Environment, data: dict[str, Any] | None, required: bool
) -> ReadinessCheckResult:
    if data is None:
        return ReadinessCheckResult(
            category=CheckCategory.BACKUPS,
            name="backups_check",
            status=CheckStatus.FAILED if required else CheckStatus.SKIPPED,
            evidence={"provided": False},
            message="Backup evidence not provided.",
            required_for_env=required,
        )

    verified = bool(data.get("verified", False))
    restore_tested = bool(data.get("restore_tested", False))

    if not verified or (env == Environment.PRODUCTION and not restore_tested):
        return ReadinessCheckResult(
            category=CheckCategory.BACKUPS,
            name="backups_check",
            status=CheckStatus.FAILED,
            evidence={"verified": verified, "restore_tested": restore_tested},
            message="Backup verification or restore test incomplete.",
            required_for_env=required,
        )

    return ReadinessCheckResult(
        category=CheckCategory.BACKUPS,
        name="backups_check",
        status=CheckStatus.PASSED,
        evidence={"verified": verified, "restore_tested": restore_tested},
        message="Backups verified.",
        required_for_env=required,
    )


def _check_observability(
    env: Environment, data: dict[str, Any] | None, required: bool
) -> ReadinessCheckResult:
    if data is None:
        return ReadinessCheckResult(
            category=CheckCategory.OBSERVABILITY,
            name="observability_check",
            status=CheckStatus.FAILED if required else CheckStatus.SKIPPED,
            evidence={"provided": False},
            message="Observability evidence not provided.",
            required_for_env=required,
        )

    health_endpoint = bool(data.get("health_endpoint", False))
    logging_configured = bool(data.get("logging_configured", False))
    metrics_enabled = bool(data.get("metrics_enabled", False))
    alerts_configured = bool(data.get("alerts_configured", False))

    if not (health_endpoint and logging_configured):
        return ReadinessCheckResult(
            category=CheckCategory.OBSERVABILITY,
            name="observability_check",
            status=CheckStatus.FAILED,
            evidence={
                "health_endpoint": health_endpoint,
                "logging_configured": logging_configured,
                "metrics_enabled": metrics_enabled,
                "alerts_configured": alerts_configured,
            },
            message="Health endpoint and logging must be configured.",
            required_for_env=required,
        )

    if env == Environment.PRODUCTION and not (metrics_enabled and alerts_configured):
        return ReadinessCheckResult(
            category=CheckCategory.OBSERVABILITY,
            name="observability_check",
            status=CheckStatus.FAILED,
            evidence={
                "health_endpoint": health_endpoint,
                "logging_configured": logging_configured,
                "metrics_enabled": metrics_enabled,
                "alerts_configured": alerts_configured,
            },
            message="Metrics and alerts must be enabled in production.",
            required_for_env=required,
        )

    return ReadinessCheckResult(
        category=CheckCategory.OBSERVABILITY,
        name="observability_check",
        status=CheckStatus.PASSED,
        evidence={
            "health_endpoint": health_endpoint,
            "logging_configured": logging_configured,
            "metrics_enabled": metrics_enabled,
            "alerts_configured": alerts_configured,
        },
        message="Observability verified.",
        required_for_env=required,
    )


def _check_rollback(
    env: Environment, data: dict[str, Any] | None, required: bool
) -> ReadinessCheckResult:
    if data is None:
        return ReadinessCheckResult(
            category=CheckCategory.ROLLBACK,
            name="rollback_check",
            status=CheckStatus.FAILED if required else CheckStatus.SKIPPED,
            evidence={"provided": False},
            message="Rollback evidence not provided.",
            required_for_env=required,
        )

    strategy_defined = bool(data.get("strategy_defined", False))
    previous_version_available = bool(data.get("previous_version_available", False))
    tested = bool(data.get("tested", False))

    if not (strategy_defined and previous_version_available) or (
        env == Environment.PRODUCTION and not tested
    ):
        return ReadinessCheckResult(
            category=CheckCategory.ROLLBACK,
            name="rollback_check",
            status=CheckStatus.FAILED,
            evidence={
                "strategy_defined": strategy_defined,
                "previous_version_available": previous_version_available,
                "tested": tested,
            },
            message="Rollback plan, artifact availability, or rollback test incomplete.",
            required_for_env=required,
        )

    return ReadinessCheckResult(
        category=CheckCategory.ROLLBACK,
        name="rollback_check",
        status=CheckStatus.PASSED,
        evidence={
            "strategy_defined": strategy_defined,
            "previous_version_available": previous_version_available,
            "tested": tested,
        },
        message="Rollback readiness verified.",
        required_for_env=required,
    )


def assess_deployment_readiness(
    environment: Environment | str,
    *,
    config: dict[str, Any] | None = None,
    secrets: dict[str, Any] | None = None,
    migrations: dict[str, Any] | None = None,
    security: dict[str, Any] | None = None,
    backups: dict[str, Any] | None = None,
    observability: dict[str, Any] | None = None,
    rollback: dict[str, Any] | None = None,
) -> DeploymentReadinessReport:
    """Assess deployment readiness for a target environment using concrete evidence."""
    env = environment if isinstance(environment, Environment) else Environment(environment)
    required_cats = REQUIRED_CATEGORIES_BY_ENV[env]

    checks = [
        _check_configuration(env, config, CheckCategory.CONFIGURATION in required_cats),
        _check_secrets(env, secrets, CheckCategory.SECRETS in required_cats),
        _check_migrations(env, migrations, CheckCategory.MIGRATIONS in required_cats),
        _check_security(env, security, CheckCategory.SECURITY in required_cats),
        _check_backups(env, backups, CheckCategory.BACKUPS in required_cats),
        _check_observability(env, observability, CheckCategory.OBSERVABILITY in required_cats),
        _check_rollback(env, rollback, CheckCategory.ROLLBACK in required_cats),
    ]

    summary = {status.value: 0 for status in CheckStatus}
    missing_categories: list[str] = []
    for check in checks:
        summary[check.status.value] += 1
        if check.required_for_env and check.status == CheckStatus.FAILED:
            missing_categories.append(check.category.value)

    ready = all(
        check.status == CheckStatus.PASSED
        for check in checks
        if check.required_for_env
    )

    return DeploymentReadinessReport(
        environment=env,
        ready=ready,
        checks=checks,
        summary=summary,
        missing_categories=missing_categories,
    )
