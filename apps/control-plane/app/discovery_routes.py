"""PR 1.8: Versioned Discovery API (/api/v1/discovery) for sources, claims,
evidence, investigations, graph queries, and memory."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from app.auth import require_permission
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from packages.common_models.rbac import Permission, Role
from packages.discovery_contracts.api_contracts import API_VERSION, APIErrorCode
from packages.discovery_contracts.models import SCHEMA_VERSION

router = APIRouter(
    prefix="/api/v1/discovery",
    tags=["discovery"],
    responses={
        401: {"description": "Unauthorized"},
        403: {"description": "Forbidden"},
        404: {"description": "Not Found"},
        409: {"description": "Conflict"},
    },
)

ReadRole = Annotated[Role, Depends(require_permission(Permission.ENV_CREATE))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.ENV_CREATE))]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _api_error(status_code: int, code: APIErrorCode, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code.value, "message": message},
    )


def _paginate(items: list[Any], limit: int, offset: int) -> dict[str, Any]:
    total = len(items)
    sliced = items[offset : offset + limit]
    return {
        "items": sliced,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(sliced) < total,
    }


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class PaginatedResponse(BaseModel):
    items: list[dict[str, Any]]
    total: int
    limit: int
    offset: int
    has_more: bool


class SourceCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    uri: str = Field(min_length=1, max_length=2000)
    source_type: str = Field(default="web", min_length=1, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ClaimCreate(BaseModel):
    statement: str = Field(min_length=1, max_length=2000)
    source_id: str = Field(min_length=1)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    status: str = Field(default="proposed", min_length=1, max_length=32)


class EvidenceCreate(BaseModel):
    claim_id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    excerpt: str = Field(min_length=1, max_length=5000)
    support_type: str = Field(default="supports", min_length=1, max_length=32)


class InvestigationCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    hypothesis: str = Field(min_length=1, max_length=2000)
    status: str = Field(default="open", min_length=1, max_length=32)


class GraphNodeCreate(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    node_type: str = Field(min_length=1, max_length=64)
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphEdgeCreate(BaseModel):
    source_node_id: str = Field(min_length=1)
    target_node_id: str = Field(min_length=1)
    relation: str = Field(min_length=1, max_length=64)
    properties: dict[str, Any] = Field(default_factory=dict)


class MemoryEntryCreate(BaseModel):
    key: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=10000)
    category: str = Field(default="finding", min_length=1, max_length=64)
    evidence_ids: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# In-memory store (resettable for tests)
# ---------------------------------------------------------------------------

_STORE: dict[str, dict[str, dict[str, Any]]] = {
    "sources": {},
    "claims": {},
    "evidence": {},
    "investigations": {},
    "graph_nodes": {},
    "graph_edges": {},
    "memory": {},
}


def reset_discovery_store() -> None:
    """Clear all in-memory discovery API state (used in tests)."""
    for bucket in _STORE.values():
        bucket.clear()


# ---------------------------------------------------------------------------
# Contract / Metadata
# ---------------------------------------------------------------------------


@router.get("/contract", summary="Get Discovery API contract metadata")
def get_contract(_role: ReadRole) -> dict[str, str]:
    """Return the active Discovery API version and schema version."""
    return {"api_version": API_VERSION, "schema_version": SCHEMA_VERSION}


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


@router.post("/sources", status_code=status.HTTP_201_CREATED, summary="Register a discovery source")
def create_source(payload: SourceCreate, _role: WriteRole) -> dict[str, Any]:
    record = {
        "id": _new_id("src"),
        "title": payload.title,
        "uri": payload.uri,
        "source_type": payload.source_type,
        "metadata": payload.metadata,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["sources"][record["id"]] = record
    return record


@router.get("/sources", response_model=PaginatedResponse, summary="List discovery sources")
def list_sources(
    _role: ReadRole,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return _paginate(list(_STORE["sources"].values()), limit, offset)


@router.get("/sources/{source_id}", summary="Get a discovery source by ID")
def get_source(source_id: str, _role: ReadRole) -> dict[str, Any]:
    record = _STORE["sources"].get(source_id)
    if record is None:
        raise _api_error(
            status.HTTP_404_NOT_FOUND, APIErrorCode.NOT_FOUND, f"Source {source_id!r} not found."
        )
    return record


# ---------------------------------------------------------------------------
# Claims
# ---------------------------------------------------------------------------


@router.post("/claims", status_code=status.HTTP_201_CREATED, summary="Create a discovery claim")
def create_claim(payload: ClaimCreate, _role: WriteRole) -> dict[str, Any]:
    if payload.source_id not in _STORE["sources"]:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Source {payload.source_id!r} not found.",
        )
    record = {
        "id": _new_id("clm"),
        "statement": payload.statement,
        "source_id": payload.source_id,
        "confidence": payload.confidence,
        "status": payload.status,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["claims"][record["id"]] = record
    return record


@router.get("/claims", response_model=PaginatedResponse, summary="List discovery claims")
def list_claims(
    _role: ReadRole,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return _paginate(list(_STORE["claims"].values()), limit, offset)


@router.get("/claims/{claim_id}", summary="Get a discovery claim by ID")
def get_claim(claim_id: str, _role: ReadRole) -> dict[str, Any]:
    record = _STORE["claims"].get(claim_id)
    if record is None:
        raise _api_error(
            status.HTTP_404_NOT_FOUND, APIErrorCode.NOT_FOUND, f"Claim {claim_id!r} not found."
        )
    return record


# ---------------------------------------------------------------------------
# Evidence
# ---------------------------------------------------------------------------


@router.post("/evidence", status_code=status.HTTP_201_CREATED, summary="Attach evidence to a claim")
def create_evidence(payload: EvidenceCreate, _role: WriteRole) -> dict[str, Any]:
    if payload.claim_id not in _STORE["claims"]:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Claim {payload.claim_id!r} not found.",
        )
    if payload.source_id not in _STORE["sources"]:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Source {payload.source_id!r} not found.",
        )
    record = {
        "id": _new_id("evd"),
        "claim_id": payload.claim_id,
        "source_id": payload.source_id,
        "excerpt": payload.excerpt,
        "support_type": payload.support_type,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["evidence"][record["id"]] = record
    return record


@router.get("/evidence", response_model=PaginatedResponse, summary="List evidence items")
def list_evidence(
    _role: ReadRole,
    claim_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    items = list(_STORE["evidence"].values())
    if claim_id is not None:
        items = [item for item in items if item["claim_id"] == claim_id]
    return _paginate(items, limit, offset)


@router.get("/evidence/{evidence_id}", summary="Get an evidence item by ID")
def get_evidence(evidence_id: str, _role: ReadRole) -> dict[str, Any]:
    record = _STORE["evidence"].get(evidence_id)
    if record is None:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Evidence {evidence_id!r} not found.",
        )
    return record


# ---------------------------------------------------------------------------
# Investigations
# ---------------------------------------------------------------------------


@router.post(
    "/investigations", status_code=status.HTTP_201_CREATED, summary="Create an investigation"
)
def create_investigation(payload: InvestigationCreate, _role: WriteRole) -> dict[str, Any]:
    record = {
        "id": _new_id("inv"),
        "title": payload.title,
        "hypothesis": payload.hypothesis,
        "status": payload.status,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["investigations"][record["id"]] = record
    return record


@router.get("/investigations", response_model=PaginatedResponse, summary="List investigations")
def list_investigations(
    _role: ReadRole,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return _paginate(list(_STORE["investigations"].values()), limit, offset)


@router.get("/investigations/{investigation_id}", summary="Get an investigation by ID")
def get_investigation(investigation_id: str, _role: ReadRole) -> dict[str, Any]:
    record = _STORE["investigations"].get(investigation_id)
    if record is None:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Investigation {investigation_id!r} not found.",
        )
    return record


# ---------------------------------------------------------------------------
# Graph Queries
# ---------------------------------------------------------------------------


@router.post(
    "/graph/nodes", status_code=status.HTTP_201_CREATED, summary="Create a knowledge graph node"
)
def create_graph_node(payload: GraphNodeCreate, _role: WriteRole) -> dict[str, Any]:
    record = {
        "id": _new_id("nod"),
        "label": payload.label,
        "node_type": payload.node_type,
        "properties": payload.properties,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["graph_nodes"][record["id"]] = record
    return record


@router.post(
    "/graph/edges", status_code=status.HTTP_201_CREATED, summary="Create a knowledge graph edge"
)
def create_graph_edge(payload: GraphEdgeCreate, _role: WriteRole) -> dict[str, Any]:
    if payload.source_node_id not in _STORE["graph_nodes"]:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Source node {payload.source_node_id!r} not found.",
        )
    if payload.target_node_id not in _STORE["graph_nodes"]:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Target node {payload.target_node_id!r} not found.",
        )
    record = {
        "id": _new_id("edg"),
        "source_node_id": payload.source_node_id,
        "target_node_id": payload.target_node_id,
        "relation": payload.relation,
        "properties": payload.properties,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["graph_edges"][record["id"]] = record
    return record


@router.get("/graph/query", response_model=PaginatedResponse, summary="Query knowledge graph nodes")
def query_graph(
    _role: ReadRole,
    node_type: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    nodes = list(_STORE["graph_nodes"].values())
    if node_type is not None:
        nodes = [n for n in nodes if n["node_type"] == node_type]
    return _paginate(nodes, limit, offset)


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------


@router.post(
    "/memory", status_code=status.HTTP_201_CREATED, summary="Store a discovery memory entry"
)
def create_memory_entry(payload: MemoryEntryCreate, _role: WriteRole) -> dict[str, Any]:
    record = {
        "id": _new_id("mem"),
        "key": payload.key,
        "content": payload.content,
        "category": payload.category,
        "evidence_ids": payload.evidence_ids,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["memory"][record["id"]] = record
    return record


@router.get("/memory", response_model=PaginatedResponse, summary="List discovery memory entries")
def list_memory_entries(
    _role: ReadRole,
    category: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    items = list(_STORE["memory"].values())
    if category is not None:
        items = [item for item in items if item["category"] == category]
    return _paginate(items, limit, offset)


@router.get("/memory/{entry_id}", summary="Get a discovery memory entry by ID")
def get_memory_entry(entry_id: str, _role: ReadRole) -> dict[str, Any]:
    record = _STORE["memory"].get(entry_id)
    if record is None:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Memory entry {entry_id!r} not found.",
        )
    return record
