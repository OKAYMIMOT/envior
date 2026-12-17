"""Service layer for PR QA-39 — Production Deployment Infrastructure."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.deployment_models import (
    DeploymentAuditEntry,
    DeploymentStatus,
    EnvironmentConfig,
    EnvironmentConfigUpdate,
    EnvironmentTier,
    PreflightCheckItem,
    PreflightReport,
    ReleaseCreateRequest,
    ReleaseRecord,
    RollbackRequest,
    SecretMetadata,
    SecretRegisterRequest,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class DeploymentService:
    """Manages production deployment environments, releases, secrets metadata, and preflight checks."""

    def __init__(self, workspace_root: Path | None = None) -> None:
        self._workspace_root = workspace_root or Path(__file__).resolve().parent.parent
        now = _utc_now()
        self._environments: dict[EnvironmentTier, EnvironmentConfig] = {
            EnvironmentTier.STAGING: EnvironmentConfig(
                environment=EnvironmentTier.STAGING,
                base_url="https://staging.harborlight-bigbear.org",
                replicas=1,
                tls_enabled=True,
                kms_provider="aws-kms",
                maintenance_mode=False,
                active_version="0.25.0",
                updated_at=now,
            ),
            EnvironmentTier.PRODUCTION: EnvironmentConfig(
                environment=EnvironmentTier.PRODUCTION,
                base_url="https://app.harborlight-bigbear.org",
                replicas=2,
                tls_enabled=True,
                kms_provider="aws-kms",
                maintenance_mode=False,
                active_version="0.25.0",
                updated_at=now,
            ),
        }
        self._releases: list[ReleaseRecord] = [
            ReleaseRecord(
                release_id="rel-init-prod",
                environment=EnvironmentTier.PRODUCTION,
                version="0.25.0",
                commit_sha="e657663",
                image_tag="harborlight/big-bear-food-bank:0.25.0",
                deployed_by="system-bootstrap",
                notes="Initial production baseline release.",
                status=DeploymentStatus.HEALTHY,
                previous_version=None,
                created_at=now,
            ),
            ReleaseRecord(
                release_id="rel-init-staging",
                environment=EnvironmentTier.STAGING,
                version="0.25.0",
                commit_sha="e657663",
                image_tag="harborlight/big-bear-food-bank:0.25.0",
                deployed_by="system-bootstrap",
                notes="Initial staging baseline release.",
                status=DeploymentStatus.HEALTHY,
                previous_version=None,
                created_at=now,
            ),
        ]
        self._secrets: dict[str, SecretMetadata] = {
            name: SecretMetadata(
                key_name=name,
                provider="aws-kms",
                rotation_days=90,
                is_configured=True,
                last_rotated_at=now,
            )
            for name in (
                "DATABASE_URL",
                "SESSION_SIGNING_KEY",
                "KMS_BACKUP_KEY_ID",
                "SMTP_CREDENTIALS",
            )
        }
        self._audit_log: list[DeploymentAuditEntry] = []

    def _record_audit(
        self,
        actor: str,
        action: str,
        environment: EnvironmentTier | None = None,
        details: dict | None = None,
    ) -> None:
        self._audit_log.append(
            DeploymentAuditEntry(
                entry_id=f"dep-aud-{uuid4().hex[:8]}",
                timestamp=_utc_now(),
                actor=actor,
                action=action,
                environment=environment.value if environment else None,
                details=details or {},
            )
        )

    def list_environments(self) -> list[EnvironmentConfig]:
        return list(self._environments.values())

    def get_environment(self, env: EnvironmentTier) -> EnvironmentConfig:
        return self._environments[env]

    def update_environment(
        self,
        env: EnvironmentTier,
        payload: EnvironmentConfigUpdate,
        actor: str = "admin",
    ) -> EnvironmentConfig:
        current = self._environments[env]
        updates = payload.model_dump(exclude_none=True)
        updated = current.model_copy(update={**updates, "updated_at": _utc_now()})
        self._environments[env] = updated
        self._record_audit(actor=actor, action="update_environment", environment=env, details=updates)
        return updated

    def list_releases(self, environment: EnvironmentTier | None = None) -> list[ReleaseRecord]:
        items = self._releases
        if environment is not None:
            items = [r for r in items if r.environment == environment]
        return list(reversed(items))

    def deploy_release(self, payload: ReleaseCreateRequest, actor: str = "admin") -> ReleaseRecord:
        env_cfg = self._environments[payload.environment]
        previous_version = env_cfg.active_version
        record = ReleaseRecord(
            release_id=f"rel-{uuid4().hex[:8]}",
            environment=payload.environment,
            version=payload.version,
            commit_sha=payload.commit_sha,
            image_tag=payload.image_tag,
            deployed_by=payload.deployed_by,
            notes=payload.notes,
            status=DeploymentStatus.HEALTHY,
            previous_version=previous_version,
            created_at=_utc_now(),
        )
        self._releases.append(record)
        self._environments[payload.environment] = env_cfg.model_copy(
            update={"active_version": payload.version, "updated_at": _utc_now()}
        )
        self._record_audit(
            actor=actor,
            action="deploy_release",
            environment=payload.environment,
            details={"release_id": record.release_id, "version": record.version, "previous_version": previous_version},
        )
        return record

    def rollback_release(self, payload: RollbackRequest, actor: str = "admin") -> ReleaseRecord:
        env_cfg = self._environments[payload.environment]
        env_releases = [r for r in self._releases if r.environment == payload.environment]
        if payload.target_version:
            target = payload.target_version
        else:
            latest = env_releases[-1] if env_releases else None
            if latest is None or not latest.previous_version:
                raise ValueError("No previous version available for rollback.")
            target = latest.previous_version

        record = ReleaseRecord(
            release_id=f"rel-{uuid4().hex[:8]}",
            environment=payload.environment,
            version=target,
            commit_sha="rollback",
            image_tag=f"harborlight/big-bear-food-bank:{target}",
            deployed_by=payload.initiated_by,
            notes=f"Rollback: {payload.reason}",
            status=DeploymentStatus.ROLLED_BACK,
            previous_version=env_cfg.active_version,
            created_at=_utc_now(),
        )
        self._releases.append(record)
        self._environments[payload.environment] = env_cfg.model_copy(
            update={"active_version": target, "updated_at": _utc_now()}
        )
        self._record_audit(
            actor=actor,
            action="rollback_release",
            environment=payload.environment,
            details={
                "release_id": record.release_id,
                "from_version": env_cfg.active_version,
                "to_version": target,
                "reason": payload.reason,
            },
        )
        return record

    def list_secrets(self) -> list[SecretMetadata]:
        return list(self._secrets.values())

    def register_secret(self, payload: SecretRegisterRequest, actor: str = "admin") -> SecretMetadata:
        key = payload.key_name.strip().upper()
        meta = SecretMetadata(
            key_name=key,
            provider=payload.provider,
            rotation_days=payload.rotation_days,
            is_configured=payload.is_configured,
            last_rotated_at=_utc_now(),
        )
        self._secrets[key] = meta
        self._record_audit(
            actor=actor,
            action="register_secret",
            details={"key_name": key, "provider": meta.provider, "is_configured": meta.is_configured},
        )
        return meta

    def rotate_secret(self, key_name: str, actor: str = "admin") -> SecretMetadata:
        key = key_name.strip().upper()
        if key not in self._secrets:
            raise KeyError(f"Secret '{key}' not found.")
        updated = self._secrets[key].model_copy(update={"last_rotated_at": _utc_now(), "is_configured": True})
        self._secrets[key] = updated
        self._record_audit(actor=actor, action="rotate_secret", details={"key_name": key})
        return updated

    def run_preflight(self, environment: EnvironmentTier = EnvironmentTier.PRODUCTION) -> PreflightReport:
        env_cfg = self._environments[environment]
        dockerfile_exists = (self._workspace_root / "Dockerfile").is_file()
        compose_exists = (self._workspace_root / "docker-compose.prod.yml").is_file()
        guide_exists = (
            self._workspace_root / "docs" / "production" / "PRODUCTION_DEPLOYMENT_GUIDE.md"
        ).is_file()
        all_secrets_configured = all(s.is_configured for s in self._secrets.values()) and len(self._secrets) >= 4
        replicas_ok = env_cfg.replicas >= 2 if environment == EnvironmentTier.PRODUCTION else env_cfg.replicas >= 1

        checks = [
            PreflightCheckItem(
                check_id="container_dockerfile",
                name="Production Dockerfile present",
                passed=dockerfile_exists,
                detail="Dockerfile found at workspace root." if dockerfile_exists else "Missing Dockerfile.",
            ),
            PreflightCheckItem(
                check_id="container_compose",
                name="Production Docker Compose present",
                passed=compose_exists,
                detail="docker-compose.prod.yml found." if compose_exists else "Missing docker-compose.prod.yml.",
            ),
            PreflightCheckItem(
                check_id="deployment_runbook",
                name="Production Deployment Guide present",
                passed=guide_exists,
                detail="PRODUCTION_DEPLOYMENT_GUIDE.md found." if guide_exists else "Missing deployment guide.",
            ),
            PreflightCheckItem(
                check_id="tls_enforced",
                name="TLS/HTTPS enforced",
                passed=env_cfg.tls_enabled,
                detail="TLS is enabled." if env_cfg.tls_enabled else "TLS is disabled.",
            ),
            PreflightCheckItem(
                check_id="secrets_configured",
                name="Required KMS/Vault secrets configured",
                passed=all_secrets_configured,
                detail=f"{sum(1 for s in self._secrets.values() if s.is_configured)}/{len(self._secrets)} secrets configured.",
            ),
            PreflightCheckItem(
                check_id="replica_redundancy",
                name="Replica redundancy meets environment tier",
                passed=replicas_ok,
                detail=f"Configured replicas: {env_cfg.replicas}.",
            ),
            PreflightCheckItem(
                check_id="maintenance_window",
                name="Environment not in maintenance mode",
                passed=not env_cfg.maintenance_mode,
                detail="Active serving mode." if not env_cfg.maintenance_mode else "Maintenance mode is active.",
            ),
        ]
        return PreflightReport(
            environment=environment,
            ready=all(c.passed for c in checks),
            checked_at=_utc_now(),
            checks=checks,
        )

    def list_audit_log(self, limit: int = 50) -> list[DeploymentAuditEntry]:
        return list(reversed(self._audit_log))[:limit]


_deployment_service: DeploymentService | None = None


def get_deployment_service() -> DeploymentService:
    global _deployment_service
    if _deployment_service is None:
        _deployment_service = DeploymentService()
    return _deployment_service


def reset_deployment_service() -> DeploymentService:
    global _deployment_service
    _deployment_service = DeploymentService()
    return _deployment_service
