"""Pydantic models for PR QA-39 — Production Deployment Infrastructure."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class EnvironmentTier(str, Enum):
    STAGING = "staging"
    PRODUCTION = "production"


class DeploymentStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    ROLLED_BACK = "rolled_back"
    FAILED = "failed"


class EnvironmentConfig(BaseModel):
    environment: EnvironmentTier
    base_url: str
    replicas: int = Field(default=2, ge=1, le=20)
    tls_enabled: bool = True
    kms_provider: str = Field(default="aws-kms", min_length=2)
    maintenance_mode: bool = False
    active_version: str = "0.25.0"
    updated_at: datetime


class EnvironmentConfigUpdate(BaseModel):
    base_url: str | None = None
    replicas: int | None = Field(default=None, ge=1, le=20)
    tls_enabled: bool | None = None
    kms_provider: str | None = Field(default=None, min_length=2)
    maintenance_mode: bool | None = None


class ReleaseCreateRequest(BaseModel):
    environment: EnvironmentTier = EnvironmentTier.PRODUCTION
    version: str = Field(min_length=2, max_length=64)
    commit_sha: str = Field(min_length=6, max_length=64)
    image_tag: str = Field(min_length=3, max_length=128)
    deployed_by: str = Field(default="release-manager", min_length=2)
    notes: str = ""


class ReleaseRecord(BaseModel):
    release_id: str
    environment: EnvironmentTier
    version: str
    commit_sha: str
    image_tag: str
    deployed_by: str
    notes: str = ""
    status: DeploymentStatus = DeploymentStatus.HEALTHY
    previous_version: str | None = None
    created_at: datetime


class RollbackRequest(BaseModel):
    environment: EnvironmentTier = EnvironmentTier.PRODUCTION
    target_version: str | None = None
    reason: str = Field(min_length=3, max_length=300)
    initiated_by: str = Field(default="release-manager", min_length=2)


class SecretRegisterRequest(BaseModel):
    key_name: str = Field(min_length=2, max_length=80)
    provider: str = Field(default="aws-kms", min_length=2, max_length=64)
    rotation_days: int = Field(default=90, ge=7, le=365)
    is_configured: bool = True


class SecretMetadata(BaseModel):
    key_name: str
    provider: str
    rotation_days: int
    is_configured: bool
    last_rotated_at: datetime


class PreflightCheckItem(BaseModel):
    check_id: str
    name: str
    passed: bool
    detail: str


class PreflightReport(BaseModel):
    environment: EnvironmentTier
    ready: bool
    checked_at: datetime
    checks: list[PreflightCheckItem]


class DeploymentAuditEntry(BaseModel):
    entry_id: str
    timestamp: datetime
    actor: str
    action: str
    environment: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
