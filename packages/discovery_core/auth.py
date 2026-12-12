"""Identity, project/investigation tenancy, scoped authorization, and audit logging (PR 1.2)."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fastapi import status
from pydantic import BaseModel, ConfigDict, Field

from packages.discovery_contracts.api_contracts import APIErrorCode, AuthScope
from packages.discovery_core.errors import DiscoveryServiceError
from packages.discovery_core.observability import get_trace_id


class PrincipalType(StrEnum):
    USER = "user"
    SERVICE = "service"


class UserRole(StrEnum):
    VIEWER = "viewer"
    RESEARCHER = "researcher"
    REVIEWER = "reviewer"
    PROJECT_ADMIN = "project_admin"


ROLE_SCOPES: dict[UserRole, frozenset[AuthScope]] = {
    UserRole.VIEWER: frozenset({AuthScope.READ}),
    UserRole.RESEARCHER: frozenset(
        {
            AuthScope.READ,
            AuthScope.WRITE,
            AuthScope.INGEST,
            AuthScope.EXPERIMENT_RUN,
        }
    ),
    UserRole.REVIEWER: frozenset({AuthScope.READ, AuthScope.APPROVE}),
    UserRole.PROJECT_ADMIN: frozenset(
        {
            AuthScope.READ,
            AuthScope.WRITE,
            AuthScope.INGEST,
            AuthScope.EXPERIMENT_RUN,
            AuthScope.APPROVE,
            AuthScope.ADMIN,
        }
    ),
}


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class Principal(BaseModel):
    """Authenticated user or service-to-service identity."""

    model_config = ConfigDict(frozen=True)

    principal_id: str = Field(min_length=2)
    principal_type: PrincipalType
    role: UserRole | None = None
    service_name: str | None = None
    scopes: frozenset[AuthScope] = Field(default_factory=frozenset)
    allowed_project_ids: frozenset[str] = Field(default_factory=frozenset)


class ProjectRecord(BaseModel):
    """Tenant boundary for research projects."""

    project_id: str = Field(default_factory=lambda: f"prj_{uuid.uuid4().hex[:12]}")
    name: str = Field(min_length=2, max_length=120)
    description: str = ""
    owner_id: str = Field(min_length=2)
    members: dict[str, UserRole] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class InvestigationRecord(BaseModel):
    """Project-scoped investigation owned by a principal."""

    investigation_id: str = Field(default_factory=lambda: f"inv_{uuid.uuid4().hex[:12]}")
    project_id: str = Field(min_length=2)
    title: str = Field(min_length=2, max_length=200)
    owner_id: str = Field(min_length=2)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AuditOutcome(StrEnum):
    ALLOWED = "allowed"
    DENIED = "denied"


class AuditEvent(BaseModel):
    """Immutable audit record for access checks and mutations."""

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(default_factory=lambda: f"aud_{uuid.uuid4().hex[:12]}")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    trace_id: str = Field(default_factory=get_trace_id)
    actor_id: str
    actor_type: str
    action: str
    outcome: AuditOutcome
    project_id: str | None = None
    resource_type: str = ""
    resource_id: str = ""
    reason: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


class IdentityTenancyStore:
    """In-memory identity, tenancy, authorization, and audit store."""

    def __init__(self) -> None:
        self._tokens: dict[str, Principal] = {}
        self._principals: dict[str, Principal] = {}
        self._projects: dict[str, ProjectRecord] = {}
        self._investigations: dict[str, InvestigationRecord] = {}
        self._audit_events: list[AuditEvent] = []

    # ------------------------------------------------------------------
    # Identity registration & token verification
    # ------------------------------------------------------------------

    def register_user(
        self,
        user_id: str,
        role: UserRole = UserRole.RESEARCHER,
        *,
        allowed_project_ids: set[str] | frozenset[str] | None = None,
        token: str | None = None,
    ) -> tuple[Principal, str]:
        raw_token = token or f"usr_{secrets.token_urlsafe(24)}"
        principal = Principal(
            principal_id=user_id,
            principal_type=PrincipalType.USER,
            role=role,
            scopes=ROLE_SCOPES[role],
            allowed_project_ids=frozenset(allowed_project_ids or set()),
        )
        self._principals[user_id] = principal
        self._tokens[_hash_token(raw_token)] = principal
        return principal, raw_token

    def register_service(
        self,
        service_id: str,
        service_name: str,
        *,
        scopes: set[AuthScope] | frozenset[AuthScope],
        allowed_project_ids: set[str] | frozenset[str],
        token: str | None = None,
    ) -> tuple[Principal, str]:
        if not scopes:
            raise ValueError("Service identity must declare at least one AuthScope.")
        raw_token = token or f"svc_{secrets.token_urlsafe(24)}"
        principal = Principal(
            principal_id=service_id,
            principal_type=PrincipalType.SERVICE,
            service_name=service_name,
            scopes=frozenset(scopes),
            allowed_project_ids=frozenset(allowed_project_ids),
        )
        self._principals[service_id] = principal
        self._tokens[_hash_token(raw_token)] = principal
        return principal, raw_token

    def authenticate_token(self, raw_token: str | None) -> Principal:
        if not raw_token:
            self.record_audit(
                actor_id="anonymous",
                actor_type="unknown",
                action="auth.verify",
                outcome=AuditOutcome.DENIED,
                reason="Missing bearer token",
            )
            raise DiscoveryServiceError(
                APIErrorCode.UNAUTHORIZED,
                "Missing authentication credentials",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        principal = self._tokens.get(_hash_token(raw_token))
        if principal is None:
            self.record_audit(
                actor_id="anonymous",
                actor_type="unknown",
                action="auth.verify",
                outcome=AuditOutcome.DENIED,
                reason="Invalid bearer token",
            )
            raise DiscoveryServiceError(
                APIErrorCode.UNAUTHORIZED,
                "Invalid authentication credentials",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        return principal

    # ------------------------------------------------------------------
    # Audit logging
    # ------------------------------------------------------------------

    def record_audit(
        self,
        *,
        actor_id: str,
        actor_type: str,
        action: str,
        outcome: AuditOutcome,
        project_id: str | None = None,
        resource_type: str = "",
        resource_id: str = "",
        reason: str = "",
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            actor_id=actor_id,
            actor_type=actor_type,
            action=action,
            outcome=outcome,
            project_id=project_id,
            resource_type=resource_type,
            resource_id=resource_id,
            reason=reason,
            details=details or {},
        )
        self._audit_events.append(event)
        return event

    def list_audit_events(self, *, project_id: str | None = None) -> list[AuditEvent]:
        if project_id is None:
            return list(self._audit_events)
        return [e for e in self._audit_events if e.project_id == project_id]

    # ------------------------------------------------------------------
    # Authorization (fail-closed)
    # ------------------------------------------------------------------

    def _effective_project_scopes(
        self,
        principal: Principal,
        project: ProjectRecord,
    ) -> frozenset[AuthScope]:
        """Compute effective scopes for a principal within a specific project."""
        if principal.principal_type == PrincipalType.SERVICE:
            if project.project_id not in principal.allowed_project_ids:
                return frozenset()
            return principal.scopes

        # User principal: must be owner or explicit member of the project.
        if principal.principal_id == project.owner_id:
            return ROLE_SCOPES[UserRole.PROJECT_ADMIN]

        member_role = project.members.get(principal.principal_id)
        if member_role is None:
            return frozenset()

        # If the user identity is additionally pinned to specific projects, enforce it.
        if (
            principal.allowed_project_ids
            and project.project_id not in principal.allowed_project_ids
        ):
            return frozenset()

        return ROLE_SCOPES[member_role]

    def authorize(
        self,
        principal: Principal,
        *,
        required_scope: AuthScope,
        action: str,
        project_id: str | None = None,
        owner_id: str | None = None,
        require_owner_or_admin: bool = False,
        resource_type: str = "",
        resource_id: str = "",
    ) -> None:
        """Fail-closed authorization check with mandatory audit emission."""
        if project_id is not None:
            project = self._projects.get(project_id)
            if project is None:
                # Fail closed: do not leak project existence across tenants.
                self.record_audit(
                    actor_id=principal.principal_id,
                    actor_type=principal.principal_type.value,
                    action=action,
                    outcome=AuditOutcome.DENIED,
                    project_id=project_id,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    reason="Project not found or not accessible",
                )
                raise DiscoveryServiceError(
                    APIErrorCode.FORBIDDEN,
                    "Access denied for requested project",
                    status_code=status.HTTP_403_FORBIDDEN,
                )

            effective_scopes = self._effective_project_scopes(principal, project)
            if not effective_scopes:
                self.record_audit(
                    actor_id=principal.principal_id,
                    actor_type=principal.principal_type.value,
                    action=action,
                    outcome=AuditOutcome.DENIED,
                    project_id=project_id,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    reason="Cross-project access denied",
                )
                raise DiscoveryServiceError(
                    APIErrorCode.FORBIDDEN,
                    "Cross-project access is forbidden",
                    status_code=status.HTTP_403_FORBIDDEN,
                )
        else:
            effective_scopes = principal.scopes

        if (
            required_scope not in effective_scopes
            and AuthScope.ADMIN not in effective_scopes
        ):
            self.record_audit(
                actor_id=principal.principal_id,
                actor_type=principal.principal_type.value,
                action=action,
                outcome=AuditOutcome.DENIED,
                project_id=project_id,
                resource_type=resource_type,
                resource_id=resource_id,
                reason=f"Missing required scope '{required_scope.value}'",
            )
            raise DiscoveryServiceError(
                APIErrorCode.FORBIDDEN,
                f"Missing required scope: {required_scope.value}",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        if require_owner_or_admin and owner_id is not None:
            is_owner = principal.principal_id == owner_id
            is_admin = AuthScope.ADMIN in effective_scopes
            if not (is_owner or is_admin):
                self.record_audit(
                    actor_id=principal.principal_id,
                    actor_type=principal.principal_type.value,
                    action=action,
                    outcome=AuditOutcome.DENIED,
                    project_id=project_id,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    reason="Resource ownership or project admin required",
                )
                raise DiscoveryServiceError(
                    APIErrorCode.FORBIDDEN,
                    "Only the resource owner or a project admin may perform this action",
                    status_code=status.HTTP_403_FORBIDDEN,
                )

        self.record_audit(
            actor_id=principal.principal_id,
            actor_type=principal.principal_type.value,
            action=action,
            outcome=AuditOutcome.ALLOWED,
            project_id=project_id,
            resource_type=resource_type,
            resource_id=resource_id,
            reason="authorized",
        )

    # ------------------------------------------------------------------
    # Project & Investigation operations
    # ------------------------------------------------------------------

    def create_project(
        self,
        principal: Principal,
        *,
        name: str,
        description: str = "",
        project_id: str | None = None,
    ) -> ProjectRecord:
        self.authorize(
            principal,
            required_scope=AuthScope.WRITE,
            action="project.create",
            resource_type="project",
            resource_id=project_id or "",
        )
        record = ProjectRecord(
            project_id=project_id or f"prj_{uuid.uuid4().hex[:12]}",
            name=name,
            description=description,
            owner_id=principal.principal_id,
            members={principal.principal_id: UserRole.PROJECT_ADMIN},
        )
        if record.project_id in self._projects:
            raise DiscoveryServiceError(
                APIErrorCode.CONFLICT,
                f"Project '{record.project_id}' already exists",
                status_code=status.HTTP_409_CONFLICT,
            )
        self._projects[record.project_id] = record
        self.record_audit(
            actor_id=principal.principal_id,
            actor_type=principal.principal_type.value,
            action="project.created",
            outcome=AuditOutcome.ALLOWED,
            project_id=record.project_id,
            resource_type="project",
            resource_id=record.project_id,
        )
        return record

    def list_projects(self, principal: Principal) -> list[ProjectRecord]:
        visible: list[ProjectRecord] = []
        for project in self._projects.values():
            if self._effective_project_scopes(principal, project):
                visible.append(project)
        self.record_audit(
            actor_id=principal.principal_id,
            actor_type=principal.principal_type.value,
            action="project.list",
            outcome=AuditOutcome.ALLOWED,
            resource_type="project",
            details={"count": len(visible)},
        )
        return visible

    def get_project(self, principal: Principal, project_id: str) -> ProjectRecord:
        self.authorize(
            principal,
            required_scope=AuthScope.READ,
            action="project.read",
            project_id=project_id,
            resource_type="project",
            resource_id=project_id,
        )
        return self._projects[project_id]

    def add_project_member(
        self,
        principal: Principal,
        *,
        project_id: str,
        member_id: str,
        role: UserRole,
    ) -> ProjectRecord:
        self.authorize(
            principal,
            required_scope=AuthScope.ADMIN,
            action="project.member.upsert",
            project_id=project_id,
            resource_type="project_member",
            resource_id=member_id,
        )
        project = self._projects[project_id]
        project.members[member_id] = role
        self.record_audit(
            actor_id=principal.principal_id,
            actor_type=principal.principal_type.value,
            action="project.member.updated",
            outcome=AuditOutcome.ALLOWED,
            project_id=project_id,
            resource_type="project_member",
            resource_id=member_id,
            details={"role": role.value},
        )
        return project

    def create_investigation(
        self,
        principal: Principal,
        *,
        project_id: str,
        title: str,
    ) -> InvestigationRecord:
        self.authorize(
            principal,
            required_scope=AuthScope.WRITE,
            action="investigation.create",
            project_id=project_id,
            resource_type="investigation",
        )
        record = InvestigationRecord(
            project_id=project_id,
            title=title,
            owner_id=principal.principal_id,
        )
        self._investigations[record.investigation_id] = record
        self.record_audit(
            actor_id=principal.principal_id,
            actor_type=principal.principal_type.value,
            action="investigation.created",
            outcome=AuditOutcome.ALLOWED,
            project_id=project_id,
            resource_type="investigation",
            resource_id=record.investigation_id,
        )
        return record

    def list_investigations(
        self,
        principal: Principal,
        *,
        project_id: str,
    ) -> list[InvestigationRecord]:
        self.authorize(
            principal,
            required_scope=AuthScope.READ,
            action="investigation.list",
            project_id=project_id,
            resource_type="investigation",
        )
        return [
            inv for inv in self._investigations.values() if inv.project_id == project_id
        ]

    def get_investigation(
        self,
        principal: Principal,
        *,
        project_id: str,
        investigation_id: str,
    ) -> InvestigationRecord:
        self.authorize(
            principal,
            required_scope=AuthScope.READ,
            action="investigation.read",
            project_id=project_id,
            resource_type="investigation",
            resource_id=investigation_id,
        )
        record = self._investigations.get(investigation_id)
        if record is None or record.project_id != project_id:
            raise DiscoveryServiceError(
                APIErrorCode.NOT_FOUND,
                f"Investigation '{investigation_id}' not found in project '{project_id}'",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return record

    def delete_investigation(
        self,
        principal: Principal,
        *,
        project_id: str,
        investigation_id: str,
    ) -> None:
        record = self._investigations.get(investigation_id)
        if record is None or record.project_id != project_id:
            # First enforce project tenancy so cross-project callers get 403, not 404.
            self.authorize(
                principal,
                required_scope=AuthScope.WRITE,
                action="investigation.delete",
                project_id=project_id,
                resource_type="investigation",
                resource_id=investigation_id,
            )
            raise DiscoveryServiceError(
                APIErrorCode.NOT_FOUND,
                f"Investigation '{investigation_id}' not found in project '{project_id}'",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        self.authorize(
            principal,
            required_scope=AuthScope.WRITE,
            action="investigation.delete",
            project_id=project_id,
            owner_id=record.owner_id,
            require_owner_or_admin=True,
            resource_type="investigation",
            resource_id=investigation_id,
        )
        del self._investigations[investigation_id]
        self.record_audit(
            actor_id=principal.principal_id,
            actor_type=principal.principal_type.value,
            action="investigation.deleted",
            outcome=AuditOutcome.ALLOWED,
            project_id=project_id,
            resource_type="investigation",
            resource_id=investigation_id,
        )
