"""Unit and API tests for PR 1.19 (9.1): Environment and installation."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.environment_install import (
    EnvironmentConfig,
    evaluate_readiness,
    redact_config_for_diagnostics,
    redact_database_url,
    validate_environment_config,
)
from app.main import create_app


def _make_client() -> TestClient:
    return TestClient(create_app())


def test_development_config_is_valid_with_warning() -> None:
    cfg = EnvironmentConfig.from_env({"HARBORLIGHT_ENV": "development"})
    result = validate_environment_config(cfg)
    assert result.valid is True
    assert result.errors == []
    assert any("Development default secret key" in w for w in result.warnings)


def test_production_config_rejects_development_defaults_and_unsafe_settings() -> None:
    cfg = EnvironmentConfig(
        env="production",
        database_url="sqlite:///./local.db",
        secret_key="dev-secret",
        debug=True,
        tls_enabled=False,
        session_cookie_secure=False,
        session_cookie_httponly=False,
        session_cookie_samesite="none",
        allowed_hosts=("*",),
        db_role_mode="superuser",
        object_storage_role_mode="admin",
    )
    result = validate_environment_config(cfg)
    assert result.valid is False
    error_text = " ".join(result.errors)
    assert "HARBORLIGHT_DEBUG must be false" in error_text
    assert "HARBORLIGHT_TLS_ENABLED must be true" in error_text
    assert "HARBORLIGHT_SESSION_COOKIE_SECURE must be true" in error_text
    assert "HARBORLIGHT_SESSION_COOKIE_HTTPONLY must be enabled" in error_text
    assert "HARBORLIGHT_SESSION_COOKIE_SAMESITE" in error_text
    assert "HARBORLIGHT_SECRET_KEY" in error_text
    assert "SQLite database URLs are rejected" in error_text
    assert "HARBORLIGHT_ALLOWED_HOSTS" in error_text
    assert "Database role 'superuser'" in error_text
    assert "Object storage role 'admin'" in error_text


def test_valid_production_config_passes_and_redacts_secrets() -> None:
    raw_secret = "prod-managed-secret-key-with-at-least-32-chars-9988"
    raw_db_pass = "SuperSecretDbPass!2026"
    cfg = EnvironmentConfig(
        env="production",
        database_url=f"postgresql://pantry_app:{raw_db_pass}@db.bigbear.internal:5432/harborlight",
        secret_key=raw_secret,
        debug=False,
        tls_enabled=True,
        session_cookie_secure=True,
        session_cookie_httponly=True,
        session_cookie_samesite="strict",
        allowed_hosts=("pantry.bigbear.org",),
        db_role_mode="app_rw",
        object_storage_role_mode="scoped_rw",
        extra_secrets={"HARBORLIGHT_SMS_AUTH_TOKEN": "raw-sms-token-123"},
    )
    result = validate_environment_config(cfg)
    assert result.valid is True
    assert result.errors == []

    redacted = redact_config_for_diagnostics(cfg)
    serialized = str(redacted)
    assert raw_secret not in serialized
    assert raw_db_pass not in serialized
    assert "raw-sms-token-123" not in serialized
    assert redacted["secret_key"] == "***REDACTED***"
    assert redacted["database_url"] == "postgresql://pantry_app:***REDACTED***@db.bigbear.internal:5432/harborlight"
    assert redacted["extra_secrets"]["HARBORLIGHT_SMS_AUTH_TOKEN"] == "***REDACTED***"


def test_demo_and_staging_enforce_isolation_from_production() -> None:
    cfg = EnvironmentConfig(
        env="demo",
        database_url="postgresql://user:pass@prod-db.internal:5432/harborlight_prod",
        secret_key="demo-secret-key-for-testing",
        demo_data_isolated=False,
    )
    result = validate_environment_config(cfg)
    assert result.valid is False
    error_text = " ".join(result.errors)
    assert "HARBORLIGHT_DEMO_DATA_ISOLATED=true" in error_text
    assert "must not reference production databases" in error_text


def test_redact_database_url_preserves_sqlite_and_masks_postgres() -> None:
    assert redact_database_url("sqlite:///./harborlight_dev.db") == "sqlite:///./harborlight_dev.db"
    assert (
        redact_database_url("postgresql://app_rw:s3cr3t@10.0.0.5:5432/pantry")
        == "postgresql://app_rw:***REDACTED***@10.0.0.5:5432/pantry"
    )


def test_api_environment_endpoints_and_ui() -> None:
    client = _make_client()

    # Profile endpoint
    profile_resp = client.get("/api/v1/environment/profile")
    assert profile_resp.status_code == 200
    profile = profile_resp.json()
    assert profile["env"] == "development"
    assert profile["redacted_config"]["secret_key"] == "***REDACTED***"
    assert "dev-secret-key" not in profile_resp.text

    # Validate endpoint (rejects unsafe prod config)
    bad_prod = client.post(
        "/api/v1/environment/validate",
        json={
            "env": "production",
            "database_url": "sqlite:///./bad.db",
            "secret_key": "changeme",
            "debug": True,
            "tls_enabled": False,
            "session_cookie_secure": False,
            "allowed_hosts": ["*"],
            "db_role_mode": "postgres",
            "object_storage_role_mode": "root",
        },
    )
    assert bad_prod.status_code == 200
    bad_data = bad_prod.json()
    assert bad_data["valid"] is False
    assert len(bad_data["errors"]) >= 6
    assert "changeme" not in bad_prod.text

    # Validate endpoint (accepts hardened prod config)
    good_prod = client.post(
        "/api/v1/environment/validate",
        json={
            "env": "production",
            "database_url": "postgresql://app_rw:TopSecret99@db.bigbear.internal:5432/harborlight",
            "secret_key": "a" * 40,
            "debug": False,
            "tls_enabled": True,
            "session_cookie_secure": True,
            "session_cookie_httponly": True,
            "session_cookie_samesite": "strict",
            "allowed_hosts": ["pantry.bigbear.org"],
            "db_role_mode": "app_rw",
            "object_storage_role_mode": "scoped_rw",
        },
    )
    assert good_prod.status_code == 200
    assert good_prod.json()["valid"] is True
    assert "TopSecret99" not in good_prod.text
    assert ("a" * 40) not in good_prod.text

    # Readiness endpoint
    readiness_resp = client.get("/api/v1/environment/readiness")
    assert readiness_resp.status_code == 200
    readiness = readiness_resp.json()
    assert readiness["status"] == "ready"
    assert readiness["liveness"] == "ok"
    assert readiness["checks"]["config_valid"] is True

    # Platforms & runbook endpoints
    platforms_resp = client.get("/api/v1/environment/platforms")
    assert platforms_resp.status_code == 200
    platforms = platforms_resp.json()
    assert "operating_systems" in platforms
    assert "dependency_policy" in platforms

    runbook_resp = client.get("/api/v1/environment/runbook")
    assert runbook_resp.status_code == 200
    steps = runbook_resp.json()["steps"]
    for key in ("install", "start", "stop", "restart", "health_checks", "migrations", "rollback", "support"):
        assert key in steps and len(steps[key]) >= 1

    # UI view
    ui_resp = client.get("/ui/environment")
    assert ui_resp.status_code == 200
    assert "Environment &amp; Installation" in ui_resp.text
    assert "Operator Runbook" in ui_resp.text
    assert "***REDACTED***" in ui_resp.text
    assert "dev-secret-key" not in ui_resp.text


def test_readiness_helper_reports_not_ready_for_invalid_config() -> None:
    bad_cfg = EnvironmentConfig(env="production", database_url="", secret_key="")
    res = evaluate_readiness(bad_cfg)
    assert res["status"] == "not_ready"
    assert res["checks"]["config_valid"] is False
    assert len(res["errors"]) >= 2


def test_operator_documentation_exists() -> None:
    doc_path = Path(__file__).resolve().parents[1] / "docs" / "ENVIRONMENT_AND_INSTALL.md"
    assert doc_path.exists()
    content = doc_path.read_text(encoding="utf-8")
    assert "Environment Separation" in content
    assert "Operator Runbook" in content
    assert "Rollback" in content
