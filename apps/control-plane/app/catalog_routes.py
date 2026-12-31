"""Reusable Component Catalog API: dissect local/GitHub/NotebookLM projects and recommend reuse."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_permission
from packages.common_models.rbac import Permission, Role
from workers.provisioning.builder import slugify
from workers.provisioning.catalog import (
    VALID_CATEGORIES,
    VALID_SOURCE_TYPES,
    ReusableComponent,
    dissect_local_repo,
    recommend_components,
)
from workers.provisioning.recipes import BUILTIN_RECIPES, resolve_recipes

router = APIRouter(prefix="/api/v1/catalog", tags=["reusable-catalog (deprecated)"])
CANONICAL_CATALOG_PREFIX = "/api/v1/capabilities"
CreateRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]

_CATALOG: dict[str, ReusableComponent] = {}

DEFAULT_WORKSPACE_REPOS = ("ENVIOR",)


def get_catalog_components(ids: list[str] | None = None) -> list[ReusableComponent]:
    if ids is None:
        return list(_CATALOG.values())
    return [_CATALOG[cid] for cid in ids if cid in _CATALOG]


class ScanRequest(BaseModel):
    paths: list[str] = Field(default_factory=list)


class RegisterComponentRequest(BaseModel):
    source_project: str
    source_type: str = "github"  # github | notebooklm | local_repo
    source_ref: str
    category: str  # feature | foundation | skill | plugin | extension | workflow | template
    name: str
    summary: str
    tags: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)


class RecommendRequest(BaseModel):
    query: str = ""
    manifest: dict[str, Any] | None = None
    categories: list[str] | None = None
    limit: int = 10


class ComponentResponse(BaseModel):
    id: str
    source_project: str
    source_type: str
    source_ref: str
    category: str
    name: str
    summary: str
    tags: list[str]
    files: list[str]


class RecommendationResponse(BaseModel):
    component: ComponentResponse
    score: int


def _to_resp(comp: ReusableComponent) -> ComponentResponse:
    return ComponentResponse(**comp.to_dict())


@router.get("/components", response_model=list[ComponentResponse])
def list_components(
    project: str | None = None,
    category: str | None = None,
    q: str | None = None,
) -> list[ComponentResponse]:
    items = list(_CATALOG.values())
    if project:
        proj_slug = slugify(project)
        items = [c for c in items if c.source_project == proj_slug]
    if category:
        items = [c for c in items if c.category == category]
    if q:
        needle = q.lower()
        items = [
            c
            for c in items
            if needle in c.name.lower()
            or needle in c.summary.lower()
            or any(needle in t for t in c.tags)
        ]
    return [_to_resp(c) for c in sorted(items, key=lambda c: c.id)]


@router.post("/scan", response_model=list[ComponentResponse], status_code=201)
def scan_workspace_repos(body: ScanRequest, _role: CreateRole) -> list[ComponentResponse]:
    targets = (
        [Path(p) for p in body.paths]
        if body.paths
        else [Path.home() / name for name in DEFAULT_WORKSPACE_REPOS]
    )
    discovered: list[ReusableComponent] = []
    for repo in targets:
        for comp in dissect_local_repo(repo):
            _CATALOG[comp.id] = comp
            discovered.append(comp)
    return [_to_resp(c) for c in discovered]


@router.post("/register", response_model=ComponentResponse, status_code=201)
def register_component(body: RegisterComponentRequest, _role: CreateRole) -> ComponentResponse:
    if body.source_type not in VALID_SOURCE_TYPES:
        raise HTTPException(status_code=422, detail=f"Invalid source_type: {body.source_type}")
    if body.category not in VALID_CATEGORIES:
        raise HTTPException(status_code=422, detail=f"Invalid category: {body.category}")
    proj = slugify(body.source_project)
    comp_id = f"{proj}:{body.category}:{slugify(body.name)}"
    comp = ReusableComponent(
        id=comp_id,
        source_project=proj,
        source_type=body.source_type,
        source_ref=body.source_ref,
        category=body.category,
        name=body.name,
        summary=body.summary,
        tags=tuple(sorted(set(body.tags))),
        files=tuple(sorted(set(body.files))),
    )
    _CATALOG[comp.id] = comp
    return _to_resp(comp)


@router.post("/recommend", response_model=list[RecommendationResponse])
def recommend_for_project(body: RecommendRequest) -> list[RecommendationResponse]:
    ranked = recommend_components(
        list(_CATALOG.values()),
        query=body.query,
        manifest=body.manifest,
        categories=body.categories,
        limit=body.limit,
    )
    return [RecommendationResponse(component=_to_resp(c), score=s) for c, s in ranked]


@router.get("/recipes")
def list_recipes() -> list[dict[str, Any]]:
    return [r.to_dict() for r in BUILTIN_RECIPES]


@router.post("/recipes/resolve")
def resolve_selected_recipes(recipe_ids: list[str]) -> dict[str, Any]:
    return resolve_recipes(recipe_ids, list(_CATALOG.values()))
