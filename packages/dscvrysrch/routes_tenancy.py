"""Identity, project/investigation tenancy, and audit API routes (PR 1.2)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field

from packages.discovery_contracts.api_contracts import AuthScope
from packages.dscvrysrch.auth import (
    AuditEvent,
    IdentityTenancyStore,
    InvestigationRecord,
    Principal,
    ProjectRecord,
    UserRole,
)


class IdentityResponse(BaseModel):
    principal_id: str
    principal_type: str
    role: str | None = None
    service_name: str | None = None
    scopes: list[str]
    allowed_project_ids: list[str]


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = ""
    project_id: str | None = None


class AddMemberRequest(BaseModel):
    member_id: str = Field(min_length=2)
    role: UserRole


class CreateInvestigationRequest(BaseModel):
    title: str = Field(min_length=2, max_length=200)


def get_tenancy_store(request: Request) -> IdentityTenancyStore:
    return request.app.state.tenancy_store  # type: ignore[no-any-return]


def _extract_bearer_token(request: Request) -> str | None:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header:
        return None
    parts = auth_header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


TenancyStoreDep = Annotated[IdentityTenancyStore, Depends(get_tenancy_store)]


def get_current_principal(
    request: Request,
    store: TenancyStoreDep,
) -> Principal:
    raw_token = _extract_bearer_token(request)
    return store.authenticate_token(raw_token)


PrincipalDep = Annotated[Principal, Depends(get_current_principal)]


def build_tenancy_router() -> APIRouter:
    router = APIRouter(tags=["identity-tenancy"])

    @router.get("/identity/me", response_model=IdentityResponse)
    def get_me(principal: PrincipalDep) -> IdentityResponse:
        return IdentityResponse(
            principal_id=principal.principal_id,
            principal_type=principal.principal_type.value,
            role=principal.role.value if principal.role else None,
            service_name=principal.service_name,
            scopes=sorted(scope.value for scope in principal.scopes),
            allowed_project_ids=sorted(principal.allowed_project_ids),
        )

    @router.post(
        "/projects",
        response_model=ProjectRecord,
        status_code=status.HTTP_201_CREATED,
    )
    def create_project(
        payload: CreateProjectRequest,
        principal: PrincipalDep,
        store: TenancyStoreDep,
    ) -> ProjectRecord:
        return store.create_project(
            principal,
            name=payload.name,
            description=payload.description,
            project_id=payload.project_id,
        )

    @router.get("/projects", response_model=list[ProjectRecord])
    def list_projects(
        principal: PrincipalDep,
        store: TenancyStoreDep,
    ) -> list[ProjectRecord]:
        return store.list_projects(principal)

    @router.get("/projects/{project_id}", response_model=ProjectRecord)
    def get_project(
        project_id: str,
        principal: PrincipalDep,
        store: TenancyStoreDep,
    ) -> ProjectRecord:
        return store.get_project(principal, project_id)

    @router.post("/projects/{project_id}/members", response_model=ProjectRecord)
    def add_project_member(
        project_id: str,
        payload: AddMemberRequest,
        principal: PrincipalDep,
        store: TenancyStoreDep,
    ) -> ProjectRecord:
        return store.add_project_member(
            principal,
            project_id=project_id,
            member_id=payload.member_id,
            role=payload.role,
        )

    @router.post(
        "/projects/{project_id}/investigations",
        response_model=InvestigationRecord,
        status_code=status.HTTP_201_CREATED,
    )
    def create_investigation(
        project_id: str,
        payload: CreateInvestigationRequest,
        principal: PrincipalDep,
        store: TenancyStoreDep,
    ) -> InvestigationRecord:
        return store.create_investigation(
            principal,
            project_id=project_id,
            title=payload.title,
        )

    @router.get(
        "/projects/{project_id}/investigations",
        response_model=list[InvestigationRecord],
    )
    def list_investigations(
        project_id: str,
        principal: PrincipalDep,
        store: TenancyStoreDep,
    ) -> list[InvestigationRecord]:
        return store.list_investigations(principal, project_id=project_id)

    @router.get(
        "/projects/{project_id}/investigations/{investigation_id}",
        response_model=InvestigationRecord,
    )
    def get_investigation(
        project_id: str,
        investigation_id: str,
        principal: PrincipalDep,
        store: TenancyStoreDep,
    ) -> InvestigationRecord:
        return store.get_investigation(
            principal,
            project_id=project_id,
            investigation_id=investigation_id,
        )

    @router.delete(
        "/projects/{project_id}/investigations/{investigation_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def delete_investigation(
        project_id: str,
        investigation_id: str,
        principal: PrincipalDep,
        store: TenancyStoreDep,
    ) -> Response:
        store.delete_investigation(
            principal,
            project_id=project_id,
            investigation_id=investigation_id,
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get(
        "/projects/{project_id}/audit-events",
        response_model=list[AuditEvent],
    )
    def list_project_audit_events(
        project_id: str,
        principal: PrincipalDep,
        store: TenancyStoreDep,
    ) -> list[AuditEvent]:
        store.authorize(
            principal,
            required_scope=AuthScope.APPROVE,
            action="audit.read",
            project_id=project_id,
            resource_type="audit_log",
            resource_id=project_id,
        )
        return store.list_audit_events(project_id=project_id)

    return router
