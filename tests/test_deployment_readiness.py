"""Unit tests for PR 15.1 — Deployment readiness assessment."""

from workers.provisioning.deployment_readiness import (
    CheckCategory,
    CheckStatus,
    Environment,
    assess_deployment_readiness,
)


def _full_passing_evidence() -> dict:
    return {
        "config": {
            "required_keys": ["DATABASE_URL", "APP_ENV"],
            "present_keys": ["DATABASE_URL", "APP_ENV"],
            "debug": False,
        },
        "secrets": {
            "required_secrets": ["JWT_SECRET"],
            "provided_secrets": {"JWT_SECRET": "prod-strong-random-value-99"},
        },
        "migrations": {"pending_count": 0, "applied_version": "20261213_001"},
        "security": {"scan_passed": True, "critical_findings": 0, "high_findings": 0},
        "backups": {"verified": True, "restore_tested": True},
        "observability": {
            "health_endpoint": True,
            "logging_configured": True,
            "metrics_enabled": True,
            "alerts_configured": True,
        },
        "rollback": {"strategy_defined": True, "previous_version_available": True, "tested": True},
    }


def test_production_ready_with_full_evidence():
    report = assess_deployment_readiness(Environment.PRODUCTION, **_full_passing_evidence())
    assert report.ready is True
    assert report.environment == Environment.PRODUCTION
    assert report.summary[CheckStatus.PASSED.value] == 7
    assert report.missing_categories == []


def test_local_ready_with_only_configuration():
    report = assess_deployment_readiness(
        Environment.LOCAL,
        config={"required_keys": ["APP_ENV"], "present_keys": ["APP_ENV"], "debug": True},
    )
    assert report.ready is True
    assert report.summary[CheckStatus.PASSED.value] == 1
    assert report.summary[CheckStatus.SKIPPED.value] == 6


def test_production_fails_if_debug_enabled():
    evidence = _full_passing_evidence()
    evidence["config"]["debug"] = True
    report = assess_deployment_readiness("production", **evidence)
    assert report.ready is False
    assert CheckCategory.CONFIGURATION.value in report.missing_categories


def test_production_fails_with_placeholder_secret():
    evidence = _full_passing_evidence()
    evidence["secrets"]["provided_secrets"]["JWT_SECRET"] = "changeme"
    report = assess_deployment_readiness(Environment.PRODUCTION, **evidence)
    assert report.ready is False
    assert CheckCategory.SECRETS.value in report.missing_categories


def test_production_fails_on_pending_migrations_and_high_findings():
    evidence = _full_passing_evidence()
    evidence["migrations"]["pending_count"] = 2
    evidence["security"]["high_findings"] = 1
    report = assess_deployment_readiness(Environment.PRODUCTION, **evidence)
    assert report.ready is False
    assert set(report.missing_categories) == {
        CheckCategory.MIGRATIONS.value,
        CheckCategory.SECURITY.value,
    }


def test_production_requires_restore_tested_alerts_and_rollback_tested():
    evidence = _full_passing_evidence()
    evidence["backups"]["restore_tested"] = False
    evidence["observability"]["alerts_configured"] = False
    evidence["rollback"]["tested"] = False
    report = assess_deployment_readiness(Environment.PRODUCTION, **evidence)
    assert report.ready is False
    assert set(report.missing_categories) == {
        CheckCategory.BACKUPS.value,
        CheckCategory.OBSERVABILITY.value,
        CheckCategory.ROLLBACK.value,
    }


def test_sandbox_allows_optional_backups_and_rollback():
    evidence = _full_passing_evidence()
    del evidence["backups"]
    del evidence["rollback"]
    report = assess_deployment_readiness(Environment.SANDBOX, **evidence)
    assert report.ready is True
    assert report.summary[CheckStatus.PASSED.value] == 5
    assert report.summary[CheckStatus.SKIPPED.value] == 2
