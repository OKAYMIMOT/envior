"""P9-05 Multi-user, tenant, and governance hardening data models."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.rbac import Permission, Role
from workers.security.approval_gates import ApprovalStatus, GateCategory
from workers.security.data_governance import DataClassification, PrivacyLevel

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 validation schemas for tenant, quota, review, and export contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI router and request/response API subsystem patterns",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Tenant and project billing attribution and usage metering patterns",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-actor collaboration and scoped handoff/approval metadata",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Tenant-partitioned memory and artifact payload isolation contracts",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Collaboration and access-review notification blueprint provenance",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Tenant-scoped governance feature and policy flag evaluation provenance",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated runtime container blueprint provenance",
    },
}


class TenantResourceKind(StrEnum):
    """Data planes strictly isolated per tenant."""

    PROJECT = "project"
    SECRET = "secret"
    MEMORY = "memory"
    ARTIFACT = "artifact"


class TenantStatus(StrEnum):
    """Lifecycle state of a tenant."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    DELETED = "deleted"


class Tenant(BaseModel):
    """Isolated multi-user tenant boundary."""

    tenant_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    owner_id: str = Field(..., min_length=1)
    status: TenantStatus = TenantStatus.ACTIVE
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, str] = Field(default_factory=dict)


class TenantProject(BaseModel):
    """Project strictly owned by a single tenant."""

    project_id: str = Field(..., min_length=1)
    tenant_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    owner_id: str = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TenantResourceRecord(BaseModel):
    """Tenant-scoped secret, memory, artifact, or project data record."""

    resource_id: str = Field(..., min_length=1)
    tenant_id: str = Field(..., min_length=1)
    project_id: str = Field(..., min_length=1)
    kind: TenantResourceKind
    name: str = Field(..., min_length=1)
    owner_id: str = Field(..., min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    classification: DataClassification = DataClassification.CONFIDENTIAL
    privacy_level: PrivacyLevel = PrivacyLevel.NONE
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UserMembership(BaseModel):
    """User RBAC assignment within a single tenant."""

    user_id: str = Field(..., min_length=1)
    tenant_id: str = Field(..., min_length=1)
    roles: list[Role] = Field(default_factory=list)
    project_ids: list[str] = Field(default_factory=list)
    granted_by: str = Field(..., min_length=1)
    granted_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    active: bool = True


class ScopedServiceIdentity(BaseModel):
    """Non-human service identity strictly scoped to a tenant, projects, and permissions."""

    service_id: str = Field(..., min_length=1)
    tenant_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    allowed_projects: list[str] = Field(default_factory=list)
    allowed_permissions: list[Permission] = Field(default_factory=list)
    token_sha256: str = Field(..., min_length=64, max_length=64)
    created_by: str = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime | None = None
    revoked: bool = False


class ServiceIdentityProvisioned(BaseModel):
    """Returned once on creation with the plaintext token (never stored)."""

    identity: ScopedServiceIdentity
    plaintext_token: str


class TenantAccessDecision(BaseModel):
    """Result of a tenant-scoped authorization evaluation."""

    allowed: bool
    reason: str
    actor_id: str
    actor_type: str
    target_tenant_id: str
    project_id: str | None = None
    permission: Permission
    cross_tenant_blocked: bool = False


class TenantQuotaPolicy(BaseModel):
    """Resource and spend quota limits enforced per tenant."""

    tenant_id: str = Field(..., min_length=1)
    max_projects: int = Field(default=20, ge=1)
    max_storage_mb: float = Field(default=5120.0, gt=0)
    max_jobs_per_day: int = Field(default=500, ge=1)
    max_tokens_per_day: int = Field(default=2_000_000, ge=1)
    max_monthly_spend_usd: float = Field(default=500.0, gt=0)


class BillingUsageEvent(BaseModel):
    """Metered usage event attributed to a tenant and project."""

    event_id: str
    tenant_id: str
    project_id: str
    actor_id: str
    category: str
    jobs_delta: int = Field(default=0, ge=0)
    tokens_delta: int = Field(default=0, ge=0)
    storage_mb_delta: float = Field(default=0.0, ge=0.0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TenantBillingSummary(BaseModel):
    """Aggregated quota utilization and billing attribution for a tenant."""

    tenant_id: str
    quota: TenantQuotaPolicy
    total_projects: int
    total_jobs: int
    total_tokens: int
    total_storage_mb: float
    total_cost_usd: float
    cost_by_project: dict[str, float] = Field(default_factory=dict)
    cost_by_category: dict[str, float] = Field(default_factory=dict)
    utilization_pct: dict[str, float] = Field(default_factory=dict)


class CollaborationApprovalSummary(BaseModel):
    """Tenant-scoped human approval workflow record."""

    request_id: str
    tenant_id: str
    category: GateCategory
    action: str
    actor_id: str
    resource: str
    reason: str = ""
    status: ApprovalStatus
    decided_by: str | None = None
    decision_note: str = ""
    created_at: datetime
    expires_at: datetime


class AccessReviewFinding(BaseModel):
    """Single governance finding produced during an access review."""

    severity: str
    subject_id: str
    summary: str


class AccessReviewReport(BaseModel):
    """Point-in-time access and audit review for a tenant."""

    review_id: str
    tenant_id: str
    reviewer_id: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    active_memberships: list[UserMembership] = Field(default_factory=list)
    service_identities: list[ScopedServiceIdentity] = Field(default_factory=list)
    permission_change_count: int = 0
    denied_cross_tenant_attempts: int = 0
    audit_chain_valid: bool = True
    findings: list[AccessReviewFinding] = Field(default_factory=list)


class TenantExportBundle(BaseModel):
    """Verified, strictly tenant-scoped data export bundle."""

    export_id: str
    tenant_id: str
    requested_by: str
    exported_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    projects: list[TenantProject] = Field(default_factory=list)
    resources: list[TenantResourceRecord] = Field(default_factory=list)
    memberships: list[UserMembership] = Field(default_factory=list)
    billing_summary: TenantBillingSummary
    audit_event_count: int = 0
    manifest_sha256: str


class TenantDeletionReceipt(BaseModel):
    """Verified, auditable proof that a tenant's data has been purged."""

    deletion_id: str
    tenant_id: str
    requested_by: str
    approval_request_id: str
    deleted_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    deleted_projects: int
    deleted_resources_by_kind: dict[str, int] = Field(default_factory=dict)
    revoked_service_identities: int
    residual_record_count: int
    verified_clean: bool
    receipt_sha256: str


# --- API Request Models ---


class TenantCreateRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    owner_id: str = Field(..., min_length=1)
    metadata: dict[str, str] = Field(default_factory=dict)


class ProjectRegisterRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    owner_id: str = Field(..., min_length=1)


class ResourceStoreRequest(BaseModel):
    resource_id: str = Field(..., min_length=1)
    project_id: str = Field(..., min_length=1)
    kind: TenantResourceKind
    name: str = Field(..., min_length=1)
    owner_id: str = Field(..., min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    classification: DataClassification = DataClassification.CONFIDENTIAL
    privacy_level: PrivacyLevel = PrivacyLevel.NONE


class MembershipGrantRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    roles: list[Role] = Field(..., min_length=1)
    project_ids: list[str] = Field(default_factory=list)
    granted_by: str = Field(..., min_length=1)
    reason: str = ""


class RoleChangeRequest(BaseModel):
    roles: list[Role] = Field(..., min_length=1)
    project_ids: list[str] | None = None
    changed_by: str = Field(..., min_length=1)
    reason: str = ""


class ServiceIdentityCreateRequest(BaseModel):
    service_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    allowed_projects: list[str] = Field(default_factory=list)
    allowed_permissions: list[Permission] = Field(..., min_length=1)
    created_by: str = Field(..., min_length=1)
    ttl_seconds: int | None = Field(default=86400, ge=1)


class AccessCheckRequest(BaseModel):
    actor_id: str = Field(..., min_length=1)
    permission: Permission
    project_id: str | None = None
    resource_kind: TenantResourceKind | None = None
    service_token: str | None = None


class QuotaPolicyUpdateRequest(BaseModel):
    updated_by: str = Field(..., min_length=1)
    max_projects: int = Field(default=20, ge=1)
    max_storage_mb: float = Field(default=5120.0, gt=0)
    max_jobs_per_day: int = Field(default=500, ge=1)
    max_tokens_per_day: int = Field(default=2_000_000, ge=1)
    max_monthly_spend_usd: float = Field(default=500.0, gt=0)


class UsageRecordRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    actor_id: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)
    jobs_delta: int = Field(default=0, ge=0)
    tokens_delta: int = Field(default=0, ge=0)
    storage_mb_delta: float = Field(default=0.0, ge=0.0)
    cost_usd: float = Field(default=0.0, ge=0.0)


class CollaborationApprovalCreateRequest(BaseModel):
    requester_id: str = Field(..., min_length=1)
    category: GateCategory
    action: str = Field(..., min_length=1)
    resource: str = Field(..., min_length=1)
    reason: str = ""
    ttl_seconds: int | None = Field(default=3600, ge=1)


class CollaborationApprovalActRequest(BaseModel):
    approver_id: str = Field(..., min_length=1)
    approve: bool
    note: str = ""


class DataExportRequest(BaseModel):
    requested_by: str = Field(..., min_length=1)


class DataDeletionRequest(BaseModel):
    requested_by: str = Field(..., min_length=1)
    approval_request_id: str = Field(..., min_length=1)
